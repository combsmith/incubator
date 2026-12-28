"""Command-line interface for SlopGuard."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from analyzer import analyze
from diff_parser import extract_from_diff, extract_from_directory
from policy import PolicyError, default_policy, load_policy, load_policy_from_text, normalize_repo_rel
from registries import RegistryCache, RegistryClient
from reporters import format_annotations, format_json, format_markdown, format_sarif


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="slopguard", description="Hallucinated dependency and resource gate.")
    p.add_argument("--repo-root", type=Path, default=Path("."))
    p.add_argument("--base")
    p.add_argument("--head")
    p.add_argument("--diff-file")
    p.add_argument("--full", action="store_true")
    p.add_argument("--policy", type=Path, default=None)
    p.add_argument("--format", choices=("json", "sarif", "markdown"), default="markdown")
    p.add_argument("--output", type=Path, default=None)
    p.add_argument("--json-out", type=Path, default=None)
    p.add_argument("--sarif-out", type=Path, default=None)
    p.add_argument("--markdown-out", type=Path, default=None)
    p.add_argument("--cache-dir", type=Path, default=None)
    p.add_argument("--cache-ttl", type=int, default=3600)
    p.add_argument("--fail-on-registry-error", action="store_true")
    p.add_argument("--annotations", action="store_true")
    p.add_argument("--max-workers", type=int, default=8)
    p.set_defaults(func=_run_cli)
    return p


def _valid_git_ref(ref: str) -> bool:
    return bool(ref) and not ref.startswith("-") and ".." not in ref and all(c.isalnum() or c in "._/~^-" for c in ref)


def _validated_git_root(repo_root: Path) -> Path:
    root = repo_root.resolve()
    if not (root / ".git").exists():
        raise ValueError(f"Not a git repository: {repo_root}")
    return root


def _git_diff(repo_root: Path, base: str, head: str) -> str:
    for ref in (base, head):
        if not _valid_git_ref(ref):
            raise ValueError(f"Invalid git ref: {ref!r}")
    root = _validated_git_root(repo_root)
    git_bin = shutil.which("git")
    if git_bin is None:
        raise ValueError("git not found on PATH")
    proc = subprocess.run(
        [
            git_bin,
            "diff",
            "--no-color",
            "--no-textconv",
            "--no-ext-diff",
            "--no-renames",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--text",
            "--unified=0",
            f"{base}...{head}",
            "--",
        ],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=False,
    )
    if proc.returncode != 0:
        raise ValueError(f"git diff failed: {proc.stderr.decode('utf-8', errors='replace').strip()}")
    return proc.stdout.decode("utf-8", errors="replace")


def _git_show(repo_root: Path, ref: str, rel: str) -> str | None:
    if not _valid_git_ref(ref) or "\x00" in rel or rel.startswith("/"):
        return None
    if any(part == ".." for part in rel.replace("\\", "/").split("/")):
        return None
    try:
        root = _validated_git_root(repo_root)
    except ValueError:
        return None
    git_bin = shutil.which("git")
    if git_bin is None:
        return None
    proc = subprocess.run(
        [git_bin, "show", f"{ref}:{rel}"],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=False,
    )
    return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else None


def _read_repo_file(repo_root: Path, rel: str) -> str | None:
    root = repo_root.resolve()
    cand = (root / rel).resolve()
    try:
        cand.relative_to(root)
    except ValueError:
        return None
    try:
        return cand.read_text(encoding="utf-8", errors="replace") if cand.is_file() else None
    except OSError:
        return None


def _write(path: Path, text: str, repo_root: Path | None = None) -> None:
    if "\x00" in str(path) or path.is_symlink() or path.is_dir():
        raise OSError(f"invalid or symlinked output path: {path}")
    if repo_root is not None:
        root_abs = Path(os.path.abspath(repo_root))
        target_abs = Path(os.path.abspath(path))
        try:
            rel = target_abs.relative_to(root_abs)
        except ValueError:
            rel = None
        if rel is not None:
            cur = root_abs
            for part in rel.parts:
                cur = cur / part
                if cur.is_symlink():
                    raise OSError(f"refusing to write through symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        fh = os.fdopen(fd, "w", encoding="utf-8")
    except Exception:
        os.close(fd)
        raise
    with fh:
        fh.write(text)


def _policy_base_rel(policy_path: Path, repo_root: Path) -> str | None:
    if not policy_path.is_absolute():
        return normalize_repo_rel(str(policy_path), label="policy")
    for pol_cand, root_cand in (
        (Path(os.path.abspath(policy_path)), Path(os.path.abspath(repo_root))),
        (policy_path.resolve(), repo_root.resolve()),
    ):
        try:
            rel = pol_cand.relative_to(root_cand).as_posix()
        except ValueError:
            continue
        if not rel or rel == ".":
            raise PolicyError(f"Invalid policy path: {policy_path}")
        return rel
    return None


def _run_cli(
    args: argparse.Namespace,
    *,
    client: RegistryClient | None = None,
    in_s: TextIO,
    out_s: TextIO,
    err_s: TextIO,
) -> int:
    if args.max_workers < 1 or args.cache_ttl < 0:
        err_s.write("slopguard: invalid --max-workers or --cache-ttl\n")
        return 1
    if not args.full and not args.diff_file and not (args.base and args.head):
        err_s.write("slopguard: specify --full, --diff-file, or --base/--head\n")
        return 1
    if bool(args.base) != bool(args.head):
        err_s.write("slopguard: --base and --head must be passed together\n")
        return 1

    try:
        if not args.full and not args.diff_file and args.base:
            rel_pol = ".slopguard.yml" if args.policy is None else _policy_base_rel(args.policy, args.repo_root)
            if rel_pol is not None:
                base_cfg = _git_show(args.repo_root, args.base, rel_pol)
                if base_cfg is None:
                    if args.policy is not None:
                        raise PolicyError(f"Policy file not found in base ref {args.base}: {rel_pol}")
                    policy = default_policy(args.repo_root)
                else:
                    policy = load_policy_from_text(
                        base_cfg,
                        repo_root=args.repo_root,
                        source=f"{args.base}:{rel_pol}",
                        blocklist_reader=lambda rel: _git_show(args.repo_root, args.base, rel),
                    )
            else:
                policy = load_policy(args.policy, repo_root=args.repo_root)
        else:
            policy = load_policy(args.policy, repo_root=args.repo_root)
        if args.full:
            deps = extract_from_directory(args.repo_root, policy.skip_local_actions, policy.skip_docker_actions)
        else:
            if args.diff_file:
                diff_text = (
                    in_s.read()
                    if args.diff_file == "-"
                    else Path(args.diff_file).read_bytes().decode("utf-8", errors="replace")
                )

                def _reader(rel: str) -> str | None:
                    return _read_repo_file(args.repo_root, rel)

                base_reader = None
            else:
                diff_text = _git_diff(args.repo_root, args.base, args.head)

                def _reader(rel: str) -> str | None:
                    return _git_show(args.repo_root, args.head, rel)

                def _base_reader(rel: str) -> str | None:
                    return _git_show(args.repo_root, args.base, rel)

                base_reader = _base_reader

            deps = extract_from_diff(
                diff_text,
                _reader,
                policy.skip_local_actions,
                policy.skip_docker_actions,
                base_reader=base_reader,
            )
    except (PolicyError, OSError, subprocess.SubprocessError, ValueError) as exc:
        err_s.write(f"slopguard: {exc}\n")
        return 1

    active = client or RegistryClient(
        cache=RegistryCache(args.cache_dir, args.cache_ttl), github_token=os.environ.get("GITHUB_TOKEN") or None
    )
    report = analyze(deps, policy, active, args.fail_on_registry_error, args.max_workers, repo_root=args.repo_root)
    render = {"json": format_json, "sarif": format_sarif, "markdown": format_markdown}
    primary = render[args.format](report)
    try:
        if args.output:
            _write(args.output, primary, repo_root=args.repo_root)
        else:
            out_s.write(primary)
        for opt, fn in (
            (args.json_out, format_json),
            (args.sarif_out, format_sarif),
            (args.markdown_out, format_markdown),
        ):
            if opt:
                _write(opt, fn(report), repo_root=args.repo_root)
    except OSError as exc:
        err_s.write(f"slopguard: failed to write output: {exc}\n")
        return 1
    if args.annotations and (ann := format_annotations(report)):
        err_s.write(ann)
    return report.exit_code


def main(
    argv: Sequence[str] | None = None,
    client: RegistryClient | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    in_s, out_s, err_s = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    try:
        args = build_parser().parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 1
    return int(args.func(args, client=client, in_s=in_s, out_s=out_s, err_s=err_s))
