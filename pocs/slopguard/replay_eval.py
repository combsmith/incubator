"""Offline replay and seeded-corpus evaluation helpers for SlopGuard graduation gates."""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from analyzer import analyze
from diff_parser import extract_from_diff
from models import Dependency, HttpResponse
from policy import Policy, default_policy
from registries import RegistryClient, escape_go_module

_SHA_RE = re.compile(r"[0-9a-f]{40}")
_CORPUS_NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=UTC)
_REQ_TXT = "requirements.txt"
_PKG_JSON = "package.json"
_CARGO_TOML = "Cargo.toml"
_EST_TS = "2018-01-01T00:00:00Z"
_RECENT_90D_TS = "2026-09-28T00:00:00Z"
_SIBLING_TS = "2020-01-01T00:00:00Z"


@dataclass(frozen=True)
class ReplaySummary:
    commits_scanned: int
    total_dependencies_extracted: int
    hard_blocks: int
    warnings: int
    unverified: int
    hard_block_fp_rate: float
    p95_ms: float
    max_ms: float
    ecosystem_totals: dict[str, int]
    commits_with_entries: int = 0
    markdown_commits: int = 0
    workflow_commits: int = 0
    unverified_shas: tuple[str, ...] = ()


@dataclass(frozen=True)
class CorpusSummary:
    phantom_total: int
    phantom_blocked: int
    phantom_recall: float
    collision_total: int
    collision_flagged: int
    hallusquat_total: int
    hallusquat_flagged: int
    warning_flag_rate: float
    control_total: int
    control_false_positives: int
    unverified_count: int
    elapsed_ms: float


def _touched_paths(diff_text: str) -> list[str]:
    """Return head-side paths touched by a unified diff in linear time."""
    paths: list[str] = []
    prefix_hdr = "diff --git a/"
    prefix_len = len(prefix_hdr)
    for line in diff_text.splitlines():
        if not line.startswith(prefix_hdr):
            continue
        rest = line[prefix_len:]
        if len(rest) >= 5 and (len(rest) - 3) % 2 == 0:
            mid = (len(rest) - 3) // 2
            if rest[mid : mid + 3] == " b/" and rest[:mid] == rest[mid + 3 :]:
                paths.append(rest[mid + 3 :])
                continue
        old_path, sep, head_path = rest.rpartition(" b/")
        if old_path and sep and head_path:
            paths.append(head_path)
    return paths


def _percentile_ms(samples: list[float], pct: float) -> float:
    """Return the linear-interpolated percentile from millisecond timing samples."""
    if not samples:
        return 0.0
    ordered = sorted(samples)
    clamped = max(0.0, min(100.0, pct))
    pos = (len(ordered) - 1) * (clamped / 100.0)
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def _valid_sha(sha: str) -> bool:
    return bool(_SHA_RE.fullmatch(sha))


def _fail_closed_client() -> RegistryClient:
    """Return an offline fail-closed client that reports HTTP 503 without network calls."""

    def _transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        del url, headers, timeout
        return HttpResponse(503, {}, b"")

    return RegistryClient(transport=_transport, max_retries=0)


def _run_git(git_bin: str, root: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [git_bin, *args],
        cwd=str(root),
        shell=False,
        capture_output=True,
        text=False,
        check=False,
    )


def _git_show(git_bin: str, root: Path, spec_ref: str, rel: str) -> str | None:
    if not spec_ref or spec_ref.startswith("-") or "\x00" in spec_ref or "\x00" in rel or rel.startswith(("/", "\\")):
        return None
    if any(part == ".." for part in rel.replace("\\", "/").split("/")):
        return None
    proc = _run_git(git_bin, root, ["show", f"{spec_ref}:{rel}"])
    return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else None


def _list_replay_shas(repo_root: Path, max_commits: int, start_ref: str) -> tuple[str, Path, list[str]]:
    if max_commits < 1:
        raise ValueError("max_commits must be >= 1")
    if start_ref != "HEAD" and not _valid_sha(start_ref):
        raise ValueError(f"Invalid start_ref: {start_ref!r}")
    root = repo_root.resolve()
    if not root.exists() or not (root / ".git").exists():
        raise ValueError(f"Not a git repository: {repo_root}")
    git_bin = shutil.which("git")
    if git_bin is None:
        raise ValueError("git not found on PATH")
    rev_proc = _run_git(git_bin, root, ["rev-list", "--no-merges", f"--max-count={max_commits}", start_ref])
    if rev_proc.returncode != 0:
        err = rev_proc.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"git rev-list failed: {err}")
    shas = [line.strip() for line in rev_proc.stdout.decode("utf-8", errors="replace").splitlines() if line.strip()]
    return git_bin, root, shas


def _commit_diff(git_bin: str, root: Path, sha: str) -> str | None:
    if not _valid_sha(sha):
        return None
    parent_ref = f"{sha}~1"
    if _run_git(git_bin, root, ["rev-parse", "--verify", parent_ref]).returncode != 0:
        return None
    diff_proc = _run_git(
        git_bin,
        root,
        [
            "diff",
            "--no-color",
            "--no-textconv",
            "--no-ext-diff",
            "--no-renames",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--text",
            "--unified=0",
            f"{parent_ref}...{sha}",
            "--",
        ],
    )
    if diff_proc.returncode != 0:
        err = diff_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git diff failed for {sha}: {err}")
    return diff_proc.stdout.decode("utf-8", errors="replace")


def replay_git_commits(
    repo_root: Path,
    max_commits: int = 60,
    policy: Policy | None = None,
    client: RegistryClient | None = None,
    start_ref: str = "HEAD",
) -> ReplaySummary:
    """Replay up to ``max_commits`` non-merge, non-root commits from ``start_ref``."""
    git_bin, root, raw_shas = _list_replay_shas(repo_root, max_commits, start_ref)
    active_policy = default_policy(root) if policy is None else policy
    active_client = _fail_closed_client() if client is None else client

    commits_scanned = 0
    total_deps = 0
    hard_blocks = 0
    warnings = 0
    unverified = 0
    timings_ms: list[float] = []
    commits_with_entries = markdown_commits = workflow_commits = 0
    unverified_shas: list[str] = []
    ecosystem_totals: Counter[str] = Counter()

    for sha in raw_shas:
        diff_text = _commit_diff(git_bin, root, sha)
        if diff_text is None:
            continue
        parent_ref = f"{sha}~1"

        def _head_reader(rel: str, cur_sha: str = sha) -> str | None:
            return _git_show(git_bin, root, cur_sha, rel)

        def _base_reader(rel: str, cur_parent: str = parent_ref) -> str | None:
            return _git_show(git_bin, root, cur_parent, rel)

        t0 = time.perf_counter()
        deps = extract_from_diff(
            diff_text,
            _head_reader,
            active_policy.skip_local_actions,
            active_policy.skip_docker_actions,
            base_reader=_base_reader,
        )
        report = analyze(deps, active_policy, active_client, repo_root=root)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        commits_scanned += 1
        total_deps += len(deps)
        hard_blocks += report.hard_block_count
        warnings += report.warning_count
        unverified += report.unverified_count
        if deps:
            commits_with_entries += 1
        paths = _touched_paths(diff_text)
        if any(p.lower().endswith((".md", ".markdown")) for p in paths):
            markdown_commits += 1
        if any(p.startswith(".github/workflows/") for p in paths):
            workflow_commits += 1
        if report.unverified_count:
            unverified_shas.append(sha)
        timings_ms.append(elapsed_ms)
        ecosystem_totals.update(dep.ecosystem for dep in deps)

    fp_rate = (hard_blocks / total_deps) if total_deps else 0.0
    return ReplaySummary(
        commits_scanned=commits_scanned,
        total_dependencies_extracted=total_deps,
        hard_blocks=hard_blocks,
        warnings=warnings,
        unverified=unverified,
        hard_block_fp_rate=fp_rate,
        p95_ms=_percentile_ms(timings_ms, 95.0),
        max_ms=max(timings_ms, default=0.0),
        ecosystem_totals=dict(ecosystem_totals),
        commits_with_entries=commits_with_entries,
        markdown_commits=markdown_commits,
        workflow_commits=workflow_commits,
        unverified_shas=tuple(unverified_shas),
    )


def _json_response(status: int, payload: object) -> HttpResponse:
    return HttpResponse(status, {}, json.dumps(payload).encode("utf-8"))


def _build_seeded_fixtures() -> tuple[
    list[Dependency],
    set[tuple[str, str]],
    set[tuple[str, str]],
    set[tuple[str, str]],
    set[tuple[str, str]],
]:
    deps: list[Dependency] = []
    phantom_keys: set[tuple[str, str]] = set()
    collision_keys: set[tuple[str, str]] = set()
    hallusquat_keys: set[tuple[str, str]] = set()
    control_keys: set[tuple[str, str]] = set()

    for eco, pref, filename, version in [
        ("pip", "phantom-py-", _REQ_TXT, "1.0"),
        ("npm", "phantom-js-", _PKG_JSON, "1.0"),
        ("cargo", "phantom-rs-", _CARGO_TOML, "1.0"),
        ("go", "example.invalid/OrgCap/phantom-go-", "go.mod", "v1.0.0"),
        ("github_actions", "ghost-org/fake-action-", ".github/workflows/ci.yml", "v1"),
    ]:
        for idx in range(12):
            name = f"{pref}{idx}"
            src = "workflow" if eco == "github_actions" else "manifest"
            ref_kind = "action" if eco == "github_actions" else None
            deps.append(Dependency(eco, name, version, filename, idx + 1, "", src, ref_kind))
            phantom_keys.add((eco, name))

    controls = [
        Dependency("pip", "est-py", "2.0", _REQ_TXT, 30),
        Dependency("npm", "est-js", "3.0", _PKG_JSON, 30),
        Dependency("cargo", "est-rs", "1.5", _CARGO_TOML, 30),
        Dependency("go", "github.com/Azure/est-go", "v1.2.0", "go.mod", 30),
        Dependency(
            "github_actions", "actions/checkout", "v4", ".github/workflows/ci.yml", 30, "", "workflow", "action"
        ),
    ]
    for dep in controls:
        deps.append(dep)
        control_keys.add((dep.ecosystem, dep.name))

    collisions = [
        Dependency("pip", "cool_py", "1.0", _REQ_TXT, 40),
        Dependency("pip", "ml_helper", "1.0", _REQ_TXT, 41),
        Dependency("npm", "fast-fetch", "1.0", _PKG_JSON, 40),
        Dependency("cargo", "net_utils", "0.5", _CARGO_TOML, 40),
    ]
    for dep in collisions:
        deps.append(dep)
        collision_keys.add((dep.ecosystem, dep.name))

    hallusquats = [
        Dependency("install_url", "ghost-org/hallucinated-repo", None, "AGENTS.md", 10, "", "install_ref", "repo"),
        Dependency(
            "install_url", "ghost-org/fake-agent-skill", None, "docs/install.md", 11, "", "install_ref", "skill"
        ),
        Dependency("install_url", "ghost-npx-cli", None, "README.md", 12, "", "install_ref", "npx"),
        Dependency("install_url", "ghost-uvx-tool", None, "README.md", 13, "", "install_ref", "uvx"),
    ]
    for dep in hallusquats:
        deps.append(dep)
        hallusquat_keys.add((dep.ecosystem, dep.name))

    return deps, phantom_keys, collision_keys, hallusquat_keys, control_keys


def _build_corpus_client() -> RegistryClient:
    esc_go = escape_go_module("github.com/Azure/est-go")
    routes: dict[str, HttpResponse] = {
        # Established controls (0 findings expected)
        "https://pypi.org/pypi/est-py/json": _json_response(
            200, {"releases": {"1.0": [{"upload_time_iso_8601": _EST_TS}]}}
        ),
        "https://registry.npmjs.org/est-js": _json_response(200, {"time": {"created": _EST_TS}}),
        "https://api.npmjs.org/downloads/point/last-week/est-js": _json_response(200, {"downloads": 50000}),
        "https://crates.io/api/v1/crates/est-rs": _json_response(
            200, {"crate": {"created_at": _EST_TS, "recent_downloads": 90000}}
        ),
        f"https://proxy.golang.org/{esc_go}/@v/v1.2.0.info": _json_response(200, {"Time": "2024-01-01T00:00:00Z"}),
        f"https://proxy.golang.org/{esc_go}/@v/list": HttpResponse(200, {}, b"v1.0.0\nv1.2.0\n"),
        f"https://proxy.golang.org/{esc_go}/@v/v1.0.0.info": _json_response(200, {"Time": "2019-01-01T00:00:00Z"}),
        "https://api.github.com/repos/actions/checkout": _json_response(200, {}),
        "https://api.github.com/repos/actions/checkout/commits/v4": _json_response(200, {}),
        "https://api.github.com/repos/actions/checkout/contents/action.yml?ref=v4": _json_response(
            200, {"type": "file"}
        ),
        # Cross-registry collision primary entries (age 90d: above min_age_days=30, below established=365)
        "https://pypi.org/pypi/cool-py/json": _json_response(
            200, {"releases": {"1.0": [{"upload_time_iso_8601": _RECENT_90D_TS}]}}
        ),
        "https://pypi.org/pypi/ml-helper/json": _json_response(
            200, {"releases": {"1.0": [{"upload_time_iso_8601": _RECENT_90D_TS}]}}
        ),
        "https://registry.npmjs.org/fast-fetch": _json_response(200, {"time": {"created": _RECENT_90D_TS}}),
        "https://api.npmjs.org/downloads/point/last-week/fast-fetch": _json_response(200, {"downloads": 5000}),
        "https://crates.io/api/v1/crates/net_utils": _json_response(
            200, {"crate": {"created_at": _RECENT_90D_TS, "recent_downloads": 5000}}
        ),
        # Cross-registry collision counterparts on sibling ecosystems
        "https://registry.npmjs.org/cool_py": _json_response(200, {"time": {"created": _SIBLING_TS}}),
        "https://crates.io/api/v1/crates/ml-helper": _json_response(
            200, {"crate": {"created_at": _SIBLING_TS, "recent_downloads": 15000}}
        ),
        "https://pypi.org/pypi/fast-fetch/json": _json_response(
            200, {"releases": {"1.0": [{"upload_time_iso_8601": _SIBLING_TS}]}}
        ),
        "https://registry.npmjs.org/net-utils": _json_response(200, {"time": {"created": _SIBLING_TS}}),
    }

    def _transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        del headers, timeout
        return routes.get(url, HttpResponse(404, {}, b"{}"))

    return RegistryClient(transport=_transport, max_retries=0, now_fn=lambda: _CORPUS_NOW)


def evaluate_seeded_corpus(client: RegistryClient | None = None) -> CorpusSummary:
    """Evaluate the deterministic seeded phantom, collision, and HalluSquatting corpus."""
    deps, phantom_keys, collision_keys, hallusquat_keys, control_keys = _build_seeded_fixtures()
    active_client = client if client is not None else _build_corpus_client()

    t0 = time.perf_counter()
    report = analyze(deps, default_policy(), active_client)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    blocked_keys = {(f.ecosystem, f.name) for f in report.findings if f.status == "block"}
    collision_warn_keys = {
        (f.ecosystem, f.name) for f in report.findings if f.rule_id == "SG006" and f.status == "warn"
    }
    hallusquat_warn_keys = {
        (f.ecosystem, f.name) for f in report.findings if f.rule_id == "SG007" and f.status == "warn"
    }
    flagged_control_keys = control_keys & {(f.ecosystem, f.name) for f in report.findings}

    phantom_total = len(phantom_keys)
    phantom_blocked = len(phantom_keys & blocked_keys)
    collision_total = len(collision_keys)
    collision_flagged = len(collision_keys & collision_warn_keys)
    hallusquat_total = len(hallusquat_keys)
    hallusquat_flagged = len(hallusquat_keys & hallusquat_warn_keys)
    warn_total = collision_total + hallusquat_total
    warn_flagged = collision_flagged + hallusquat_flagged

    return CorpusSummary(
        phantom_total=phantom_total,
        phantom_blocked=phantom_blocked,
        phantom_recall=(phantom_blocked / phantom_total) if phantom_total else 0.0,
        collision_total=collision_total,
        collision_flagged=collision_flagged,
        hallusquat_total=hallusquat_total,
        hallusquat_flagged=hallusquat_flagged,
        warning_flag_rate=(warn_flagged / warn_total) if warn_total else 0.0,
        control_total=len(control_keys),
        control_false_positives=len(flagged_control_keys),
        unverified_count=report.unverified_count,
        elapsed_ms=elapsed_ms,
    )


PINNED_INCUBATOR_SHA = "c70e64882362ade27c61871e196c9a8737812bfe"

_KNOWN_PYPI_PACKAGES = frozenset(
    {
        "ast-serialize",
        "coverage",
        "iniconfig",
        "librt",
        "mypy",
        "mypy-extensions",
        "packaging",
        "pathspec",
        "pluggy",
        "pygments",
        "pytest",
        "pytest-cov",
        "pyyaml",
        "ruff",
        "types-pyyaml",
        "typing-extensions",
    }
)

_KNOWN_PUBLIC_GITHUB_REPOS = frozenset(
    {
        "0xtoxsec/slopcheck",
        "actions/checkout",
        "actions/deploy-pages",
        "actions/download-artifact",
        "actions/setup-python",
        "actions/upload-artifact",
        "actions/upload-pages-artifact",
        "aikidosec/safe-chain",
        "anthropics/claude-code-action",
        "combsmith/.github",
        "erayaha/slop-scan",
        "icloud-photos-downloader/icloud_photos_downloader",
        "petry-projects/.github",
        "petry-projects/.github-private",
        "pypa/pip-audit",
        "redhat-community-ai-tools/harness-eval",
        "sonarsource/sonarqube-scan-action",
    }
)

_EXPECTED_ECOSYSTEMS = {"github_actions": 50, "pip": 33, "install_url": 14}
_EXPECTED_UNVERIFIED_PREFIXES = ["d9d1aaa", "5da84b2"]


def _github_repo_response(parts: list[str]) -> HttpResponse:
    repo_name = parts[2].lower()
    slug = f"{parts[1].lower()}/{repo_name}"
    if slug not in _KNOWN_PUBLIC_GITHUB_REPOS:
        return HttpResponse(404, {}, b"{}")
    if len(parts) == 3 or (len(parts) == 5 and parts[3] == "commits"):
        return _json_response(200, {})
    if len(parts) >= 5 and parts[3] == "contents":
        if repo_name.startswith(".github") and parts[-1].lower().endswith((".yml", ".yaml")):
            return _json_response(200, {"type": "file"})
        if not repo_name.startswith(".github") and parts[4:] == ["action.yml"]:
            return _json_response(200, {"type": "file"})
    return HttpResponse(404, {}, b"{}")


def incubator_offline_client() -> RegistryClient:
    """Deterministic offline client modeling real incubator deps, actions, and doc repos."""

    def _transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        del headers, timeout
        parsed = urlparse(url)
        parts = [seg for seg in parsed.path.split("/") if seg]
        if parsed.hostname == "pypi.org" and len(parts) == 3 and parts[0] == "pypi" and parts[2] == "json":
            if parts[1].lower() in _KNOWN_PYPI_PACKAGES:
                return _json_response(200, {"releases": {"1.0": [{"upload_time_iso_8601": _SIBLING_TS}]}})
            return HttpResponse(404, {}, b"{}")
        if parsed.hostname == "api.github.com" and len(parts) >= 3 and parts[0] == "repos":
            return _github_repo_response(parts)
        return HttpResponse(503, {}, b"")

    return RegistryClient(transport=_transport, max_retries=0, now_fn=lambda: _CORPUS_NOW)


def _require_full_history(repo_root: Path) -> None:
    git_bin = shutil.which("git")
    if git_bin is None:
        raise RuntimeError("git not found on PATH")
    proc = _run_git(git_bin, repo_root.resolve(), ["rev-parse", "--is-shallow-repository"])
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git rev-parse --is-shallow-repository failed: {err}")
    if proc.stdout.decode("utf-8").strip() == "true":
        raise RuntimeError("Shallow git checkout cannot verify the 60-commit incubator baseline.")


def _check_baseline_summary(summary: ReplaySummary) -> None:
    checks = [
        (summary.commits_scanned == 60, f"commits_scanned={summary.commits_scanned} != 60"),
        (summary.total_dependencies_extracted == 97, f"total_deps={summary.total_dependencies_extracted} != 97"),
        (summary.hard_blocks == 0, f"hard_blocks={summary.hard_blocks} != 0"),
        (summary.warnings == 0, f"warnings={summary.warnings} != 0"),
        (summary.unverified == 2, f"unverified={summary.unverified} != 2"),
        (
            math.isclose(summary.hard_block_fp_rate, 0.0, abs_tol=1e-12),
            f"hard_block_fp_rate={summary.hard_block_fp_rate} != 0.0",
        ),
        (summary.ecosystem_totals == _EXPECTED_ECOSYSTEMS, f"ecosystem_totals={summary.ecosystem_totals}"),
        (summary.commits_with_entries == 26, f"commits_with_entries={summary.commits_with_entries} != 26"),
        (summary.markdown_commits == 23, f"markdown_commits={summary.markdown_commits} != 23"),
        (summary.workflow_commits == 36, f"workflow_commits={summary.workflow_commits} != 36"),
        (
            [s[:7] for s in summary.unverified_shas] == _EXPECTED_UNVERIFIED_PREFIXES,
            f"unverified_shas={[s[:7] for s in summary.unverified_shas]}",
        ),
        (summary.p95_ms < 15000.0, f"p95_ms={summary.p95_ms} >= 15000"),
    ]
    failures = [msg for ok, msg in checks if not ok]
    if failures:
        raise ValueError("Incubator baseline mismatch: " + "; ".join(failures))


def verify_incubator_baseline(repo_root: Path, client: RegistryClient | None = None) -> ReplaySummary:
    """Replay the pinned 60-commit incubator baseline and fail closed on shallow clones or drift."""
    _require_full_history(repo_root)
    policy = replace(default_policy(), trusted_orgs=frozenset({"combsmith"}))
    active_client = client if client is not None else incubator_offline_client()
    summary = replay_git_commits(
        repo_root,
        max_commits=60,
        policy=policy,
        client=active_client,
        start_ref=PINNED_INCUBATOR_SHA,
    )
    _check_baseline_summary(summary)
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SlopGuard offline replay and baseline verifier.")
    parser.add_argument("--verify-incubator", action="store_true", help="Verify pinned 60-commit incubator baseline.")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args(argv)
    if not args.verify_incubator:
        parser.error("Specify --verify-incubator")
    summary = verify_incubator_baseline(args.repo_root)
    print(
        f"OK: {summary.commits_scanned} commits, {summary.total_dependencies_extracted} entries, "
        f"hard_blocks={summary.hard_blocks}, warnings={summary.warnings}, unverified={summary.unverified}, "
        f"p95_ms={summary.p95_ms:.2f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
