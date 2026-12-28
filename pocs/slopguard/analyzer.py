"""Core SlopGuard analysis engine (FR-3..FR-9)."""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from models import Dependency, Finding, LookupResult, ScanReport
from policy import Policy, canonicalize_name
from registries import RegistryClient, npm_collision_variants

_CROSS_ECOS = ("pip", "npm", "cargo")


@dataclass(frozen=True)
class _Outcome:
    findings: tuple[Finding, ...]
    outages: int
    clean: bool


def _emit(
    policy: Policy,
    rule_id: str,
    dep: Dependency,
    message: str,
    url: str = "",
    *,
    force_status: str | None = None,
    details: dict[str, object] | None = None,
) -> Finding | None:
    sev = policy.rule_severity(rule_id)
    if sev == "off":
        return None
    return Finding(
        rule_id,
        sev,
        force_status or sev,
        dep.ecosystem,
        dep.name,
        dep.file,
        dep.line,
        message,
        url,
        dict(details or {}),
    )


def _unverified(policy: Policy, dep: Dependency, label: str, res: LookupResult, outage: bool = True) -> _Outcome:
    f = _emit(
        policy,
        "SG008",
        dep,
        f"Unable to verify {label}: {res.error or 'registry error'}",
        res.url,
        force_status="unverified",
        details={"status_code": res.status_code, "error": res.error},
    )
    return _Outcome((f,) if f else (), 1 if outage else 0, False)


def _lookup(dep: Dependency, client: RegistryClient) -> LookupResult:
    if dep.ecosystem == "pip":
        return client.check_pypi(dep.name)
    if dep.ecosystem == "npm":
        return client.check_npm(dep.name)
    if dep.ecosystem == "cargo":
        return client.check_cargo(dep.name)
    if dep.ecosystem == "go":
        return client.check_go(dep.name, dep.version)
    if dep.ecosystem == "github_actions":
        owner, repo = dep.name.split("/", 1)
        return client.check_github_action(owner, repo, dep.version or "HEAD", dep.subpath, dep.ref_kind or "action")
    if dep.ecosystem == "install_url":
        if dep.ref_kind == "npx":
            return client.check_npm(dep.name, include_downloads=False)
        if dep.ref_kind == "uvx":
            return client.check_pypi(dep.name)
        owner, repo = dep.name.split("/", 1)
        return client.check_github_repo(owner, repo)
    return LookupResult(None, error=f"Unsupported ecosystem: {dep.ecosystem}")


def _policy_targets(dep: Dependency) -> list[tuple[str, str]]:
    if dep.ecosystem == "github_actions":
        keys = [dep.name]
        if dep.subpath:
            keys.append(f"{dep.name}/{dep.subpath}")
        if dep.version:
            keys.append(f"{dep.name}@{dep.version}")
        if dep.subpath and dep.version:
            keys.append(f"{dep.name}/{dep.subpath}@{dep.version}")
        return [("github_actions", k) for k in keys]
    targets = [(dep.ecosystem, dep.name)]
    if dep.ecosystem == "install_url":
        if dep.ref_kind == "npx":
            targets.append(("npm", dep.name))
        elif dep.ref_kind == "uvx":
            targets.append(("pip", dep.name))
    return targets


def _established(res: LookupResult, policy: Policy) -> bool:
    if res.age_status != "ok" or res.age_days is None or res.age_days < policy.established_min_age_days:
        return False
    if res.downloads_status == "not_applicable":
        return True
    return (
        res.downloads_status == "ok" and res.downloads is not None and res.downloads >= policy.established_min_downloads
    )


def _cross_registry(
    dep: Dependency, primary: LookupResult, policy: Policy, client: RegistryClient
) -> tuple[Finding | None, list[Finding], int]:
    if dep.ecosystem not in _CROSS_ECOS or (dep.ecosystem == "npm" and dep.name.startswith("@")):
        return None, [], 0
    if canonicalize_name("pip", dep.name) in policy.allow_cross_registry or _established(primary, policy):
        return None, [], 0
    # During a downloads outage, established status cannot be ruled out for old packages (SG008 reports the outage).
    if (
        primary.age_status == "ok"
        and primary.age_days is not None
        and primary.age_days >= policy.established_min_age_days
        and primary.downloads_status == "unverified"
    ):
        return None, [], 0
    hits: list[str] = []
    unverified: list[Finding] = []
    outages = 0
    first_url = ""
    for other in _CROSS_ECOS:
        if other == dep.ecosystem:
            continue
        variants = npm_collision_variants(dep.name) if other in {"npm", "cargo"} else [dep.name]
        for variant in variants:
            res = client.check_existence_only(other, variant)
            if res.exists is True:
                hits.append(f"{other}:{variant}")
                first_url = first_url or res.url
                break
            if res.exists is None:
                outages += 1
                uf = _emit(
                    policy,
                    "SG008",
                    dep,
                    f"Unable to verify cross-registry collision on {other} ({variant}): {res.error or 'registry error'}",
                    res.url,
                    force_status="unverified",
                    details={"status_code": res.status_code, "error": res.error, "target_registry": other},
                )
                if uf:
                    unverified.append(uf)
    coll = (
        _emit(
            policy,
            "SG006",
            dep,
            f"Cross-registry name collision ({', '.join(hits)})",
            first_url,
            details={"collisions": hits},
        )
        if hits
        else None
    )
    return coll, unverified, outages


def _check_local_action(dep: Dependency, policy: Policy, repo_root: Path | None) -> _Outcome:
    if repo_root is None:
        return _unverified(policy, dep, "local action", LookupResult(None, error="No repo root provided"), outage=False)
    root = repo_root.resolve()
    target = (root / dep.name).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        f = _emit(
            policy,
            "SG002",
            dep,
            f"Local action escapes repo root: {dep.name}",
            details={"detail": "invalid_local_path"},
        )
        return _Outcome((f,) if f else (), 0, f is None)
    if target.is_dir() and any((target / name).is_file() for name in ("action.yml", "action.yaml", "Dockerfile")):
        return _Outcome((), 0, True)
    # `jobs.<id>.uses: ./.github/workflows/<file>.yml` names a reusable workflow file, not an action directory.
    workflows_dir = (root / ".github" / "workflows").resolve()
    if target.suffix.lower() in {".yml", ".yaml"} and target.is_relative_to(workflows_dir) and target.is_file():
        return _Outcome((), 0, True)
    f = _emit(
        policy, "SG002", dep, f"Local action missing definition: {dep.name}", details={"detail": "missing_local_action"}
    )
    return _Outcome((f,) if f else (), 0, f is None)


def _eval_one(dep: Dependency, policy: Policy, client: RegistryClient, repo_root: Path | None = None) -> _Outcome:
    targets = _policy_targets(dep)
    # Security invariant: allowlisted/internal-prefix entries never hit public registries.
    if any(policy.is_allowlisted(e, n) or policy.matches_internal_prefix(e, n) for e, n in targets):
        return _Outcome((), 0, True)
    # FR-4: blocklist hard-blocks even if subsequently squatted (including npx->npm and uvx->pip).
    for eco, name in targets:
        if policy.is_blocklisted(eco, name):
            f = _emit(
                policy,
                "SG003",
                dep,
                f"'{dep.name}' matches hallucination blocklist ({eco})",
                details={"blocklist_match": True, "matched_ecosystem": eco},
            )
            if f is not None:
                return _Outcome((f,), 0, False)
    if dep.ecosystem == "install_url" and dep.ref_kind in {"repo", "skill"} and policy.is_trusted_org(dep.name):
        return _Outcome((), 0, True)

    if dep.ecosystem == "github_actions":
        if dep.name.startswith("./"):
            return _check_local_action(dep, policy, repo_root)
        if dep.name.startswith("docker://"):
            return _unverified(
                policy,
                dep,
                "docker action",
                LookupResult(None, error="Docker action references are not verified"),
                outage=False,
            )

    res = _lookup(dep, client)
    if res.exists is None:
        return _unverified(policy, dep, dep.ecosystem, res)

    if dep.ecosystem == "install_url":
        if res.exists is False:
            f = _emit(
                policy,
                "SG007",
                dep,
                f"Referenced {dep.ref_kind or 'install'} target not found (possible HalluSquatting)",
                res.url,
                details={"ref_kind": dep.ref_kind},
            )
            return _Outcome((f,) if f else (), 0, f is None)
        return _Outcome((), 0, True)

    if dep.ecosystem == "github_actions":
        if res.exists is False:
            if res.detail == "missing_repo" and policy.is_trusted_org(dep.name):
                f = _emit(
                    policy,
                    "SG002",
                    dep,
                    f"Trusted-org action returned {res.status_code}; cannot verify private repo",
                    res.url,
                    force_status="unverified",
                    details={"trusted_org": True, "detail": res.detail},
                )
                return _Outcome((f,) if f else (), 0, False)
            reason = (res.detail or "missing_ref").replace("_", " ")
            f = _emit(
                policy,
                "SG002",
                dep,
                f"GitHub Action failed ({reason}): {dep.name}@{dep.version}",
                res.url,
                details={"detail": res.detail},
            )
            return _Outcome((f,) if f else (), 0, f is None)
        return _Outcome((), 0, True)

    if res.exists is False:
        f = _emit(
            policy,
            "SG001",
            dep,
            f"Package '{dep.name}' not found on {dep.ecosystem} registry",
            res.url,
            details={"status_code": res.status_code},
        )
        return _Outcome((f,) if f else (), 0, f is None)

    findings: list[Finding] = []
    min_age = policy.min_age_days.get(dep.ecosystem, 30)
    if res.age_status == "unverified_age":
        if f := _emit(
            policy,
            "SG004",
            dep,
            f"Package age unavailable (unverified_age) on {dep.ecosystem}",
            res.url,
            force_status="unverified",
            details={"age_status": "unverified_age"},
        ):
            findings.append(f)
    elif res.age_days is not None and res.age_days < min_age:
        if f := _emit(
            policy,
            "SG004",
            dep,
            f"Package age is {res.age_days} days (< {min_age})",
            res.url,
            details={"age_days": res.age_days},
        ):
            findings.append(f)

    outages = 0
    if res.downloads_status == "unverified":
        outages += 1
        if f := _emit(
            policy,
            "SG008",
            dep,
            f"Unable to verify {dep.ecosystem} download count: {res.error or 'downloads lookup failed'}",
            res.url,
            force_status="unverified",
            details={"downloads_status": "unverified"},
        ):
            findings.append(f)

    min_dl = policy.min_downloads.get(dep.ecosystem, 0)
    if res.downloads_status == "ok" and res.downloads is not None and min_dl > 0 and res.downloads < min_dl:
        if f := _emit(
            policy,
            "SG005",
            dep,
            f"Downloads ({res.downloads}) below threshold ({min_dl})",
            res.url,
            details={"downloads": res.downloads},
        ):
            findings.append(f)

    coll, cross_unver, cross_outages = _cross_registry(dep, res, policy, client)
    if coll:
        findings.append(coll)
    findings.extend(cross_unver)
    outages += cross_outages
    return _Outcome(tuple(findings), outages, not findings and outages == 0)


def analyze(
    dependencies: Sequence[Dependency],
    policy: Policy,
    client: RegistryClient,
    fail_on_registry_error: bool = False,
    max_workers: int = 8,
    repo_root: Path | None = None,
) -> ScanReport:
    """Evaluate dependencies concurrently and return a deterministic ScanReport."""
    workers = max(1, max_workers)
    if workers == 1 or len(dependencies) <= 1:
        outcomes = [_eval_one(d, policy, client, repo_root) for d in dependencies]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(lambda d: _eval_one(d, policy, client, repo_root), dependencies))
    all_f = tuple(
        sorted(
            (f for o in outcomes for f in o.findings), key=lambda f: (f.file, f.line, f.ecosystem, f.name, f.rule_id)
        )
    )
    outages = sum(o.outages for o in outcomes)
    blocks = sum(1 for f in all_f if f.status == "block")
    warns = sum(1 for f in all_f if f.status == "warn")
    unver = sum(1 for f in all_f if f.status == "unverified")
    code = 2 if blocks else (3 if fail_on_registry_error and outages else 0)
    return ScanReport("1.0", all_f, len(dependencies), unver, blocks, warns, sum(o.clean for o in outcomes), code)
