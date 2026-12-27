"""Layer 1 — Static workflow privilege-separation & waiver auditor (FR-1..FR-3)."""

from __future__ import annotations

import fnmatch
import posixpath
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

DEFAULT_AGENT_PATTERNS: tuple[str, ...] = (
    "anthropics/claude-code-action",
    "combsmith/.github/.github/workflows/persona-mention-reusable.yml",
    "combsmith/.github/.github/workflows/pr-review-mention-reusable.yml",
    "combsmith/.github/.github/workflows/pr-auto-review-reusable.yml",
    "combsmith/.github/.github/workflows/feature-ideation-reusable.yml",
    "combsmith/.github-private/.github/workflows/decision-brief-reusable.yml",
    "combsmith/.github-private/.github/workflows/dev-lead-reusable.yml",
)
WRITE_SCOPES = (
    "actions",
    "attestations",
    "checks",
    "contents",
    "deployments",
    "discussions",
    "id-token",
    "issues",
    "packages",
    "pages",
    "pull-requests",
    "security-events",
    "statuses",
)
VALID_PERM_VALUES = frozenset({"read", "write", "none"})
UNTRUSTED_TRIGGERS = frozenset(
    {
        "check_suite",
        "discussion",
        "discussion_comment",
        "issue_comment",
        "issues",
        "pull_request",
        "pull_request_review",
        "pull_request_review_comment",
        "pull_request_target",
        "workflow_run",
    }
)
SENSITIVE_SECRET_NAME_RE = re.compile(r"^(?:GH_PAT[A-Z0-9_]*|APP_PRIVATE_KEY|[A-Z0-9_]*_APP_PRIVATE_KEY)$")
SENSITIVE_SECRET_REF_RE = re.compile(r"secrets\.(?:GH_PAT[A-Z0-9_]*|APP_PRIVATE_KEY|[A-Z0-9_]*_APP_PRIVATE_KEY)\b")
EVENT_CTX_RE = re.compile(r"\bgithub\.event\.[A-Za-z0-9_.]+")
ALLOWED_TOOLS_RE = re.compile(r"""--allowedTools(?:=|\s+)(?:"([^"]+)"|'([^']+)'|(\S+))""")
BASH_INTERP_RE = re.compile(r"^Bash\((?:python3?|bash|sh)(?:[:\s]+(.*))?\)$")
BASH_DIRECT_SCRIPT_RE = re.compile(r"^Bash\(([^)\s]+)(?:\s[^)]*)?\)$")
NETWORK_TOOL_RE = re.compile(r"^(?:WebFetch(?:\(.*\))?|Bash\((?:curl|wget|nc)(?:[:\s].*)?\))$")
WRITE_TOOL_RE = re.compile(r"^(?:Write|Edit|MultiEdit)(?:\(([^)]*)\))?$")
RELEASE_JOB_RE = re.compile(r"(?:release|publish|deploy)", re.IGNORECASE)
VALIDATOR_STEP_RE = re.compile(r"(?:_check\.py|\bcheck\b|validat|gate|verify)", re.IGNORECASE)
MUTATE_STEP_RE = re.compile(r"(?:post_signals|post(?:\s|_)|publish|deploy|\.post\()", re.IGNORECASE)
REQUIRED_TEXT_WAIVER_FIELDS = ("id", "workflow", "rule", "owner", "reason", "ref")


@dataclass(frozen=True)
class Waiver:
    id: str
    workflow: str
    job: str
    rule: str
    owner: str
    reason: str
    ref: str
    expires: date


@dataclass(frozen=True)
class Finding:
    workflow: str
    job: str
    rule: str
    severity: str
    message: str
    waived: bool = False
    waiver_id: str | None = None


@dataclass
class AuditResult:
    workflows_scanned: int
    findings: list[Finding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def waived_count(self) -> int:
        return sum(1 for item in self.findings if item.waived)

    @property
    def ok(self) -> bool:
        return not self.errors and not any(item.severity == "error" and not item.waived for item in self.findings)


def _as_dict(val: Any) -> dict[str, Any]:
    return val if isinstance(val, dict) else {}


def _get_triggers(doc: dict[Any, Any]) -> set[str]:
    raw = doc.get("on", doc.get(True))
    if isinstance(raw, str):
        return {raw}
    return {str(k) for k in raw} if isinstance(raw, (list, dict)) else set()


def _normalize_perms(raw: Any) -> dict[str, str]:
    if isinstance(raw, str):
        if raw in {"write-all", "read-all"}:
            return {scope: raw.split("-", 1)[0] for scope in WRITE_SCOPES}
        return {"__default__": "invalid"}
    if not isinstance(raw, dict):
        return {"__default__": "invalid"}
    out: dict[str, str] = {}
    for k, v in raw.items():
        if not isinstance(v, str) or v not in VALID_PERM_VALUES:
            return {"__default__": "invalid"}
        out[str(k)] = v
    return out


def compute_effective_permissions(workflow_doc: dict[str, Any], job_doc: dict[str, Any]) -> dict[str, str]:
    """Compute job effective permissions using GitHub replacement semantics (never union)."""
    if "permissions" in job_doc:
        return _normalize_perms(job_doc["permissions"])
    if "permissions" in workflow_doc:
        return _normalize_perms(workflow_doc["permissions"])
    return {"__default__": "default"}


def _is_read_only(perms: dict[str, str]) -> bool:
    return "__default__" not in perms and all(v in {"read", "none"} for v in perms.values())


def _parse_iso_date(raw: Any) -> date | None:
    if isinstance(raw, datetime):
        return None
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError:
            return None
    return None


def _validate_waiver_entry(idx: int, entry: Any, current_date: date) -> tuple[Waiver | None, str | None]:
    if not isinstance(entry, dict):
        return None, f"Malformed waiver at index {idx}: entry must be a mapping"
    for key in REQUIRED_TEXT_WAIVER_FIELDS:
        val = entry.get(key)
        if not isinstance(val, str) or not val.strip():
            return None, f"Malformed waiver at index {idx}: field '{key}' must be a non-empty string"
    job_raw = entry.get("job")
    if job_raw is not None and (not isinstance(job_raw, str) or not job_raw.strip()):
        return None, f"Malformed waiver at index {idx}: field 'job' must be a non-empty string"
    expires = _parse_iso_date(entry.get("expires"))
    if expires is None:
        return None, f"Malformed waiver {entry['id']}: invalid ISO date {entry.get('expires')!r}"
    if expires < current_date:
        return None, f"Expired waiver {entry['id']} for {entry['workflow']}/{job_raw or '*'} ({expires})"
    return (
        Waiver(
            entry["id"].strip(),
            entry["workflow"].strip(),
            (job_raw or "*").strip(),
            entry["rule"].strip(),
            entry["owner"].strip(),
            entry["reason"].strip(),
            entry["ref"].strip(),
            expires,
        ),
        None,
    )


def load_waivers(path: Path | None, today: date | None = None) -> tuple[list[Waiver], list[str]]:
    """Load and validate external expiring waivers; expired or malformed entries fail closed."""
    if path is None:
        return [], []
    if not path.is_file():
        return [], [f"Waiver file not found: {path}"]
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [], [f"Malformed waiver file {path}: {exc}"]
    if not isinstance(loaded, dict) or not isinstance(loaded.get("waivers"), list):
        return [], [f"Malformed waiver file {path}: top-level 'waivers' list required"]
    current_date = today or date.today()
    waivers: list[Waiver] = []
    errors: list[str] = []
    for idx, entry in enumerate(loaded["waivers"]):
        waiver, err = _validate_waiver_entry(idx, entry, current_date)
        if err:
            errors.append(err)
        elif waiver is not None:
            waivers.append(waiver)
    return waivers, errors


def _matches_agent(uses: str | None, patterns: tuple[str, ...]) -> bool:
    base = (uses or "").split("@", 1)[0]
    return bool(base) and any(p in base for p in patterns)


def _scan_mapping_secrets(mapping: dict[str, Any], label: str, hits: set[str]) -> None:
    for v in mapping.values():
        if isinstance(v, str) and SENSITIVE_SECRET_REF_RE.search(v):
            hits.add(f"{label} sensitive secret ref")


def _has_sensitive_secret(workflow_doc: dict[str, Any], job_doc: dict[str, Any]) -> list[str]:
    hits: set[str] = set()
    _scan_mapping_secrets(_as_dict(workflow_doc.get("env")), "workflow.env", hits)
    _scan_mapping_secrets(_as_dict(job_doc.get("env")), "job.env", hits)
    _scan_mapping_secrets(_as_dict(job_doc.get("with")), "job.with", hits)
    sec = job_doc.get("secrets")
    if sec == "inherit":
        hits.add("secrets: inherit")
    elif isinstance(sec, dict):
        for k, v in sec.items():
            if SENSITIVE_SECRET_NAME_RE.match(str(k)) or SENSITIVE_SECRET_REF_RE.search(str(v)):
                hits.add(str(k))
    container = _as_dict(job_doc.get("container"))
    _scan_mapping_secrets(_as_dict(container.get("env")), "job.container.env", hits)
    for service in (job_doc.get("services") or {}).values() if isinstance(job_doc.get("services"), dict) else []:
        if isinstance(service, dict):
            svc_container = _as_dict(service.get("container"))
            _scan_mapping_secrets(_as_dict(svc_container.get("env")), "job.services.container.env", hits)
    for step in job_doc.get("steps") or []:
        if isinstance(step, dict):
            _scan_mapping_secrets(_as_dict(step.get("env")), "step.env", hits)
            _scan_mapping_secrets(_as_dict(step.get("with")), "step.with", hits)
    return sorted(hits)


def _split_csv_tools(raw_tools: str) -> list[str]:
    tools: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in raw_tools:
        depth += (ch == "(") - (ch == ")" and depth > 0)
        if ch == "," and depth == 0:
            if tok := "".join(buf).strip():
                tools.append(tok)
            buf = []
        else:
            buf.append(ch)
    if tok := "".join(buf).strip():
        tools.append(tok)
    return tools


def _norm_posix(path_str: str) -> str:
    return posixpath.normpath(path_str.strip())


def _iter_expressions(text: str) -> list[str]:
    exprs: list[str] = []
    pos = 0
    while (start := text.find("${{", pos)) != -1:
        end = text.find("}}", start + 3)
        if end == -1:
            break
        exprs.append(text[start + 3 : end])
        pos = end + 2
    return exprs


def _replace_expressions(text: str, replacement: str = "*") -> str:
    out: list[str] = []
    pos = 0
    while (start := text.find("${{", pos)) != -1:
        end = text.find("}}", start + 3)
        if end == -1:
            break
        out.append(text[pos:start])
        out.append(replacement)
        pos = end + 2
    out.append(text[pos:])
    return "".join(out)


def _glob_prefix(pattern: str) -> str:
    return re.split(r"[*?[]", pattern, maxsplit=1)[0].rstrip("/")


def _path_is_writable(script_path: str, write_scopes: list[str]) -> bool:
    if script_path == "*":
        return True
    norm = _norm_posix(script_path)
    if norm == ".." or norm.startswith("../") or "/../" in norm:
        return True
    script_is_glob = any(ch in norm for ch in "*?[")
    script_prefix = _glob_prefix(norm)
    for scope in write_scopes:
        if scope == "*":
            return True
        norm_scope = _norm_posix(scope)
        scope_prefix = _glob_prefix(norm_scope)
        if fnmatch.fnmatch(norm, norm_scope):
            return True
        if not scope_prefix or norm == scope_prefix or norm.startswith(f"{scope_prefix}/"):
            return True
        if script_is_glob and (
            fnmatch.fnmatch(norm_scope, norm)
            or not script_prefix
            or scope_prefix.startswith(script_prefix)
            or script_prefix.startswith(scope_prefix)
        ):
            return True
    return False


def _extract_tool_list(model_with: dict[str, Any]) -> list[str]:
    claude_args = str(model_with.get("claude_args") or "")
    collected: list[str] = []
    for match in ALLOWED_TOOLS_RE.finditer(claude_args):
        raw = next((g for g in match.groups() if g), "")
        collected.extend(_split_csv_tools(raw))
    if not collected and (fallback := str(model_with.get("allowed_tools") or "").strip()):
        collected.extend(_split_csv_tools(fallback))
    return collected


def _extract_bash_script(tool: str) -> str | None:
    if im := BASH_INTERP_RE.match(tool):
        rest = (im.group(1) or "").strip()
        if not rest or rest == "*":
            return "*"
        tokens = rest.split()
        idx = 0
        while idx < len(tokens) and tokens[idx].startswith("-"):
            idx += 1
        if any(tok in {"-c", "-m"} for tok in tokens[:idx]):
            return "*"
        return tokens[idx].removesuffix(":*") if idx < len(tokens) else "*"
    if dm := BASH_DIRECT_SCRIPT_RE.match(tool):
        tok = dm.group(1).removesuffix(":*")
        if tok.startswith("./") or ("/" in tok and tok.endswith((".py", ".sh"))):
            return tok
    return None


def _audit_model_tools(wf_name: str, job_name: str, model_with: dict[str, Any]) -> list[Finding]:
    tools = _extract_tool_list(model_with)
    if not tools:
        return [
            Finding(
                wf_name, job_name, "split-trust-tool-allowlist", "error", "Model job lacks --allowedTools allowlist"
            )
        ]
    findings: list[Finding] = []
    if any(t in {"Bash", "Bash(*)", "Bash(:*)"} for t in tools):
        findings.append(
            Finding(wf_name, job_name, "split-trust-tool-allowlist", "error", "Model job allows unrestricted Bash")
        )
    for net in (t for t in tools if NETWORK_TOOL_RE.match(t)):
        findings.append(
            Finding(
                wf_name,
                job_name,
                "split-trust-tool-allowlist",
                "error",
                f"Model job allows network egress tool '{net}'",
            )
        )
    write_scopes = [(wm.group(1) or "*").strip() for t in tools if (wm := WRITE_TOOL_RE.match(t))]
    if "*" in write_scopes:
        findings.append(
            Finding(wf_name, job_name, "split-trust-tool-allowlist", "error", "Model job allows unscoped Write/Edit")
        )
    scripts = [s for t in tools if (s := _extract_bash_script(t)) is not None]
    for script in scripts if write_scopes else ():
        if _path_is_writable(script, write_scopes):
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "split-trust-writable-script",
                    "error",
                    f"Model job pairs Write/Edit with writable script '{script}'",
                )
            )
    return findings


def _downstream_jobs(start_job: str, all_jobs: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    dependents: dict[str, list[str]] = {}
    for name, doc in all_jobs.items():
        if not isinstance(doc, dict):
            continue
        needs = doc.get("needs")
        for parent in [needs] if isinstance(needs, str) else list(needs or []):
            dependents.setdefault(str(parent), []).append(name)
    visited: set[str] = {start_job}
    queue: deque[str] = deque(dependents.get(start_job, ()))
    out: list[tuple[str, dict[str, Any]]] = []
    while queue:
        cur = queue.popleft()
        if cur in visited:
            continue
        visited.add(cur)
        job_doc = all_jobs.get(cur)
        if isinstance(job_doc, dict):
            out.append((cur, job_doc))
        queue.extend(dependents.get(cur, ()))
    return out


def _audit_write_job(wf_name: str, d_name: str, d_job: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    d_steps = [s for s in (d_job.get("steps") or []) if isinstance(s, dict)]
    if not any(
        str(s.get("uses") or "").startswith("actions/checkout")
        and _as_dict(s.get("with")).get("persist-credentials") is False
        for s in d_steps
    ):
        findings.append(
            Finding(
                wf_name,
                d_name,
                "split-trust-write-job",
                "error",
                f"Write job '{d_name}' must use clean checkout (persist-credentials: false)",
            )
        )
    val_idx: int | None = None
    mut_idx: int | None = None
    for idx, s in enumerate(d_steps):
        uses = str(s.get("uses") or "")
        name = s.get("name", "")
        run = s.get("run", "")
        parts = []
        if name:
            parts.append(name)
        if run:
            parts.append(run)
        if uses:
            parts.append(uses)
        label = " ".join(parts)
        is_checkout = uses.startswith("actions/checkout")
        if val_idx is None and not is_checkout and VALIDATOR_STEP_RE.search(label):
            val_idx = idx
        if mut_idx is None and MUTATE_STEP_RE.search(label):
            mut_idx = idx
    if mut_idx is not None and (val_idx is None or val_idx >= mut_idx):
        findings.append(
            Finding(
                wf_name,
                d_name,
                "split-trust-write-job",
                "error",
                f"Write job '{d_name}' must run deterministic validator before write step",
            )
        )
    return findings


def _audit_inline_model(
    wf_name: str,
    workflow_doc: dict[str, Any],
    job_name: str,
    job_doc: dict[str, Any],
    step: dict[str, Any],
    perms: dict[str, str],
    secret_hits: list[str],
    all_jobs: dict[str, Any],
) -> list[Finding]:
    findings: list[Finding] = []
    for cs in (s for s in (job_doc.get("steps") or []) if isinstance(s, dict)):
        if (
            str(cs.get("uses") or "").startswith("actions/checkout")
            and _as_dict(cs.get("with")).get("persist-credentials") is not False
        ):
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "split-trust-persist-credentials",
                    "error",
                    "Checkout in model job must set persist-credentials: false",
                )
            )
    model_with = _as_dict(step.get("with"))
    if model_with.get("allowed_non_write_users") == "*":
        sev = "warning" if (_is_read_only(perms) and not secret_hits) else "error"
        findings.append(
            Finding(
                wf_name,
                job_name,
                "allowed-non-write-users-wildcard",
                sev,
                "allowed_non_write_users: '*' permits non-write actors",
            )
        )
    findings.extend(_audit_model_tools(wf_name, job_name, model_with))
    for d_name, d_job in _downstream_jobs(job_name, all_jobs):
        if not _is_read_only(compute_effective_permissions(workflow_doc, d_job)):
            findings.extend(_audit_write_job(wf_name, d_name, d_job))
    return findings


def _normalize_cache_key(key: str) -> str:
    norm = _replace_expressions(key.strip(), "*")
    return norm.rsplit("*", 1)[0].rstrip("-_") if "*" in norm else norm


def _audit_step_fr3(
    wf_name: str,
    job_name: str,
    step: dict[str, Any],
    triggers: set[str],
    perms: dict[str, str],
    has_untrusted: bool,
    u_caches: list[tuple[str, str]],
    r_caches: list[tuple[str, str]],
) -> list[Finding]:
    findings: list[Finding] = []
    run_cmd = step.get("run")
    if isinstance(run_cmd, str) and any(EVENT_CTX_RE.search(expr) for expr in _iter_expressions(run_cmd)):
        findings.append(
            Finding(
                wf_name, job_name, "unsafe-run-interpolation", "error", "Direct github.event.* interpolation in run:"
            )
        )
    uses = str(step.get("uses") or "")
    step_with = _as_dict(step.get("with"))
    ref_str = str(step_with.get("ref") or "")
    if (
        "pull_request_target" in triggers
        and uses.startswith("actions/checkout")
        and any(tok in ref_str for tok in ("github.event.pull_request.head", "refs/pull/", "github.head_ref"))
    ):
        findings.append(
            Finding(wf_name, job_name, "prt-head-checkout", "error", "pull_request_target checks out PR head ref")
        )
    if uses.startswith("actions/cache") and isinstance(step_with.get("key"), str):
        prefix = _normalize_cache_key(step_with["key"])
        is_rel = bool(RELEASE_JOB_RE.search(job_name)) or any(
            perms.get(sc) == "write" for sc in ("packages", "contents", "id-token", "pages")
        )
        (r_caches if is_rel else (u_caches if has_untrusted else [])).append((job_name, prefix))
    return findings


def _audit_job_agent(
    wf_name: str,
    doc: dict[str, Any],
    job_name: str,
    job_doc: dict[str, Any],
    perms: dict[str, str],
    secret_hits: list[str],
    agent_steps: list[dict[str, Any]],
    jobs: dict[str, Any],
) -> list[Finding]:
    findings: list[Finding] = []
    writes = sorted(k for k, v in perms.items() if v == "write")
    if writes:
        findings.append(
            Finding(wf_name, job_name, "agent-write-permission", "error", f"Write scope(s): {', '.join(writes)}")
        )
    elif "__default__" in perms:
        findings.append(
            Finding(wf_name, job_name, "agent-write-permission", "error", "Invalid or omitted permissions block")
        )
    if secret_hits:
        findings.append(
            Finding(wf_name, job_name, "agent-write-secret", "error", f"Privileged secret(s): {', '.join(secret_hits)}")
        )
    for ms in agent_steps:
        findings.extend(_audit_inline_model(wf_name, doc, job_name, job_doc, ms, perms, secret_hits, jobs))
    return findings


def _audit_single(wf_path: Path, patterns: tuple[str, ...]) -> tuple[list[Finding], list[str]]:
    wf_name = wf_path.name
    try:
        doc = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [], [f"Failed to parse workflow {wf_name}: {exc}"]
    if not isinstance(doc, dict):
        return [], [f"Workflow {wf_name} root must be a YAML mapping"]
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict):
        return [], []
    triggers = _get_triggers(doc)
    has_untrusted = bool(triggers & UNTRUSTED_TRIGGERS)
    findings: list[Finding] = []
    u_caches: list[tuple[str, str]] = []
    r_caches: list[tuple[str, str]] = []
    for job_name, job_doc in jobs.items():
        if not isinstance(job_doc, dict):
            continue
        perms = compute_effective_permissions(doc, job_doc)
        secret_hits = _has_sensitive_secret(doc, job_doc)
        steps = [s for s in (job_doc.get("steps") or []) if isinstance(s, dict)]
        agent_steps = [s for s in steps if _matches_agent(str(s.get("uses") or ""), patterns)]
        if _matches_agent(str(job_doc.get("uses") or ""), patterns) or agent_steps:
            findings.extend(_audit_job_agent(wf_name, doc, job_name, job_doc, perms, secret_hits, agent_steps, jobs))
        for step in steps:
            findings.extend(
                _audit_step_fr3(wf_name, job_name, step, triggers, perms, has_untrusted, u_caches, r_caches)
            )
    for u_job, u_pre in u_caches:
        for r_job, r_pre in r_caches:
            if u_pre and r_pre and (u_pre.startswith(r_pre) or r_pre.startswith(u_pre)):
                findings.append(
                    Finding(
                        wf_name,
                        r_job,
                        "shared-untrusted-cache",
                        "error",
                        f"Shared cache prefix '{r_pre}' ({u_job} -> {r_job})",
                    )
                )
    return findings, []


def _apply_waivers(findings: list[Finding], waivers: list[Waiver]) -> list[Finding]:
    out: list[Finding] = []
    for f in findings:
        w = next(
            (
                x
                for x in waivers
                if (x.workflow == f.workflow or x.workflow.endswith(f"/{f.workflow}"))
                and x.job in ("*", f.job)
                and x.rule == f.rule
            ),
            None,
        )
        out.append(Finding(f.workflow, f.job, f.rule, f.severity, f.message, True, w.id) if w else f)
    return out


def audit_workflows(
    workflows_dir: Path,
    waivers_path: Path | None = None,
    agent_patterns: tuple[str, ...] = DEFAULT_AGENT_PATTERNS,
    today: date | None = None,
) -> AuditResult:
    """Audit all `.yml` and `.yaml` files in `workflows_dir` against Layer 1 rules."""
    waivers, errors = load_waivers(waivers_path, today=today)
    if not workflows_dir.is_dir():
        return AuditResult(0, [], [*errors, f"Directory not found: {workflows_dir}"])
    files = sorted(p for p in workflows_dir.iterdir() if p.is_file() and p.suffix in {".yml", ".yaml"})
    findings: list[Finding] = []
    for wf in files:
        f_list, f_errs = _audit_single(wf, agent_patterns)
        findings.extend(f_list)
        errors.extend(f_errs)
    return AuditResult(len(files), _apply_waivers(findings, waivers), errors)
