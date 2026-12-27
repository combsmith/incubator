"""Offline replay and seeded-corpus evaluation helpers for SlopGuard graduation gates."""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from analyzer import analyze
from diff_parser import extract_from_diff
from models import Dependency, HttpResponse
from policy import Policy, default_policy
from registries import RegistryClient, escape_go_module

_SHA_RE = re.compile(r"[0-9a-f]{40}")
_CORPUS_NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=UTC)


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
    elapsed_ms: float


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
    if "\x00" in rel or rel.startswith("/"):
        return None
    if any(part == ".." for part in rel.replace("\\", "/").split("/")):
        return None
    proc = _run_git(git_bin, root, ["show", f"{spec_ref}:{rel}"])
    return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else None


def replay_git_commits(
    repo_root: Path,
    max_commits: int = 60,
    policy: Policy | None = None,
    client: RegistryClient | None = None,
) -> ReplaySummary:
    """Replay up to ``max_commits`` non-merge, non-root commits from ``repo_root``."""
    if max_commits < 1:
        raise ValueError("max_commits must be >= 1")
    root = repo_root.resolve()
    if not root.exists() or not (root / ".git").exists():
        raise ValueError(f"Not a git repository: {repo_root}")
    git_bin = shutil.which("git")
    if git_bin is None:
        raise ValueError("git not found on PATH")

    rev_proc = _run_git(git_bin, root, ["rev-list", "--no-merges", f"--max-count={max_commits}", "HEAD"])
    if rev_proc.returncode != 0:
        err = rev_proc.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"git rev-list failed: {err}")

    active_policy = policy if policy is not None else default_policy(root)
    active_client = client if client is not None else RegistryClient()

    raw_shas = [line.strip() for line in rev_proc.stdout.decode("utf-8", errors="replace").splitlines() if line.strip()]
    commits_scanned = 0
    total_deps = 0
    hard_blocks = 0
    warnings = 0
    unverified = 0
    timings_ms: list[float] = []
    ecosystem_totals: dict[str, int] = {}

    for sha in raw_shas:
        if not _valid_sha(sha):
            continue
        parent_ref = f"{sha}~1"
        parent_check = _run_git(git_bin, root, ["rev-parse", "--verify", parent_ref])
        if parent_check.returncode != 0:
            continue

        diff_proc = _run_git(
            git_bin,
            root,
            ["diff", "--no-ext-diff", "--no-renames", "--text", "--unified=0", f"{parent_ref}...{sha}", "--"],
        )
        if diff_proc.returncode != 0:
            continue

        diff_text = diff_proc.stdout.decode("utf-8", errors="replace")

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
        timings_ms.append(elapsed_ms)
        for dep in deps:
            ecosystem_totals[dep.ecosystem] = ecosystem_totals.get(dep.ecosystem, 0) + 1

    fp_rate = (hard_blocks / total_deps) if total_deps else 0.0
    p95_ms = _percentile_ms(timings_ms, 95.0)
    max_ms = max(timings_ms) if timings_ms else 0.0
    return ReplaySummary(
        commits_scanned=commits_scanned,
        total_dependencies_extracted=total_deps,
        hard_blocks=hard_blocks,
        warnings=warnings,
        unverified=unverified,
        hard_block_fp_rate=fp_rate,
        p95_ms=p95_ms,
        max_ms=max_ms,
        ecosystem_totals=ecosystem_totals,
    )


def _json_response(status: int, payload: object) -> HttpResponse:
    return HttpResponse(status, {}, json.dumps(payload).encode("utf-8"))


def _build_seeded_fixtures() -> tuple[
    list[Dependency], set[tuple[str, str]], set[tuple[str, str]], set[tuple[str, str]]
]:
    deps: list[Dependency] = []
    phantom_keys: set[tuple[str, str]] = set()
    collision_keys: set[tuple[str, str]] = set()
    hallusquat_keys: set[tuple[str, str]] = set()

    for eco, pref, filename, version in [
        ("pip", "phantom-py-", "requirements.txt", "1.0"),
        ("npm", "phantom-js-", "package.json", "1.0"),
        ("cargo", "phantom-rs-", "Cargo.toml", "1.0"),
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
        Dependency("pip", "est-py", "2.0", "requirements.txt", 30),
        Dependency("npm", "est-js", "3.0", "package.json", 30),
        Dependency("cargo", "est-rs", "1.5", "Cargo.toml", 30),
        Dependency("go", "github.com/Azure/est-go", "v1.2.0", "go.mod", 30),
        Dependency(
            "github_actions", "actions/checkout", "v4", ".github/workflows/ci.yml", 30, "", "workflow", "action"
        ),
    ]
    deps.extend(controls)

    collisions = [
        Dependency("pip", "cool_py", "1.0", "requirements.txt", 40),
        Dependency("pip", "ml_helper", "1.0", "requirements.txt", 41),
        Dependency("npm", "fast-fetch", "1.0", "package.json", 40),
        Dependency("cargo", "net_utils", "0.5", "Cargo.toml", 40),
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

    return deps, phantom_keys, collision_keys, hallusquat_keys


def _build_corpus_client() -> RegistryClient:
    esc_go = escape_go_module("github.com/Azure/est-go")
    routes: dict[str, HttpResponse] = {
        # Established controls (0 findings expected)
        "https://pypi.org/pypi/est-py/json": _json_response(
            200, {"releases": {"1.0": [{"upload_time_iso_8601": "2018-01-01T00:00:00Z"}]}}
        ),
        "https://registry.npmjs.org/est-js": _json_response(200, {"time": {"created": "2018-01-01T00:00:00Z"}}),
        "https://api.npmjs.org/downloads/point/last-week/est-js": _json_response(200, {"downloads": 50000}),
        "https://crates.io/api/v1/crates/est-rs": _json_response(
            200, {"crate": {"created_at": "2018-01-01T00:00:00Z", "recent_downloads": 90000}}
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
            200, {"releases": {"1.0": [{"upload_time_iso_8601": "2026-09-28T00:00:00Z"}]}}
        ),
        "https://pypi.org/pypi/ml-helper/json": _json_response(
            200, {"releases": {"1.0": [{"upload_time_iso_8601": "2026-09-28T00:00:00Z"}]}}
        ),
        "https://registry.npmjs.org/fast-fetch": _json_response(200, {"time": {"created": "2026-09-28T00:00:00Z"}}),
        "https://api.npmjs.org/downloads/point/last-week/fast-fetch": _json_response(200, {"downloads": 5000}),
        "https://crates.io/api/v1/crates/net_utils": _json_response(
            200, {"crate": {"created_at": "2026-09-28T00:00:00Z", "recent_downloads": 5000}}
        ),
        # Cross-registry collision counterparts on sibling ecosystems
        "https://registry.npmjs.org/cool_py": _json_response(200, {"time": {"created": "2020-01-01T00:00:00Z"}}),
        "https://crates.io/api/v1/crates/ml-helper": _json_response(
            200, {"crate": {"created_at": "2020-01-01T00:00:00Z", "recent_downloads": 15000}}
        ),
        "https://pypi.org/pypi/fast-fetch/json": _json_response(
            200, {"releases": {"1.0": [{"upload_time_iso_8601": "2020-01-01T00:00:00Z"}]}}
        ),
        "https://registry.npmjs.org/net-utils": _json_response(200, {"time": {"created": "2020-01-01T00:00:00Z"}}),
    }

    def _transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        del headers, timeout
        return routes.get(url, HttpResponse(404, {}, b"{}"))

    return RegistryClient(transport=_transport, max_retries=0, now_fn=lambda: _CORPUS_NOW)


def evaluate_seeded_corpus(client: RegistryClient | None = None) -> CorpusSummary:
    """Evaluate the deterministic seeded phantom, collision, and HalluSquatting corpus."""
    deps, phantom_keys, collision_keys, hallusquat_keys = _build_seeded_fixtures()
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
        elapsed_ms=elapsed_ms,
    )
