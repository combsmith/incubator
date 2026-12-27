"""CLI entrypoint for WorkflowLab: `check`, `diff`, `extract` (FR-12)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from checker import Policy, check_workspace, load_policy
from contracts import (
    ConfigError,
    canonical_callee_id,
    discover_workflow_files,
    load_manifest,
    load_workspace,
    resolve_callee_graph,
)
from differ import compute_blast_radius, diff_contracts
from reporters import (
    format_check_json,
    format_diff_markdown,
    format_diff_sarif,
    format_diff_terminal,
    format_json,
    format_markdown,
    format_sarif,
    format_terminal,
)


def _resolve_policy(target_path: Path | None, policy_arg: str | None) -> Policy:
    if policy_arg:
        return load_policy(Path(policy_arg))
    if target_path is not None:
        if target_path.is_dir():
            resolved_dir = target_path.resolve()
            roots = [resolved_dir]
            if resolved_dir.name == "workflows" and resolved_dir.parent.name == ".github":
                roots.append(resolved_dir.parent.parent)
            elif resolved_dir.name == ".github" and (resolved_dir / "workflows").is_dir():
                roots.append(resolved_dir.parent)
            for root_dir in roots:
                candidate = root_dir / ".workflow-lab.yml"
                if candidate.is_file() and not candidate.is_symlink() and candidate.resolve().is_relative_to(root_dir):
                    return load_policy(candidate)
        elif target_path.is_file():
            resolved = target_path.resolve()
            for parent in resolved.parents:
                candidate = parent / ".workflow-lab.yml"
                if (
                    candidate.is_file()
                    and not candidate.is_symlink()
                    and candidate.resolve().is_relative_to(parent.resolve())
                ):
                    return load_policy(candidate)
                if (parent / ".git").exists():
                    break
    return Policy()


def _cmd_check(args: argparse.Namespace) -> int:
    if args.manifest:
        repos = load_manifest(Path(args.manifest))
        has_manifest = True
        policy_base = Path(args.manifest).resolve().parent
    elif args.target:
        target = Path(args.target)
        if not target.exists():
            raise ConfigError(f"Path does not exist: {target}")
        if not discover_workflow_files(target):
            raise ConfigError(f"No workflow files found under '{target}'")
        repos = {args.repo or "": target}
        has_manifest = False
        policy_base = target
        if args.callees:
            callees_path = Path(args.callees)
            if not callees_path.is_dir():
                raise ConfigError(f"Callees directory does not exist: {callees_path}")
            repos[args.callees_repo or "callees"] = callees_path
            has_manifest = True
    else:
        raise ConfigError("Provide a target path or --manifest")

    policy = _resolve_policy(policy_base, args.policy)
    ws = load_workspace(repos, has_manifest=has_manifest)
    if not ws.workflows:
        raise ConfigError("No workflow files found in workspace")
    findings = check_workspace(ws, policy=policy)

    if args.format == "json":
        sys.stdout.write(format_check_json(findings))
    elif args.format == "markdown":
        sys.stdout.write(format_markdown(findings))
    elif args.format == "sarif":
        sys.stdout.write(format_sarif(findings))
    else:
        sys.stdout.write(format_terminal(findings))

    if args.fail_on == "warning":
        return 2 if findings else 0
    return 2 if any(f.severity == "error" for f in findings) else 0


def _cmd_extract(args: argparse.Namespace) -> int:
    target = Path(args.target)
    if not target.exists():
        raise ConfigError(f"Path does not exist: {target}")
    if not discover_workflow_files(target):
        raise ConfigError(f"No workflow files found under '{target}'")

    if args.manifest:
        repos = load_manifest(Path(args.manifest))
        if args.repo:
            target_key = args.repo
            repos[target_key] = target
        else:
            matching_keys = [k for k, v in sorted(repos.items()) if v.resolve() == target.resolve()]
            if len(matching_keys) == 1:
                target_key = matching_keys[0]
            elif len(matching_keys) > 1:
                raise ConfigError("Multiple manifest repo keys match target; pass --repo explicitly")
            else:
                target_key = ""
                if target_key in repos and repos[target_key].resolve() != target.resolve():
                    raise ConfigError("Manifest already defines empty repo key ''; pass --repo explicitly")
                repos[target_key] = target
        ws = load_workspace(repos, has_manifest=True)
    else:
        target_key = args.repo or ""
        repos = {target_key: target}
        ws = load_workspace(repos, has_manifest=False)

    graph_diags = resolve_callee_graph(ws.callees)
    scoped_callees = {cid: c for cid, c in ws.callees.items() if c.repo == target_key}
    contracts = {cid: scoped_callees[cid].to_dict() for cid in sorted(scoped_callees)}
    scoped_diags = [d for d in [*ws.diagnostics, *graph_diags] if d.repo == target_key]
    if args.format == "json":
        sys.stdout.write(
            format_json(
                {
                    "contracts": contracts,
                    "diagnostics": [d.to_dict() for d in scoped_diags],
                    "schema_version": "1.0",
                }
            )
        )
    elif args.format == "markdown":
        lines = ["## Extracted Callee Contracts", ""]
        for cid in sorted(contracts):
            c = contracts[cid]
            lines.append(
                f"- `{cid}`: {len(c['inputs'])} input(s), {len(c['outputs'])} output(s), {len(c['secrets'])} secret(s)"
            )
        sys.stdout.write("\n".join(lines) + "\n")
    else:
        lines = [f"{len(contracts)} callee contract(s):"]
        for cid in sorted(contracts):
            lines.append(f"  - {cid}")
        sys.stdout.write("\n".join(lines) + "\n")

    if args.fail_on == "warning":
        return 2 if scoped_diags else 0
    return 2 if any(d.severity == "error" for d in scoped_diags) else 0


def _load_side(path_str: str, repo_name: str, extra_repos: dict[str, Path] | None = None):
    target = Path(path_str)
    if not target.exists():
        raise ConfigError(f"Path does not exist: {target}")
    repos = dict(extra_repos or {})
    repos[repo_name] = target
    ws = load_workspace(repos, has_manifest=bool(extra_repos))
    parse_errors = [
        d
        for d in ws.diagnostics
        if d.repo == repo_name and d.rule_id in {"WL001", "WL002", "WL003"} and d.severity == "error"
    ]
    if parse_errors:
        first = parse_errors[0]
        raise ConfigError(f"Failed to parse '{first.file}:{first.line}' ({first.rule_id}): {first.message}")
    resolve_callee_graph(ws.callees, ignore_unresolved=not bool(extra_repos))
    return ws


def _canonical_single_file_path(base_path: Path, head_path: Path) -> str:
    for p in (head_path.resolve(), base_path.resolve()):
        if p.parent.name == "workflows" and p.parent.parent.name == ".github":
            return f".github/workflows/{p.name}"
    return head_path.name


def _cmd_diff(args: argparse.Namespace) -> int:
    manifest_repos = load_manifest(Path(args.manifest)) if args.manifest else None
    repo_name = args.repo or ""
    base_ws = _load_side(args.base, repo_name, manifest_repos)
    head_ws = _load_side(args.head, repo_name, manifest_repos)

    if repo_name:
        base_set = {k: v for k, v in base_ws.callees.items() if v.repo == repo_name}
        head_set = {k: v for k, v in head_ws.callees.items() if v.repo == repo_name}
    else:
        base_set = dict(base_ws.callees)
        head_set = dict(head_ws.callees)

    base_path = Path(args.base)
    head_path = Path(args.head)
    if base_path.is_file() and head_path.is_file():
        canon_path = _canonical_single_file_path(base_path, head_path)
        canon_id = canonical_callee_id(repo_name, canon_path)
        if len(base_set) == 1:
            bc = next(iter(base_set.values()))
            bc.path = canon_path
            bc.id = canon_id
            base_set = {canon_id: bc}
        if len(head_set) == 1:
            hc = next(iter(head_set.values()))
            hc.path = canon_path
            hc.id = canon_id
            head_set = {canon_id: hc}

    result = diff_contracts(base_set, head_set)
    if manifest_repos:
        result.impacts = compute_blast_radius(result.changes, head_ws.callers, affected_channel=args.channel)

    if args.format == "json":
        sys.stdout.write(format_json(result.to_dict()))
    elif args.format == "markdown":
        sys.stdout.write(format_diff_markdown(result))
    elif args.format == "sarif":
        sys.stdout.write(format_diff_sarif(result))
    else:
        sys.stdout.write(format_diff_terminal(result))

    if args.fail_on == "warning":
        return 2 if any(c.severity in {"breaking", "additive"} for c in result.changes) else 0
    return 2 if any(c.severity == "breaking" for c in result.changes) else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="workflow-lab",
        description="Offline static contract verifier for GitHub Actions reusable workflows.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Validate workflow contracts, expressions, and policies.")
    p_check.add_argument("target", nargs="?", help="Workflow file or repository directory.")
    p_check.add_argument("--repo", help="Repository identifier (owner/repo) for single-target mode.")
    p_check.add_argument("--manifest", help="Path to offline workflow-lab.yaml manifest.")
    p_check.add_argument("--callees", help="Optional directory containing callee reusable workflows.")
    p_check.add_argument("--callees-repo", help="Repository identifier for --callees directory.")
    p_check.add_argument("--policy", help="Path to .workflow-lab.yml policy file.")
    p_check.add_argument("--format", choices=("terminal", "json", "markdown", "sarif"), default="terminal")
    p_check.add_argument("--fail-on", choices=("error", "warning", "breaking"), default="error")

    p_extract = sub.add_parser("extract", help="Extract canonical CalleeContract JSON from reusable workflows.")
    p_extract.add_argument("target", help="Workflow file or repository directory.")
    p_extract.add_argument("--repo", help="Repository identifier (owner/repo).")
    p_extract.add_argument("--manifest", help="Optional manifest for resolving nested callees.")
    p_extract.add_argument("--format", choices=("terminal", "json", "markdown"), default="json")
    p_extract.add_argument("--fail-on", choices=("error", "warning", "breaking"), default="error")

    p_diff = sub.add_parser("diff", help="Diff base vs head callee contracts and compute blast radius.")
    p_diff.add_argument("base", help="Base workflow file or repository directory.")
    p_diff.add_argument("head", help="Head workflow file or repository directory.")
    p_diff.add_argument("--repo", help="Repository identifier (owner/repo) being diffed.")
    p_diff.add_argument("--manifest", help="Offline workflow-lab.yaml manifest for blast-radius calculation.")
    p_diff.add_argument("--channel", help="Affected channel/tag ref to distinguish callers.")
    p_diff.add_argument("--format", choices=("terminal", "json", "markdown", "sarif"), default="terminal")
    p_diff.add_argument("--fail-on", choices=("error", "warning", "breaking"), default="breaking")

    p_check.set_defaults(func=_cmd_check)
    p_extract.set_defaults(func=_cmd_extract)
    p_diff.set_defaults(func=_cmd_diff)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ConfigError as exc:
        sys.stderr.write(f"workflow-lab error: {exc}\n")
        return 1
