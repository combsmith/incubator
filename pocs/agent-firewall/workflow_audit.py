"""Layer 1 — Static workflow privilege-separation & waiver auditor (FR-1..FR-3)."""

from __future__ import annotations

import fnmatch
import posixpath
import re
import shlex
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
    "combsmith/.github-private/.github/workflows/initiative-planner-reusable.yml",
)
VETTED_VALIDATOR_ACTIONS: tuple[str, ...] = (
    "./pocs/agent-firewall",
    "combsmith/incubator/pocs/agent-firewall",
    "combsmith/.github/pocs/agent-firewall",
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
HEAD_CHECKOUT_TRIGGERS = frozenset({"pull_request_target", "workflow_run", "issue_comment"})
KNOWN_TOOLS = frozenset(
    {
        "Bash",
        "Edit",
        "Glob",
        "Grep",
        "LS",
        "MultiEdit",
        "NotebookEdit",
        "NotebookRead",
        "Read",
        "Task",
        "TodoRead",
        "TodoWrite",
        "WebFetch",
        "WebSearch",
        "Write",
    }
)
INTERP_WILDCARD_NAMES = frozenset({"bash", "sh", "zsh", "dash", "python", "python3", "node", "perl", "ruby"})
SCOPE_PINNED_RULES = frozenset(
    {"agent-write-permission", "agent-write-secret", "split-trust-tool-allowlist", "split-trust-writable-script"}
)

SENSITIVE_SECRET_NAME_RE = re.compile(
    r"^(?:GH_PAT[A-Z0-9_]*|APP_PRIVATE_KEY|[A-Z0-9_]*_APP_PRIVATE_KEY)$", re.IGNORECASE
)
SECRET_REF_EXTRACT_RE = re.compile(
    r"\bsecrets\s*(?:\.\s*([A-Za-z0-9_]+)|\[\s*['\"]([A-Za-z0-9_]+)['\"]\s*\])", re.IGNORECASE
)
TOJSON_SECRETS_RE = re.compile(r"\btoJSON\s*\(\s*secrets\s*\)", re.IGNORECASE)
EVENT_CTX_RE = re.compile(
    r"\bgithub(?:\.\s*(?:event|head_ref)\b|\[\s*['\"](?:event|head_ref)['\"]\s*\])", re.IGNORECASE
)
BASH_DIRECT_SCRIPT_RE = re.compile(r"^Bash\(([^)\s]+)(?:\s[^)]*)?\)$")
NETWORK_TOOL_RE = re.compile(r"^(?:WebFetch(?:\(.*\))?|Bash\((?:curl|wget|nc)(?:[:\s].*)?\))$", re.IGNORECASE)
WRITE_TOOL_RE = re.compile(r"^(?:Write|Edit|MultiEdit)(?:\(([^)]*)\))?$")
_CLI_AGENT_NAMES = frozenset({"claude", "codex", "aider"})
_NOOP_CMD_NAMES = frozenset({"echo", "printf", "true", "false", "set", "cd", "export", "cat"})
_VALIDATOR_WORDS = frozenset({"check", "validate", "validator", "validation", "verify", "schema", "gate"})
_SCRIPT_EXTS = (".py", ".sh", ".js", ".mjs", ".ts", ".rb", ".pl")
_VALIDATOR_MODULES = frozenset({"agent_firewall"})
_HTTP_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_CURL_WRITE_LONG = ("--data", "--form", "--json", "--upload-file")
_WGET_WRITE_LONG = ("--post-data", "--post-file", "--body-data", "--body-file")
_BRACKET_KEY_RE = re.compile(r"\[\s*(?:'([A-Za-z0-9_-]+)'|\"([A-Za-z0-9_-]+)\")\s*\]")
_DOT_SPACE_RE = re.compile(r"\s*\.\s*")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
RELEASE_JOB_RE = re.compile(r"(?:release|publish|deploy)", re.IGNORECASE)
MUTATE_STEP_RE = re.compile(
    r"(?:post_signals|post[-_]comment|\bpost\.py\b|\bpost\s|\bgit\s+push\b|"
    r"\bgh\s+(?:pr|issue)\s+(?:merge|comment|create|edit|close)\b|\b(?:publish|deploy)\b|\.post\()",
    re.IGNORECASE,
)
GH_API_MUTATE_RE = re.compile(r"(?:(?:-X|--method)\s*(?i:POST|PUT|PATCH|DELETE)\b|-[fF]\b|--(?:raw-)?field\b)")
MUTATING_ACTION_RE = re.compile(r"(?:publish|deploy|create-pull-request|comment|release|gh-pages)", re.IGNORECASE)
RUN_PR_CHECKOUT_RE = re.compile(r"(?:\bgh\s+pr\s+checkout\b|\bgit\s+fetch\b[^\n]*\bpull/)", re.IGNORECASE)
WORKSPACE_PREFIX_RE = re.compile(
    r"^(?:/home/runner/work/[^/]+/[^/]+/|\$GITHUB_WORKSPACE/|\$\{GITHUB_WORKSPACE\}/|\$\{\{\s*github\.workspace\s*\}\}/)"
)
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
    accepted: tuple[str, ...] = ()


@dataclass(frozen=True)
class Finding:
    workflow: str
    job: str
    rule: str
    severity: str
    message: str
    waived: bool = False
    waiver_id: str | None = None
    details: tuple[str, ...] = ()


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


def _safe_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        return " ".join(_safe_text(item) for item in val)
    return str(val)


def _strip_inline_comment(line: str) -> str:
    in_quote: str | None = None
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote != "'":
            escaped = True
            continue
        if in_quote:
            if ch == in_quote:
                in_quote = None
            continue
        if ch in {"'", '"'}:
            in_quote = ch
            continue
        if ch == "#" and (idx == 0 or line[idx - 1].isspace()):
            return line[:idx].rstrip()
    return line


def _strip_shell_comments(script: str) -> str:
    lines: list[str] = []
    for raw_line in script.splitlines():
        cleaned = _strip_inline_comment(raw_line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _normalize_context_access(text: str) -> str:
    dotted = _BRACKET_KEY_RE.sub(lambda m: f".{m.group(1) or m.group(2)}", text.lower())
    return _DOT_SPACE_RE.sub(".", dotted)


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


def _parse_accepted_field(idx: int, entry: dict[str, Any], rule: str) -> tuple[tuple[str, ...], str | None]:
    raw = entry.get("accepted")
    if raw is None:
        if rule in SCOPE_PINNED_RULES:
            return (), f"Malformed waiver at index {idx}: rule '{rule}' requires non-empty 'accepted' list"
        return (), None
    if not isinstance(raw, list) or not all(isinstance(x, str) and x.strip() for x in raw):
        return (), f"Malformed waiver at index {idx}: field 'accepted' must be a list of non-empty strings"
    if rule in SCOPE_PINNED_RULES and not raw:
        return (), f"Malformed waiver at index {idx}: rule '{rule}' requires non-empty 'accepted' list"
    return tuple(x.strip() for x in raw), None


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
    rule = entry["rule"].strip()
    accepted, acc_err = _parse_accepted_field(idx, entry, rule)
    if acc_err:
        return None, acc_err
    return (
        Waiver(
            entry["id"].strip(),
            posixpath.normpath(entry["workflow"].strip()),
            (job_raw or "*").strip(),
            rule,
            entry["owner"].strip(),
            entry["reason"].strip(),
            entry["ref"].strip(),
            expires,
            accepted,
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
    base = (uses or "").split("@", 1)[0].lower()
    return bool(base) and any(p.lower() in base for p in patterns)


def _iter_shell_segments(script: str) -> list[str]:
    cleaned = _strip_shell_comments(script)
    segments: list[str] = []
    for line in cleaned.splitlines():
        for part in re.split(r"[;&|]+", line):
            seg = part.strip().lstrip("(").strip()
            if seg:
                segments.append(seg)
    return segments


def _strip_cmd_prefixes(tokens: list[str], *, strip_python_m: bool = True) -> list[str]:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        base = tok.rsplit("/", 1)[-1]
        if base == "env" or _ENV_ASSIGN_RE.match(tok):
            idx += 1
        elif base in {"npx", "uvx"}:
            idx += 1
        elif strip_python_m and base in {"python", "python3"} and idx + 1 < len(tokens) and tokens[idx + 1] == "-m":
            idx += 2
        else:
            break
    return tokens[idx:]


def _is_cli_agent_run(step: dict[str, Any]) -> bool:
    for seg in _iter_shell_segments(_safe_text(step.get("run"))):
        rest = _strip_cmd_prefixes(seg.split())
        if rest and rest[0].rsplit("/", 1)[-1].lower() in _CLI_AGENT_NAMES:
            return True
    return False


def _scan_text_secrets(text: str, hits: set[str]) -> None:
    if TOJSON_SECRETS_RE.search(text):
        hits.add("toJSON(secrets)")
    for match in SECRET_REF_EXTRACT_RE.finditer(text):
        name = match.group(1) or match.group(2)
        if name and SENSITIVE_SECRET_NAME_RE.match(name):
            hits.add(name)


def _scan_value_secrets(val: Any, hits: set[str]) -> None:
    if isinstance(val, str):
        _scan_text_secrets(val, hits)
    elif isinstance(val, dict):
        for k, v in val.items():
            if isinstance(k, str) and SENSITIVE_SECRET_NAME_RE.match(k):
                hits.add(k)
            _scan_value_secrets(v, hits)
    elif isinstance(val, (list, tuple)):
        for item in val:
            _scan_value_secrets(item, hits)


def _has_sensitive_secret(workflow_doc: dict[str, Any], job_doc: dict[str, Any]) -> list[str]:
    hits: set[str] = set()
    _scan_value_secrets(workflow_doc.get("env"), hits)
    _scan_value_secrets(job_doc.get("env"), hits)
    _scan_value_secrets(job_doc.get("with"), hits)
    sec = job_doc.get("secrets")
    if sec == "inherit":
        hits.add("secrets: inherit")
    elif isinstance(sec, dict):
        for k, v in sec.items():
            k_str = _safe_text(k)
            if SENSITIVE_SECRET_NAME_RE.match(k_str):
                hits.add(k_str)
            _scan_value_secrets(v, hits)
    container = _as_dict(job_doc.get("container"))
    _scan_value_secrets(container.get("env"), hits)
    _scan_value_secrets(container.get("credentials"), hits)
    services = job_doc.get("services")
    if isinstance(services, dict):
        for service in services.values():
            if isinstance(service, dict):
                _scan_value_secrets(service.get("env"), hits)
                _scan_value_secrets(service.get("credentials"), hits)
    raw_steps = job_doc.get("steps")
    if isinstance(raw_steps, list):
        for step in raw_steps:
            if isinstance(step, dict):
                _scan_value_secrets(step.get("env"), hits)
                _scan_value_secrets(step.get("with"), hits)
                _scan_text_secrets(_safe_text(step.get("run")), hits)
    return sorted(hits)


def _split_tools(raw_tools: str) -> list[str]:
    tools: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in raw_tools:
        depth += (ch == "(") - (ch == ")" and depth > 0)
        if ch in {",", " ", "\t", "\n"} and depth == 0:
            if tok := "".join(buf).strip():
                tools.append(tok)
            buf = []
        else:
            buf.append(ch)
    if tok := "".join(buf).strip():
        tools.append(tok)
    return tools


def _norm_posix(path_str: str) -> str:
    stripped = WORKSPACE_PREFIX_RE.sub("", path_str.strip())
    return posixpath.normpath(stripped)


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
    if script_path == "*" or "$" in script_path or "${{" in script_path:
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


def _parse_claude_args(model_with: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Linearly parse claude_args and YAML tool inputs without backtracking regexes."""
    tools: list[str] = []
    flags: list[str] = []
    claude_args = _safe_text(model_with.get("claude_args"))
    if claude_args.strip():
        try:
            tokens = shlex.split(claude_args)
        except ValueError:
            flags.append("malformed:claude_args")
            tokens = claude_args.split()
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            low = tok.lower()
            if tok == "--dangerously-skip-permissions":
                flags.append("flag:--dangerously-skip-permissions")
            elif low == "--permission-mode=bypasspermissions":
                flags.append("flag:bypassPermissions")
            elif (
                low == "--permission-mode" and idx + 1 < len(tokens) and tokens[idx + 1].lower() == "bypasspermissions"
            ):
                flags.append("flag:bypassPermissions")
                idx += 1
            elif low.startswith(("--allowedtools=", "--allowed-tools=")):
                tools.extend(_split_tools(tok.split("=", 1)[1]))
            elif low in {"--allowedtools", "--allowed-tools"}:
                idx += 1
                while idx < len(tokens) and not tokens[idx].startswith("--"):
                    tools.extend(_split_tools(tokens[idx]))
                    idx += 1
                continue
            idx += 1

    if _safe_text(model_with.get("permission_mode")).lower() == "bypasspermissions":
        flags.append("flag:bypassPermissions")
    for key in ("allowed_tools", "allowedTools"):
        raw = model_with.get(key)
        if isinstance(raw, list):
            for item in raw:
                tools.extend(_split_tools(_safe_text(item)))
        elif isinstance(raw, str) and raw.strip():
            tools.extend(_split_tools(raw))
    return tools, flags


def _extract_bash_script(tool: str) -> str | None:
    if tool.startswith("Bash(") and tool.endswith(")"):
        inner = tool[5:-1].strip()
        end = 0
        while end < len(inner) and inner[end] not in {" ", "\t", "\n", ":"}:
            end += 1
        cmd = inner[:end].rsplit("/", 1)[-1].lower()
        if cmd in INTERP_WILDCARD_NAMES:
            rest = inner[end:].lstrip(" \t\n:")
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
        if tok.rsplit("/", 1)[-1].lower() in INTERP_WILDCARD_NAMES:
            return "*"
        if tok.startswith("./") or ("/" in tok and tok.endswith((".py", ".sh"))):
            return tok
    return None


def _is_unrestricted_bash(tool: str) -> bool:
    if tool in {"Bash", "Bash(*)", "Bash(:*)"}:
        return True
    if not tool.startswith("Bash(") or not tool.endswith(")"):
        return False
    inner = tool[5:-1].strip().lower()
    if inner.removesuffix(":*").rsplit("/", 1)[-1] in INTERP_WILDCARD_NAMES:
        return True
    return _extract_bash_script(tool) == "*"


def _audit_model_tools(wf_name: str, job_name: str, model_with: dict[str, Any]) -> list[Finding]:
    tools, flags = _parse_claude_args(model_with)
    findings: list[Finding] = []
    for flag in sorted(set(flags)):
        findings.append(
            Finding(
                wf_name,
                job_name,
                "split-trust-tool-allowlist",
                "error",
                f"Model job uses forbidden permission flag '{flag}'",
                details=(flag,),
            )
        )
    if not tools:
        findings.append(
            Finding(
                wf_name,
                job_name,
                "split-trust-tool-allowlist",
                "error",
                "Model job lacks --allowedTools allowlist",
                details=("missing-allowlist",),
            )
        )
        return findings

    for tool in tools:
        base_name = tool.split("(", 1)[0].strip()
        if base_name not in KNOWN_TOOLS:
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "split-trust-tool-allowlist",
                    "error",
                    f"Model job specifies unknown tool '{tool}'",
                    details=(f"unknown:{tool}",),
                )
            )
        elif _is_unrestricted_bash(tool):
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "split-trust-tool-allowlist",
                    "error",
                    f"Model job allows unrestricted Bash via '{tool}'",
                    details=(f"unrestricted-bash:{tool}",),
                )
            )
        elif NETWORK_TOOL_RE.match(tool):
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "split-trust-tool-allowlist",
                    "error",
                    f"Model job allows network egress tool '{tool}'",
                    details=(f"network:{tool}",),
                )
            )

    write_pairs = [(t, (wm.group(1) or "*").strip()) for t in tools if (wm := WRITE_TOOL_RE.match(t))]
    for raw_write, scope in write_pairs:
        if scope == "*":
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "split-trust-tool-allowlist",
                    "error",
                    f"Model job allows unscoped write tool '{raw_write}'",
                    details=(f"unscoped-write:{raw_write}",),
                )
            )
    write_scopes = [scope for _, scope in write_pairs]
    scripts = [s for t in tools if (s := _extract_bash_script(t)) is not None and s != "*"]
    for script in scripts if write_scopes else ():
        if _path_is_writable(script, write_scopes):
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "split-trust-writable-script",
                    "error",
                    f"Model job pairs Write/Edit with writable script '{script}'",
                    details=(script,),
                )
            )
    return findings


def _downstream_jobs(start_job: str, all_jobs: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    dependents: dict[str, list[str]] = {}
    for name, doc in all_jobs.items():
        if not isinstance(doc, dict):
            continue
        needs = doc.get("needs")
        parents = [needs] if isinstance(needs, str) else (needs if isinstance(needs, list) else [])
        for parent in parents:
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


def _tokens_for_segment(seg: str) -> list[str]:
    try:
        return shlex.split(seg)
    except ValueError:
        return seg.split()


def _method_flag_writes(args: list[str], idx: int, short_flag: bool) -> bool:
    tok = args[idx]
    low = tok.lower()
    if (short_flag and tok == "-X") or low in {"--request", "--method"}:
        return idx + 1 < len(args) and args[idx + 1].upper() in _HTTP_WRITE_METHODS
    if short_flag and tok.startswith("-X") and tok[2:].upper() in _HTTP_WRITE_METHODS:
        return True
    for prefix in ("--request=", "--method="):
        if low.startswith(prefix):
            return low.split("=", 1)[1].upper() in _HTTP_WRITE_METHODS
    return False


def _segment_is_mutating_http(seg: str) -> bool:
    rest = _strip_cmd_prefixes(_tokens_for_segment(seg), strip_python_m=False)
    if not rest:
        return False
    cmd = rest[0].rsplit("/", 1)[-1].lower()
    args = rest[1:]
    if cmd == "curl":
        for idx, tok in enumerate(args):
            if tok.startswith(("-d", "-F", "-T")) and not tok.startswith("--"):
                return True
            if tok.lower().startswith(_CURL_WRITE_LONG) or _method_flag_writes(args, idx, short_flag=True):
                return True
    elif cmd == "wget":
        for idx, tok in enumerate(args):
            if tok.lower().startswith(_WGET_WRITE_LONG) or _method_flag_writes(args, idx, short_flag=False):
                return True
    return False


def _is_mutating_run(cleaned_run: str) -> bool:
    if MUTATE_STEP_RE.search(cleaned_run):
        return True
    if "gh api" in cleaned_run.lower() and GH_API_MUTATE_RE.search(cleaned_run):
        return True
    return any(_segment_is_mutating_http(seg) for seg in _iter_shell_segments(cleaned_run))


def _is_validator_name(raw_name: str, *, require_script: bool) -> bool:
    base = raw_name.rsplit("/", 1)[-1].lower()
    has_ext = base.endswith(_SCRIPT_EXTS)
    if require_script and not has_ext and "/" not in raw_name:
        return False
    stem = base.rsplit(".", 1)[0] if has_ext else base
    return any(part in _VALIDATOR_WORDS for part in re.split(r"[_.-]", stem) if part)


def _segment_runs_validator(seg: str) -> bool:
    rest = _strip_cmd_prefixes(_tokens_for_segment(seg), strip_python_m=False)
    if not rest:
        return False
    cmd_base = rest[0].rsplit("/", 1)[-1].lower()
    if cmd_base in _NOOP_CMD_NAMES:
        return False
    if cmd_base not in INTERP_WILDCARD_NAMES:
        return _is_validator_name(rest[0], require_script=True)
    idx = 1
    while idx < len(rest) and rest[idx].startswith("-"):
        opt = rest[idx]
        if opt == "-c":
            return False
        if opt == "-m" and idx + 1 < len(rest):
            return rest[idx + 1].split(".", 1)[0].lower() in _VALIDATOR_MODULES
        idx += 1
    return idx < len(rest) and _is_validator_name(rest[idx], require_script=True)


def _is_validator_step(step: dict[str, Any], vetted_validators: tuple[str, ...]) -> bool:
    uses = _safe_text(step.get("uses")).strip()
    if uses:
        base = uses.split("@", 1)[0].rstrip("/").lower()
        return any(base == v.rstrip("/").lower() for v in vetted_validators)
    cleaned_run = _strip_shell_comments(_safe_text(step.get("run")))
    if not cleaned_run or _is_mutating_run(cleaned_run):
        return False
    return any(_segment_runs_validator(seg) for seg in _iter_shell_segments(cleaned_run))


def _is_unconditional_fail_fast(step: dict[str, Any]) -> bool:
    coe = step.get("continue-on-error")
    if coe is not None and coe is not False:
        return False
    cond = step.get("if")
    if cond is None:
        return True
    if isinstance(cond, bool):
        return cond
    if not isinstance(cond, str):
        return False
    stripped = cond.strip()
    if stripped.startswith("${{") and stripped.endswith("}}"):
        stripped = stripped[3:-2].strip()
    return stripped.lower() in {"true", "success()"}


def _is_mutating_step(step: dict[str, Any]) -> bool:
    uses = _safe_text(step.get("uses")).strip()
    if uses:
        base = uses.split("@", 1)[0]
        return bool(MUTATING_ACTION_RE.search(base))
    return _is_mutating_run(_strip_shell_comments(_safe_text(step.get("run"))))


def _audit_write_job(
    wf_name: str,
    d_name: str,
    d_job: dict[str, Any],
    vetted_validators: tuple[str, ...] = VETTED_VALIDATOR_ACTIONS,
) -> list[Finding]:
    findings: list[Finding] = []
    raw_steps = d_job.get("steps")
    d_steps = [s for s in raw_steps if isinstance(s, dict)] if isinstance(raw_steps, list) else []
    if not any(
        _safe_text(s.get("uses")).startswith("actions/checkout")
        and _as_dict(s.get("with")).get("persist-credentials") is False
        and _is_unconditional_fail_fast(s)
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
        if val_idx is None and _is_unconditional_fail_fast(s) and _is_validator_step(s, vetted_validators):
            val_idx = idx
        if mut_idx is None and _is_mutating_step(s):
            mut_idx = idx
    if val_idx is None or (mut_idx is not None and val_idx >= mut_idx):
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
    job_name: str,
    job_doc: dict[str, Any],
    step: dict[str, Any],
    perms: dict[str, str],
    secret_hits: list[str],
) -> list[Finding]:
    findings: list[Finding] = []
    raw_steps = job_doc.get("steps")
    iter_steps = [s for s in raw_steps if isinstance(s, dict)] if isinstance(raw_steps, list) else []
    for cs in iter_steps:
        if (
            _safe_text(cs.get("uses")).startswith("actions/checkout")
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
    if _safe_text(step.get("uses")):
        findings.extend(_audit_model_tools(wf_name, job_name, model_with))
    else:
        findings.extend(_audit_model_tools(wf_name, job_name, {"claude_args": _safe_text(step.get("run"))}))
    return findings


def _normalize_cache_key(key: str) -> str:
    norm = _replace_expressions(key.strip(), "*")
    return norm.rsplit("*", 1)[0].rstrip("-_") if "*" in norm else norm


def _has_unsafe_interpolation(text: str) -> bool:
    return any(EVENT_CTX_RE.search(expr) for expr in _iter_expressions(text))


def _audit_step_fr3(
    wf_name: str,
    job_name: str,
    step: dict[str, Any],
    triggers: set[str],
    perms: dict[str, str],
    has_untrusted: bool,
    u_caches: list[tuple[str, str, str]],
    r_caches: list[tuple[str, str, str]],
) -> list[Finding]:
    findings: list[Finding] = []
    run_cmd = _safe_text(step.get("run"))
    step_with = _as_dict(step.get("with"))
    script_in = _safe_text(step_with.get("script"))
    if (run_cmd and _has_unsafe_interpolation(run_cmd)) or (script_in and _has_unsafe_interpolation(script_in)):
        findings.append(
            Finding(
                wf_name,
                job_name,
                "unsafe-run-interpolation",
                "error",
                "Direct untrusted context interpolation in run:/script:",
            )
        )
    uses = _safe_text(step.get("uses"))
    ref_norm = _normalize_context_access(_safe_text(step_with.get("ref")))
    head_tokens: tuple[str, ...] = ("github.event.pull_request.head", "refs/pull/", "github.head_ref")
    if "workflow_run" in triggers:
        head_tokens = (*head_tokens, "github.event.workflow_run.head_sha", "github.event.workflow_run.head_branch")
    if (triggers & HEAD_CHECKOUT_TRIGGERS) and (
        (uses.startswith("actions/checkout") and any(tok in ref_norm for tok in head_tokens))
        or (run_cmd and RUN_PR_CHECKOUT_RE.search(_strip_shell_comments(run_cmd)))
    ):
        findings.append(
            Finding(wf_name, job_name, "prt-head-checkout", "error", "Untrusted trigger checks out PR head ref")
        )
    if uses.startswith("actions/cache"):
        is_rel = bool(RELEASE_JOB_RE.search(job_name)) or any(
            perms.get(sc) == "write" for sc in ("packages", "contents", "id-token", "pages")
        )
        target = r_caches if is_rel else (u_caches if has_untrusted else None)
        if target is not None:
            if isinstance(step_with.get("key"), str):
                target.append((wf_name, job_name, _normalize_cache_key(step_with["key"])))
            restore_raw = step_with.get("restore-keys")
            restore_lines = (
                restore_raw.splitlines()
                if isinstance(restore_raw, str)
                else ([_safe_text(x) for x in restore_raw] if isinstance(restore_raw, list) else [])
            )
            for line in restore_lines:
                if line.strip():
                    target.append((wf_name, job_name, _normalize_cache_key(line)))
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
    vetted_validators: tuple[str, ...],
) -> list[Finding]:
    findings: list[Finding] = []
    writes = sorted(k for k, v in perms.items() if v == "write")
    if writes:
        findings.append(
            Finding(
                wf_name,
                job_name,
                "agent-write-permission",
                "error",
                f"Write scope(s): {', '.join(writes)}",
                details=tuple(writes),
            )
        )
    elif "__default__" in perms:
        findings.append(
            Finding(
                wf_name,
                job_name,
                "agent-write-permission",
                "error",
                "Invalid or omitted permissions block",
                details=(perms["__default__"],),
            )
        )
    if secret_hits:
        findings.append(
            Finding(
                wf_name,
                job_name,
                "agent-write-secret",
                "error",
                f"Privileged secret(s): {', '.join(secret_hits)}",
                details=tuple(secret_hits),
            )
        )
    for ms in agent_steps:
        findings.extend(_audit_inline_model(wf_name, job_name, job_doc, ms, perms, secret_hits))
    for d_name, d_job in _downstream_jobs(job_name, jobs):
        if not _is_read_only(compute_effective_permissions(doc, d_job)):
            findings.extend(_audit_write_job(wf_name, d_name, d_job, vetted_validators))
    return findings


def _validate_job_collections(wf_name: str, job_name: str, job_doc: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if "steps" in job_doc and job_doc["steps"] is not None and not isinstance(job_doc["steps"], list):
        errs.append(f"Malformed workflow {wf_name} job '{job_name}': 'steps' must be a list")
    if "needs" in job_doc and job_doc["needs"] is not None and not isinstance(job_doc["needs"], (str, list)):
        errs.append(f"Malformed workflow {wf_name} job '{job_name}': 'needs' must be a string or list")
    return errs


def _compare_caches(u_caches: list[tuple[str, str, str]], r_caches: list[tuple[str, str, str]]) -> list[Finding]:
    findings: list[Finding] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for u_wf, u_job, u_pre in u_caches:
        for r_wf, r_job, r_pre in r_caches:
            if u_pre and r_pre and (u_pre.startswith(r_pre) or r_pre.startswith(u_pre)):
                key = (u_wf, u_job, r_wf, r_job, r_pre)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(
                    Finding(
                        r_wf,
                        r_job,
                        "shared-untrusted-cache",
                        "error",
                        f"Shared cache prefix '{r_pre}' ({u_wf}:{u_job} -> {r_wf}:{r_job})",
                    )
                )
    return findings


def _audit_single(
    wf_path: Path,
    patterns: tuple[str, ...],
    vetted_validators: tuple[str, ...],
) -> tuple[list[Finding], list[str], list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    wf_name = wf_path.name
    try:
        doc = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [], [f"Failed to parse workflow {wf_name}: {exc}"], [], []
    if not isinstance(doc, dict):
        return [], [f"Workflow {wf_name} root must be a YAML mapping"], [], []
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict):
        return [], [], [], []
    triggers = _get_triggers(doc)
    has_untrusted = bool(triggers & UNTRUSTED_TRIGGERS)
    findings: list[Finding] = []
    errors: list[str] = []
    u_caches: list[tuple[str, str, str]] = []
    r_caches: list[tuple[str, str, str]] = []
    bad_jobs: set[str] = set()
    for job_name, job_doc in jobs.items():
        if isinstance(job_doc, dict):
            job_errs = _validate_job_collections(wf_name, str(job_name), job_doc)
            if job_errs:
                errors.extend(job_errs)
                bad_jobs.add(str(job_name))
    for job_name, job_doc in jobs.items():
        if not isinstance(job_doc, dict) or str(job_name) in bad_jobs:
            continue
        perms = compute_effective_permissions(doc, job_doc)
        secret_hits = _has_sensitive_secret(doc, job_doc)
        steps = [s for s in (job_doc.get("steps") or []) if isinstance(s, dict)]
        agent_steps = [s for s in steps if _matches_agent(_safe_text(s.get("uses")), patterns) or _is_cli_agent_run(s)]
        if _matches_agent(_safe_text(job_doc.get("uses")), patterns) or agent_steps:
            findings.extend(
                _audit_job_agent(
                    wf_name, doc, job_name, job_doc, perms, secret_hits, agent_steps, jobs, vetted_validators
                )
            )
        for step in steps:
            findings.extend(
                _audit_step_fr3(wf_name, job_name, step, triggers, perms, has_untrusted, u_caches, r_caches)
            )
    return findings, errors, u_caches, r_caches


def _waiver_matches_path(waiver_wf: str, finding_wf: str, finding_rel: str) -> bool:
    if "/" in waiver_wf:
        return waiver_wf == finding_rel
    return waiver_wf == finding_wf


def _waiver_covers_details(waiver: Waiver, finding: Finding) -> bool:
    if finding.rule not in SCOPE_PINNED_RULES or not finding.details:
        return True
    return set(finding.details).issubset(set(waiver.accepted))


def _apply_waivers(findings: list[Finding], waivers: list[Waiver], relpaths: dict[str, str]) -> list[Finding]:
    out: list[Finding] = []
    for f in findings:
        f_rel = relpaths.get(f.workflow, f.workflow)
        w = next(
            (
                x
                for x in waivers
                if _waiver_matches_path(x.workflow, f.workflow, f_rel)
                and x.job in ("*", f.job)
                and x.rule == f.rule
                and _waiver_covers_details(x, f)
            ),
            None,
        )
        out.append(Finding(f.workflow, f.job, f.rule, f.severity, f.message, True, w.id, f.details) if w else f)
    return out


def audit_workflows(
    workflows_dir: Path,
    waivers_path: Path | None = None,
    agent_patterns: tuple[str, ...] = DEFAULT_AGENT_PATTERNS,
    vetted_validators: tuple[str, ...] = VETTED_VALIDATOR_ACTIONS,
    today: date | None = None,
) -> AuditResult:
    """Audit all `.yml` and `.yaml` files in `workflows_dir` against Layer 1 rules."""
    waivers, errors = load_waivers(waivers_path, today=today)
    if not workflows_dir.is_dir():
        return AuditResult(0, [], [*errors, f"Directory not found: {workflows_dir}"])
    files = sorted(p for p in workflows_dir.iterdir() if p.is_file() and p.suffix in {".yml", ".yaml"})
    findings: list[Finding] = []
    relpaths: dict[str, str] = {}
    all_u_caches: list[tuple[str, str, str]] = []
    all_r_caches: list[tuple[str, str, str]] = []
    for wf in files:
        relpaths[wf.name] = posixpath.normpath(f"{workflows_dir.name}/{wf.name}")
        f_list, f_errs, u_caches, r_caches = _audit_single(wf, agent_patterns, vetted_validators)
        findings.extend(f_list)
        errors.extend(f_errs)
        all_u_caches.extend(u_caches)
        all_r_caches.extend(r_caches)
    findings.extend(_compare_caches(all_u_caches, all_r_caches))
    return AuditResult(len(files), _apply_waivers(findings, waivers, relpaths), errors)
