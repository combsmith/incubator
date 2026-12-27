"""Layer 1 — Static workflow privilege-separation & waiver auditor (FR-1..FR-3)."""

from __future__ import annotations

import fnmatch
import json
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
DYNAMIC_SECRET_BRACKET_RE = re.compile(r"\bsecrets\s*\[\s*(?!['\"])", re.IGNORECASE)
TOJSON_SECRETS_RE = re.compile(r"\btoJSON\s*\(\s*secrets\s*\)", re.IGNORECASE)
EVENT_CTX_RE = re.compile(
    r"\bgithub(?:\.\s*(?:event|head_ref)\b|\[\s*['\"](?:event|head_ref)['\"]\s*\])", re.IGNORECASE
)
_BARE_GITHUB_RE = re.compile(r"\bgithub\b(?![.\[])", re.IGNORECASE)
BASH_DIRECT_SCRIPT_RE = re.compile(r"^Bash\(([^)\s]+)(?:\s[^)]*)?\)$")
NETWORK_TOOL_NAMES = frozenset({"curl", "wget", "nc", "ncat", "netcat", "socat", "ssh", "scp", "rsync"})
SAFE_BASH_WILDCARD_CMDS = frozenset({"cat", "jq"})
INLINE_EXEC_FLAGS = frozenset({"-c", "-m", "-e", "--eval", "-p", "--print", "-r", "--require"})
WRITE_TOOL_RE = re.compile(r"^(?:Write|Edit|MultiEdit|NotebookEdit)(?:\(([^)]*)\))?$")
_CLI_AGENT_NAMES = frozenset({"claude", "codex", "aider"})
_CLI_AGENT_PACKAGES = frozenset({"@anthropic-ai/claude-code", "claude-code", "codex", "aider-chat", "aider"})
_SHELL_KEYWORDS = frozenset({"if", "then", "elif", "else", "while", "until", "do", "!"})
_WRAPPER_CMDS = frozenset({"nohup", "time", "command", "exec"})
_PKG_RUNNERS = frozenset({"npx", "uvx", "bunx", "pnpx"})
_NOOP_CMD_NAMES = frozenset({"echo", "printf", "true", "false", "set", "cd", "export", "cat"})
_VALIDATOR_WORDS = frozenset({"check", "validate", "validator", "validation", "verify", "schema", "gate"})
_SCRIPT_EXTS = (".py", ".sh", ".js", ".mjs", ".ts", ".rb", ".pl")
_VALIDATOR_MODULES = frozenset({"agent_firewall"})
_HTTP_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_CURL_WRITE_LONG = ("--data", "--form", "--json", "--upload-file")
_WGET_WRITE_LONG = ("--post-data", "--post-file", "--body-data", "--body-file")
_CURL_SAFE_CLUSTER_PREFIX = frozenset("sSLkfivqGg")
_FORBIDDEN_PERM_MODES = {
    "bypasspermissions": "flag:bypassPermissions",
    "acceptedits": "flag:acceptEdits",
    "dontask": "flag:dontAsk",
}
_BRACKET_KEY_RE = re.compile(r"\[\s*(?:'([A-Za-z0-9_-]+)'|\"([A-Za-z0-9_-]+)\")\s*\]")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
RELEASE_JOB_RE = re.compile(r"(?:release|publish|deploy)", re.IGNORECASE)
MUTATE_STEP_RE = re.compile(
    r"(?:post_signals|post[-_]comment|\bpost\.py\b|\bpost\s|\bgit\s+push\b|"
    r"\bgh\s+(?:pr\s+(?:merge|comment|create|edit|close|review)|issue\s+(?:comment|create|edit|close)|"
    r"release\s+create|workflow\s+run)\b|\b(?:publish|deploy)\b|\.post\()",
    re.IGNORECASE,
)
GH_API_MUTATE_RE = re.compile(
    r"(?:(?:-X|--method)\s*(?i:POST|PUT|PATCH|DELETE)\b|-[fF]\b|--(?:raw-)?field\b|--input\b)"
)
MUTATING_ACTION_RE = re.compile(
    r"(?:publish|deploy|create-pull-request|comment|release|gh-pages|github-script)", re.IGNORECASE
)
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


def _join_line_continuations(script: str) -> str:
    return script.replace("\\\r\n", " ").replace("\\\n", " ")


def _strip_shell_comments(script: str) -> str:
    joined = _join_line_continuations(script)
    lines: list[str] = []
    for raw_line in joined.splitlines():
        cleaned = _strip_inline_comment(raw_line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _normalize_context_access(text: str) -> str:
    dotted = _BRACKET_KEY_RE.sub(lambda m: f".{m.group(1) or m.group(2)}", text.lower())
    return ".".join(part.strip() for part in dotted.split("."))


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


def _canonical_interp(base: str) -> str:
    low = base.lower()
    if low in INTERP_WILDCARD_NAMES:
        return low
    for prefix, canonical in (("python", "python3"), ("node", "node"), ("perl", "perl"), ("ruby", "ruby")):
        if (
            low.startswith(prefix)
            and len(low) > len(prefix)
            and all(c.isdigit() or c == "." for c in low[len(prefix) :])
        ):
            return canonical
    return low


def _extract_cmd_substitutions(text: str) -> list[str]:
    found: list[str] = []
    in_single = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            in_single = not in_single
            i += 1
            continue
        if in_single:
            i += 1
            continue
        if ch == "$" and i + 1 < n and text[i + 1] == "(":
            depth = 1
            j = i + 2
            while j < n and depth > 0:
                depth += (text[j] == "(") - (text[j] == ")")
                j += 1
            if depth == 0:
                inner = text[i + 2 : j - 1]
                found.append(inner)
                found.extend(_extract_cmd_substitutions(inner))
            i = j
            continue
        if ch == "`":
            end = text.find("`", i + 1)
            if end != -1:
                found.append(text[i + 1 : end])
                i = end + 1
                continue
        i += 1
    return found


def _split_shell_ops(script: str) -> list[tuple[str, str, str]]:
    """Split shell script into (prev_op, segment, next_op) preserving control operators."""
    cleaned = _strip_shell_comments(script)
    pieces: list[tuple[str, str]] = []
    for line in cleaned.splitlines():
        i = 0
        start = 0
        in_quote: str | None = None
        n = len(line)
        while i < n:
            ch = line[i]
            if in_quote:
                if ch == in_quote:
                    in_quote = None
                i += 1
                continue
            if ch in {"'", '"'}:
                in_quote = ch
                i += 1
                continue
            two = line[i : i + 2]
            if two in {"&&", "||"}:
                pieces.append((line[start:i].strip().lstrip("(").strip(), two))
                i += 2
                start = i
                continue
            if ch in {";", "|", "&"}:
                pieces.append((line[start:i].strip().lstrip("(").strip(), ch))
                i += 1
                start = i
                continue
            i += 1
        tail = line[start:].strip().lstrip("(").strip()
        if tail:
            pieces.append((tail, ""))
    out: list[tuple[str, str, str]] = []
    prev_op = ""
    for seg, next_op in pieces:
        if seg:
            out.append((prev_op, seg, next_op))
        prev_op = next_op
    return out


def _iter_shell_segments(script: str) -> list[str]:
    return [seg for _, seg, _ in _split_shell_ops(script)]


def _skip_wrapper_flags(base: str, tokens: list[str], idx: int) -> int:
    idx += 1
    if base == "env":
        while idx < len(tokens) and (tokens[idx].startswith("-") or _ENV_ASSIGN_RE.match(tokens[idx])):
            opt = tokens[idx]
            idx += 2 if opt in {"-u", "-C"} else 1
    elif base == "sudo":
        while idx < len(tokens) and tokens[idx].startswith("-"):
            opt = tokens[idx]
            idx += 2 if opt in {"-u", "-g", "-C", "-h", "-p"} else 1
    elif base == "timeout":
        while idx < len(tokens) and tokens[idx].startswith("-"):
            opt = tokens[idx]
            idx += 2 if opt in {"-k", "-s"} else 1
        if idx < len(tokens):
            idx += 1
    elif base == "nice":
        if idx < len(tokens) and tokens[idx] == "-n":
            idx += 2
        elif idx < len(tokens) and tokens[idx].startswith("--adjustment="):
            idx += 1
    elif base == "stdbuf":
        while idx < len(tokens) and tokens[idx].startswith("-"):
            idx += 2 if tokens[idx] in {"-i", "-o", "-e"} else 1
    return idx


def _skip_pkg_runner(tokens: list[str], idx: int, seen_pkgs: list[str]) -> int:
    idx += 1
    while idx < len(tokens) and tokens[idx].startswith("-"):
        opt = tokens[idx]
        if opt in {"-p", "--package", "--from", "--with"} and idx + 1 < len(tokens):
            seen_pkgs.append(tokens[idx + 1])
            idx += 2
        elif opt.startswith(("--package=", "--from=", "--with=")):
            seen_pkgs.append(opt.split("=", 1)[1])
            idx += 1
        else:
            idx += 1
    return idx


def _strip_cmd_prefixes(
    tokens: list[str], *, strip_python_m: bool = True, seen_pkgs: list[str] | None = None
) -> list[str]:
    idx = 0
    pkgs = seen_pkgs if seen_pkgs is not None else []
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in _SHELL_KEYWORDS or _ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        base = tok.rsplit("/", 1)[-1].lower()
        if base in _WRAPPER_CMDS:
            idx += 1
        elif base in {"env", "sudo", "timeout", "nice", "stdbuf"}:
            idx = _skip_wrapper_flags(base, tokens, idx)
        elif base in _PKG_RUNNERS:
            idx = _skip_pkg_runner(tokens, idx, pkgs)
        elif (
            strip_python_m
            and _canonical_interp(base) in {"python", "python3"}
            and idx + 1 < len(tokens)
            and tokens[idx + 1] == "-m"
        ):
            idx += 2
        else:
            break
    return tokens[idx:]


def _pkg_matches_agent(pkg: str) -> bool:
    clean = pkg.strip().lower()
    if clean.startswith("@"):
        parts = clean.split("@")
        clean = f"@{parts[1]}" if len(parts) >= 2 else clean
    else:
        clean = clean.split("@", 1)[0]
    return clean in _CLI_AGENT_PACKAGES or clean.rsplit("/", 1)[-1] in _CLI_AGENT_NAMES


def _is_cli_agent_run(step: dict[str, Any]) -> bool:
    raw = _safe_text(step.get("run"))
    candidates = [raw, *_extract_cmd_substitutions(raw)]
    for text in candidates:
        for seg in _iter_shell_segments(text):
            seen_pkgs: list[str] = []
            rest = _strip_cmd_prefixes(_tokens_for_segment(seg), seen_pkgs=seen_pkgs)
            if any(_pkg_matches_agent(p) for p in seen_pkgs):
                return True
            if rest and _pkg_matches_agent(rest[0]):
                return True
    return False


def _scan_text_secrets(text: str, hits: set[str]) -> None:
    if TOJSON_SECRETS_RE.search(text):
        hits.add("toJSON(secrets)")
    if DYNAMIC_SECRET_BRACKET_RE.search(text):
        hits.add("secrets[<dynamic>]")
    for expr in _iter_expressions(text):
        low = expr.lower()
        if "format(" in low and "secrets" in low:
            hits.add("format(secrets)")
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


def _apply_perm_mode(mode_val: str, flags: list[str]) -> None:
    if mapped := _FORBIDDEN_PERM_MODES.get(mode_val.strip().lower()):
        flags.append(mapped)


def _ingest_settings_value(raw: Any, tools: list[str], flags: list[str]) -> None:
    data: Any = None
    if isinstance(raw, dict):
        data = raw
    elif isinstance(raw, str) and raw.strip().startswith("{"):
        try:
            data = json.loads(raw)
        except ValueError:
            flags.append("malformed:settings")
            return
    else:
        flags.append("unresolvable:settings")
        return
    if not isinstance(data, dict):
        flags.append("malformed:settings")
        return
    perms_obj = data.get("permissions")
    if isinstance(perms_obj, dict):
        allow_list = perms_obj.get("allow")
        if isinstance(allow_list, list):
            for item in allow_list:
                tools.extend(_split_tools(_safe_text(item)))
        if isinstance(perms_obj.get("defaultMode"), str):
            _apply_perm_mode(perms_obj["defaultMode"], flags)
    for key in ("defaultMode", "permission_mode", "permissionMode"):
        if isinstance(data.get(key), str):
            _apply_perm_mode(data[key], flags)
    for key in ("allowedTools", "allowed_tools"):
        raw_t = data.get(key)
        if isinstance(raw_t, list):
            for item in raw_t:
                tools.extend(_split_tools(_safe_text(item)))
        elif isinstance(raw_t, str) and raw_t.strip():
            tools.extend(_split_tools(raw_t))


def _parse_claude_args(model_with: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Linearly parse claude_args, settings, and YAML tool/mode inputs without backtracking regexes."""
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
            elif low.startswith("--permission-mode="):
                _apply_perm_mode(tok.split("=", 1)[1], flags)
            elif low == "--permission-mode" and idx + 1 < len(tokens):
                _apply_perm_mode(tokens[idx + 1], flags)
                idx += 1
            elif low.startswith("--settings="):
                _ingest_settings_value(tok.split("=", 1)[1], tools, flags)
            elif low == "--settings" and idx + 1 < len(tokens):
                _ingest_settings_value(tokens[idx + 1], tools, flags)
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

    for mode_key in ("permission_mode", "permissionMode"):
        if model_with.get(mode_key) is not None:
            _apply_perm_mode(_safe_text(model_with.get(mode_key)), flags)
    if "settings" in model_with and model_with["settings"] is not None:
        _ingest_settings_value(model_with["settings"], tools, flags)
    for key in ("allowed_tools", "allowedTools"):
        raw = model_with.get(key)
        if isinstance(raw, list):
            for item in raw:
                tools.extend(_split_tools(_safe_text(item)))
        elif isinstance(raw, str) and raw.strip():
            tools.extend(_split_tools(raw))
    return tools, flags


def _bash_inner_cmd(tool: str) -> tuple[str, str, str]:
    inner = tool[5:-1].strip()
    end = 0
    while end < len(inner) and inner[end] not in {" ", "\t", "\n", ":"}:
        end += 1
    return inner, inner[:end], inner[:end].rsplit("/", 1)[-1].lower()


def _is_network_tool(tool: str) -> bool:
    if tool.startswith("WebFetch"):
        return True
    if not tool.startswith("Bash(") or not tool.endswith(")"):
        return False
    _, _, cmd_base = _bash_inner_cmd(tool)
    return cmd_base in NETWORK_TOOL_NAMES


def _extract_bash_script(tool: str) -> str | None:
    if tool.startswith("Bash(") and tool.endswith(")"):
        inner, raw_cmd, cmd_base = _bash_inner_cmd(tool)
        cmd = _canonical_interp(cmd_base)
        if cmd in INTERP_WILDCARD_NAMES:
            rest = inner[len(raw_cmd) :].lstrip(" \t\n:")
            if not rest or rest == "*":
                return "*"
            tokens = rest.split()
            idx = 0
            while idx < len(tokens) and tokens[idx].startswith("-"):
                idx += 1
            if any(tok in INLINE_EXEC_FLAGS for tok in tokens[:idx]):
                return "*"
            return tokens[idx].removesuffix(":*") if idx < len(tokens) else "*"
    if dm := BASH_DIRECT_SCRIPT_RE.match(tool):
        tok = dm.group(1).removesuffix(":*")
        if _canonical_interp(tok.rsplit("/", 1)[-1].lower()) in INTERP_WILDCARD_NAMES:
            return "*"
        if tok.startswith("./") or ("/" in tok and tok.endswith((".py", ".sh"))):
            return tok
    return None


def _is_unrestricted_bash(tool: str) -> bool:
    if tool in {"Bash", "Bash(*)", "Bash(:*)"}:
        return True
    if not tool.startswith("Bash(") or not tool.endswith(")"):
        return False
    inner, _raw_cmd, cmd_base = _bash_inner_cmd(tool)
    if _canonical_interp(inner.lower().removesuffix(":*").rsplit("/", 1)[-1]) in INTERP_WILDCARD_NAMES:
        return True
    if _extract_bash_script(tool) == "*":
        return True
    if "*" in inner:
        if cmd_base in SAFE_BASH_WILDCARD_CMDS and not any(ch in inner for ch in ";|&$`"):
            return False
        return True
    return False


def _is_sensitive_write_scope(norm_scope: str, prefix: str) -> bool:
    if prefix in {".github", ".git", "scripts"} or prefix.startswith((".github/", ".git/", "scripts/")):
        return True
    if norm_scope.endswith((".sh", ".yml", ".yaml")):
        return True
    return fnmatch.fnmatch(".github/workflows/ci.yml", norm_scope)


def _audit_write_scopes(wf_name: str, job_name: str, write_pairs: list[tuple[str, str]]) -> list[Finding]:
    findings: list[Finding] = []
    for raw_write, scope in write_pairs:
        norm_scope = _norm_posix(scope)
        prefix = _glob_prefix(norm_scope)
        if (
            scope == "*"
            or not norm_scope
            or norm_scope in {".", "./", "/", ".."}
            or norm_scope.startswith("../")
            or not prefix
        ):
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
        elif _is_sensitive_write_scope(norm_scope, prefix):
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "split-trust-tool-allowlist",
                    "error",
                    f"Model job allows write tool on sensitive path '{raw_write}'",
                    details=(f"sensitive-write:{raw_write}",),
                )
            )
    return findings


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
        elif _is_network_tool(tool):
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
    findings.extend(_audit_write_scopes(wf_name, job_name, write_pairs))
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


def _curl_token_writes(tok: str) -> bool:
    if not tok.startswith("-") or tok.startswith("--") or len(tok) < 2:
        return False
    if tok[1] in "dFT":
        return True
    for idx, ch in enumerate(tok[1:], start=1):
        if ch in "dFT":
            return all(c in _CURL_SAFE_CLUSTER_PREFIX for c in tok[1:idx])
    return False


def _segment_is_mutating_http(seg: str) -> bool:
    rest = _strip_cmd_prefixes(_tokens_for_segment(seg), strip_python_m=False)
    if not rest:
        return False
    cmd = rest[0].rsplit("/", 1)[-1].lower()
    args = rest[1:]
    if cmd == "curl":
        for idx, tok in enumerate(args):
            if _curl_token_writes(tok):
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
    cmd_base = _canonical_interp(rest[0].rsplit("/", 1)[-1].lower())
    if cmd_base in _NOOP_CMD_NAMES:
        return False
    if cmd_base not in INTERP_WILDCARD_NAMES:
        return _is_validator_name(rest[0], require_script=True)
    idx = 1
    while idx < len(rest) and rest[idx].startswith("-"):
        opt = rest[idx]
        if opt in INLINE_EXEC_FLAGS - {"-m"}:
            return False
        if opt == "-m" and idx + 1 < len(rest):
            return rest[idx + 1].split(".", 1)[0].lower() in _VALIDATOR_MODULES
        idx += 1
    return idx < len(rest) and _is_validator_name(rest[idx], require_script=True)


def _shell_has_errexit(step: dict[str, Any]) -> tuple[bool, bool]:
    raw_shell = step.get("shell")
    if raw_shell is None:
        return True, True
    shell = _safe_text(raw_shell).strip().lower()
    if shell == "bash":
        return True, True
    if shell == "sh":
        return True, False
    tokens = shell.split()
    has_e = any(t == "-e" or (t.startswith("-") and not t.startswith("--") and "e" in t[1:]) for t in tokens[1:])
    has_pf = "pipefail" in shell or any(
        t.startswith("-") and not t.startswith("--") and "o" in t[1:] for t in tokens[1:]
    )
    return has_e, has_pf


def _is_validator_step(step: dict[str, Any], vetted_validators: tuple[str, ...]) -> bool:
    uses = _safe_text(step.get("uses")).strip()
    if uses:
        base = uses.split("@", 1)[0].rstrip("/").lower()
        if not any(base == v.rstrip("/").lower() for v in vetted_validators):
            return False
        step_with = _as_dict(step.get("with"))
        cmd = _safe_text(step_with.get("command")).strip()
        mode = _safe_text(step_with.get("mode")).strip()
        return cmd in {"", "scan-payload"} and mode in {"", "enforce"}
    has_errexit, default_pipefail = _shell_has_errexit(step)
    if not has_errexit:
        return False
    cleaned_run = _strip_shell_comments(_safe_text(step.get("run")))
    if not cleaned_run or _is_mutating_run(cleaned_run):
        return False
    if "set +e" in cleaned_run or "set +o errexit" in cleaned_run:
        return False
    pipefail_active = default_pipefail or "pipefail" in cleaned_run
    for prev_op, seg, next_op in _split_shell_ops(cleaned_run):
        if not _segment_runs_validator(seg):
            continue
        if prev_op in {"||", "|"} or next_op in {"||", "&"}:
            continue
        if next_op == "|" and not pipefail_active:
            continue
        return True
    return False


def _is_literally_false(step: dict[str, Any]) -> bool:
    cond = step.get("if")
    if cond is False:
        return True
    if isinstance(cond, str):
        stripped = cond.strip()
        if stripped.startswith("${{") and stripped.endswith("}}"):
            stripped = stripped[3:-2].strip()
        return stripped.lower() == "false"
    return False


def _is_safe_pre_validator_step(step: dict[str, Any]) -> bool:
    if _is_literally_false(step):
        return True
    uses = _safe_text(step.get("uses")).strip()
    if uses:
        base = uses.split("@", 1)[0].lower()
        if base == "actions/checkout":
            step_with = _as_dict(step.get("with"))
            ref_norm = _normalize_context_access(_safe_text(step_with.get("ref")))
            repo_norm = _normalize_context_access(_safe_text(step_with.get("repository")))
            return (
                step_with.get("persist-credentials") is False
                and "head" not in ref_norm
                and "refs/pull/" not in ref_norm
                and "head.repo" not in repo_norm
            )
        return base.startswith("actions/setup-") or base in {"actions/download-artifact", "actions/cache/restore"}
    ops = _split_shell_ops(_safe_text(step.get("run")))
    if not ops:
        return False
    for _, seg, next_op in ops:
        if next_op in {"||", "&", "|"}:
            return False
        toks = _tokens_for_segment(seg)
        if not toks:
            continue
        cmd = toks[0].rsplit("/", 1)[-1].lower()
        if cmd == "mkdir":
            continue
        if cmd in {"pip", "pip3"} and "install" in toks and "--require-hashes" in toks:
            continue
        return False
    return True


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
        _safe_text(s.get("uses")).lower().startswith("actions/checkout")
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
    elif any(not _is_safe_pre_validator_step(s) for s in d_steps[:val_idx]):
        findings.append(
            Finding(
                wf_name,
                d_name,
                "split-trust-write-job",
                "error",
                f"Write job '{d_name}' runs non-setup step before validator",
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
            _safe_text(cs.get("uses")).lower().startswith("actions/checkout")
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
    return any(EVENT_CTX_RE.search(expr) or _BARE_GITHUB_RE.search(expr) for expr in _iter_expressions(text))


def _record_cache_entry(
    wf_name: str,
    job_name: str,
    raw_key: str,
    is_rel: bool,
    has_untrusted: bool,
    u_caches: list[tuple[str, str, str]],
    r_caches: list[tuple[str, str, str]],
) -> None:
    if not raw_key.strip():
        return
    norm = _normalize_cache_key(raw_key)
    if is_rel:
        r_caches.append((wf_name, job_name, norm))
    if has_untrusted:
        u_caches.append((wf_name, job_name, norm))


def _audit_checkout_ref(
    step_with: dict[str, Any],
    run_cmd: str,
    uses_low: str,
    triggers: set[str],
    tainted_vars: set[str],
) -> bool:
    head_tokens: tuple[str, ...] = (
        "github.event.pull_request.head",
        "github.event.pull_request.merge_commit_sha",
        "refs/pull/",
        "github.head_ref",
    )
    if "workflow_run" in triggers:
        head_tokens = (*head_tokens, "github.event.workflow_run.head_sha", "github.event.workflow_run.head_branch")
    if uses_low.startswith("actions/checkout"):
        ref_norm = _normalize_context_access(_safe_text(step_with.get("ref")))
        repo_norm = _normalize_context_access(_safe_text(step_with.get("repository")))
        if any(tok in ref_norm for tok in head_tokens) or "github.event.pull_request.head.repo" in repo_norm:
            return True
        if any(f"env.{v}" in ref_norm or f"${v}" in ref_norm for v in tainted_vars):
            return True
    return bool(run_cmd and RUN_PR_CHECKOUT_RE.search(_strip_shell_comments(run_cmd)))


def _is_inline_firewall_step(step: dict[str, Any], vetted_validators: tuple[str, ...]) -> bool:
    uses = _safe_text(step.get("uses")).strip()
    if not uses:
        return False
    base = uses.split("@", 1)[0].rstrip("/").lower()
    if not any(base == v.rstrip("/").lower() for v in vetted_validators):
        return False
    step_with = _as_dict(step.get("with"))
    cmd = _safe_text(step_with.get("command")).strip().lower()
    return cmd not in {"audit-workflows", "eval"}


_ALLOWED_DECISIONS = frozenset({"'invoke_sanitized'", "'read_only_only'"})
_MAX_EXPR_DEPTH = 64
_SINGLE_CHAR_TOKENS = frozenset({"(", ")", "[", "]", "!", "<", ">"})
_WORD_STOP_CHARS = frozenset({"(", ")", "[", "]", "!", "&", "|", "=", "<", ">", "'"})


def _tokenize_gha_expr(expr: str) -> list[str] | None:
    """Linearly tokenize a GitHub Actions boolean expression (no backtracking regex)."""
    tokens: list[str] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        two = expr[i : i + 2]
        if two in {"&&", "||", "==", "!=", "<=", ">="}:
            tokens.append(two)
            i += 2
            continue
        if ch in _SINGLE_CHAR_TOKENS:
            tokens.append(ch)
            i += 1
            continue
        if ch == "'":
            j = i + 1
            while j < n:
                if expr[j] == "'":
                    if j + 1 < n and expr[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            if j >= n:
                return None
            tokens.append(expr[i : j + 1])
            i = j + 1
            continue
        j = i
        while j < n and not expr[j].isspace() and expr[j] not in _WORD_STOP_CHARS:
            j += 1
        if j == i:
            return None
        tokens.append(expr[i:j])
        i = j
    return tokens


def _is_decision_ref(ref_tokens: list[str], fw_id: str, scope: str = "steps") -> bool:
    fw_low = fw_id.lower()
    if len(ref_tokens) == 1:
        return ref_tokens[0].lower() == f"{scope}.{fw_low}.outputs.decision"
    if (
        len(ref_tokens) == 5
        and ref_tokens[0].lower() == scope
        and ref_tokens[1] == "["
        and ref_tokens[2].startswith("'")
        and ref_tokens[2][1:-1].replace("''", "'").lower() == fw_low
        and ref_tokens[3] == "]"
        and ref_tokens[4].lower() == ".outputs.decision"
    ):
        return True
    return False


def _parse_and_check_decision(tokens: list[str], fw_id: str, scope: str = "steps") -> bool:
    """Return True iff the parsed boolean expression guarantees decision in {invoke_sanitized, read_only_only}."""
    pos = 0

    def parse_or(depth: int = 0) -> bool | None:
        nonlocal pos
        left = parse_and(depth)
        if left is None:
            return None
        ok = left
        while pos < len(tokens) and tokens[pos] == "||":
            pos += 1
            right = parse_and(depth)
            if right is None:
                return None
            ok = ok and right
        return ok

    def parse_and(depth: int = 0) -> bool | None:
        nonlocal pos
        left = parse_unary(depth)
        if left is None:
            return None
        ok = left
        while pos < len(tokens) and tokens[pos] == "&&":
            pos += 1
            right = parse_unary(depth)
            if right is None:
                return None
            ok = ok or right
        return ok

    def parse_unary(depth: int = 0) -> bool | None:
        nonlocal pos
        if depth > _MAX_EXPR_DEPTH or pos >= len(tokens):
            return None
        tok = tokens[pos]
        if tok == "!":
            pos += 1
            inner = parse_unary(depth + 1)
            return None if inner is None else False
        if tok == "(":
            pos += 1
            inner = parse_or(depth + 1)
            if inner is None or pos >= len(tokens) or tokens[pos] != ")":
                return None
            pos += 1
            return inner
        start = pos
        while pos < len(tokens) and tokens[pos] not in {"||", "&&", ")"}:
            if tokens[pos] == "(":
                paren_depth = 1
                pos += 1
                while pos < len(tokens) and paren_depth > 0:
                    paren_depth += (tokens[pos] == "(") - (tokens[pos] == ")")
                    pos += 1
                if paren_depth != 0:
                    return None
                continue
            pos += 1
        atom = tokens[start:pos]
        if not atom:
            return None
        if atom.count("==") == 1:
            eq_idx = atom.index("==")
            lhs, rhs = atom[:eq_idx], atom[eq_idx + 1 :]
            if len(rhs) == 1 and rhs[0].lower() in _ALLOWED_DECISIONS and _is_decision_ref(lhs, fw_id, scope):
                return True
            if len(lhs) == 1 and lhs[0].lower() in _ALLOWED_DECISIONS and _is_decision_ref(rhs, fw_id, scope):
                return True
        return False

    result = parse_or()
    return bool(result) and pos == len(tokens)


def _if_gates_decision(cond: Any, fw_id: str, scope: str = "steps") -> bool:
    if not isinstance(cond, str):
        return False
    if "${{" in cond or "}}" in cond:
        # GitHub Actions turns any field with characters outside a single ${{ ... }}
        # (including trailing '\n' from YAML block scalars `|`/`>` or outer spaces)
        # into a non-empty format string, which evaluates as truthy.
        if not (cond.startswith("${{") and cond.endswith("}}")):
            return False
        expr = cond[3:-2].strip()
        if "${{" in expr or "}}" in expr:
            return False
    else:
        expr = cond.strip()
    if not expr:
        return False
    tokens = _tokenize_gha_expr(expr)
    if not tokens:
        return False
    if any(not tok.startswith("'") and ("${{" in tok or "}}" in tok) for tok in tokens):
        return False
    for idx in range(len(tokens) - 1):
        if tokens[idx].lower() in {"always", "failure", "cancelled"} and tokens[idx + 1] == "(":
            return False
    return _parse_and_check_decision(tokens, fw_id, scope)


def _audit_inline_decision_gates(
    wf_name: str,
    job_name: str,
    steps: list[dict[str, Any]],
    patterns: tuple[str, ...],
    vetted_validators: tuple[str, ...],
    upstream_gated: bool = False,
) -> list[Finding]:
    findings: list[Finding] = []
    has_fw = any(_is_inline_firewall_step(s, vetted_validators) for s in steps)
    fw_ids: list[str] = []
    for step in steps:
        if _is_inline_firewall_step(step, vetted_validators):
            fw_ids.append(_safe_text(step.get("id")).strip())
            continue
        if not (_matches_agent(_safe_text(step.get("uses")), patterns) or _is_cli_agent_run(step)):
            continue
        if fw_ids:
            gated = all(fid and _if_gates_decision(step.get("if"), fid) for fid in fw_ids)
        else:
            # Agent step running before the job's first firewall step: only a valid upstream gate covers it.
            gated = upstream_gated or not has_fw
        if not gated:
            findings.append(
                Finding(
                    wf_name,
                    job_name,
                    "missing-decision-gate",
                    "error",
                    "Inline agent step must follow AgentFirewall and gate 'if:' on steps.<id>.outputs.decision",
                )
            )
    return findings


def _needs_list(job_doc: dict[str, Any]) -> set[str]:
    needs = job_doc.get("needs")
    if isinstance(needs, str):
        return {needs}
    if isinstance(needs, list):
        return {n for n in needs if isinstance(n, str)}
    return set()


def _reachable(starts: set[str], dependents: dict[str, list[str]]) -> set[str]:
    """Return all job names strictly downstream of `starts` (including via cycle)."""
    seen: set[str] = set()
    queue: deque[str] = deque()
    for start in starts:
        queue.extend(dependents.get(start, ()))
    while queue:
        cur = queue.popleft()
        if cur in seen:
            continue
        seen.add(cur)
        queue.extend(dependents.get(cur, ()))
    return seen


def _job_need_names(job_doc: dict[str, Any]) -> list[str]:
    needs = job_doc.get("needs")
    if isinstance(needs, (str, int, float, bool)):
        return [str(needs)]
    if isinstance(needs, list):
        return [str(p) for p in needs if isinstance(p, (str, int, float, bool))]
    return []


def _classify_gate_and_agent_jobs(
    jobs: dict[str, Any],
    patterns: tuple[str, ...],
    vetted_validators: tuple[str, ...],
    skip_jobs: set[str],
) -> tuple[list[tuple[str, dict[str, Any]]], list[tuple[str, dict[str, Any], bool]]]:
    """Return dedicated firewall gate jobs (name, job) and agent jobs (name, job, has_inline_firewall)."""
    gate_candidates: list[tuple[str, dict[str, Any]]] = []
    agent_jobs: list[tuple[str, dict[str, Any], bool]] = []
    for name, job in jobs.items():
        if not isinstance(job, dict) or str(name) in skip_jobs:
            continue
        steps = [s for s in (job.get("steps") or []) if isinstance(s, dict)]
        has_fw = any(_is_inline_firewall_step(s, vetted_validators) for s in steps)
        has_agent = _matches_agent(_safe_text(job.get("uses")), patterns) or any(
            _matches_agent(_safe_text(s.get("uses")), patterns) or _is_cli_agent_run(s) for s in steps
        )
        if has_fw and not has_agent:
            gate_candidates.append((str(name), job))
        elif has_agent:
            agent_jobs.append((str(name), job, has_fw))
    dependents: dict[str, list[str]] = {}
    for child_key, child_doc in jobs.items():
        if not isinstance(child_doc, dict):
            continue
        for parent_str in _job_need_names(child_doc):
            dependents.setdefault(parent_str, []).append(str(child_key))
    agent_names = {name for name, _, _ in agent_jobs}
    downstream_of_agents = _reachable(agent_names, dependents)
    gate_jobs = [
        (g_name, g_job)
        for g_name, g_job in gate_candidates
        if not (g_name in downstream_of_agents and not (_reachable({g_name}, dependents) & agent_names))
    ]
    return gate_jobs, agent_jobs


def _gate_publishes_firewall_decision(job: dict[str, Any], vetted_validators: tuple[str, ...]) -> bool:
    """True when the gate job's outputs.decision is exactly a firewall step's steps.<id>.outputs.decision."""
    raw_decision = _as_dict(job.get("outputs")).get("decision")
    if not isinstance(raw_decision, str):
        return False
    if not (raw_decision.startswith("${{") and raw_decision.endswith("}}")):
        return False
    inner = raw_decision[3:-2].strip()
    if "${{" in inner or "}}" in inner:
        return False
    tokens = _tokenize_gha_expr(inner)
    if not tokens:
        return False
    for step in job.get("steps") or []:
        if isinstance(step, dict) and _is_inline_firewall_step(step, vetted_validators):
            fid = _safe_text(step.get("id")).strip()
            if fid and _is_decision_ref(tokens, fid):
                return True
    return False


_RAW_EVENT_PATH_RE = re.compile(r"\bGITHUB_EVENT_PATH\b|\bgithub\.event_path\b")


def _text_reads_raw_event(text: str) -> bool:
    return _has_unsafe_interpolation(text) or bool(_RAW_EVENT_PATH_RE.search(text))


def _mapping_reads_raw_event(mapping: Any) -> bool:
    return isinstance(mapping, dict) and any(isinstance(v, str) and _text_reads_raw_event(v) for v in mapping.values())


def _step_reads_raw_event(step: dict[str, Any], patterns: tuple[str, ...], vetted_validators: tuple[str, ...]) -> bool:
    if _is_inline_firewall_step(step, vetted_validators):
        return False
    run_cmd = _safe_text(step.get("run"))
    if _mapping_reads_raw_event(step.get("env")) or (run_cmd and _RAW_EVENT_PATH_RE.search(run_cmd)):
        return True
    if not (_matches_agent(_safe_text(step.get("uses")), patterns) or _is_cli_agent_run(step)):
        return False
    return _mapping_reads_raw_event(step.get("with")) or bool(run_cmd and _has_unsafe_interpolation(run_cmd))


def _agent_step_reads_raw_event(
    doc: dict[str, Any],
    job: dict[str, Any],
    patterns: tuple[str, ...],
    vetted_validators: tuple[str, ...],
) -> bool:
    if (
        _mapping_reads_raw_event(doc.get("env"))
        or _mapping_reads_raw_event(job.get("env"))
        or _mapping_reads_raw_event(_as_dict(job.get("container")).get("env"))
    ):
        return True
    if _matches_agent(_safe_text(job.get("uses")), patterns) and (
        _mapping_reads_raw_event(job.get("with")) or _mapping_reads_raw_event(job.get("secrets"))
    ):
        return True
    return any(
        isinstance(s, dict) and _step_reads_raw_event(s, patterns, vetted_validators) for s in (job.get("steps") or [])
    )


def _job_has_agent_before_fw(
    job: dict[str, Any], patterns: tuple[str, ...], vetted_validators: tuple[str, ...]
) -> bool:
    seen_fw = False
    for step in job.get("steps") or []:
        if not isinstance(step, dict):
            continue
        if _is_inline_firewall_step(step, vetted_validators):
            seen_fw = True
        elif not seen_fw and (_matches_agent(_safe_text(step.get("uses")), patterns) or _is_cli_agent_run(step)):
            return True
    return False


def _if_mentions_need(if_expr: Any, job_id: str) -> bool:
    if not isinstance(if_expr, str):
        return False
    low = if_expr.lower()
    jid = job_id.lower()
    return (
        f"needs.{jid}.outputs.decision" in low
        or f"needs['{jid}'].outputs.decision" in low
        or f'needs["{jid}"].outputs.decision' in low
    )


def _upstream_mixed_gates(
    name: str,
    job: dict[str, Any],
    has_fw: bool,
    mixed_map: dict[str, dict[str, Any]],
    patterns: tuple[str, ...],
    vetted_validators: tuple[str, ...],
) -> list[str]:
    needs = _needs_list(job)
    agent_first = has_fw and _job_has_agent_before_fw(job, patterns, vetted_validators)
    return [
        m
        for m in mixed_map
        if m != name and m in needs and (not has_fw or agent_first or _if_mentions_need(job.get("if"), m))
    ]


def _audit_cross_job_decision_gates(
    wf_name: str,
    doc: dict[str, Any],
    jobs: dict[str, Any],
    patterns: tuple[str, ...],
    vetted_validators: tuple[str, ...],
    skip_jobs: set[str],
) -> list[Finding]:
    """FR-2 split topology: each model job must need: and gate on its own upstream firewall gate job."""
    gate_jobs, agent_jobs = _classify_gate_and_agent_jobs(jobs, patterns, vetted_validators, skip_jobs)
    if not agent_jobs:
        return []
    findings: list[Finding] = []

    def flag(job_name: str, message: str) -> None:
        findings.append(Finding(wf_name, job_name, "missing-decision-gate", "error", message))

    gate_names_list = [g for g, _ in gate_jobs]
    gate_map = dict(gate_jobs)
    mixed_map = {name: job for name, job, has_fw in agent_jobs if has_fw}
    per_job_gates: dict[str, list[str]] = {}
    used_sources: set[str] = set()
    for name, job, has_fw in agent_jobs:
        needs = _needs_list(job)
        ded_gates = [g for g in gate_names_list if g in needs]
        mix_gates = _upstream_mixed_gates(name, job, has_fw, mixed_map, patterns, vetted_validators)
        mine = ded_gates + mix_gates
        per_job_gates[name] = mine
        used_sources.update(mine)
    for src_name in sorted(used_sources):
        src_job = gate_map[src_name] if src_name in gate_map else mixed_map[src_name]
        if not _gate_publishes_firewall_decision(src_job, vetted_validators):
            flag(src_name, "Gate job outputs.decision must be ${{ steps.<firewall_step_id>.outputs.decision }}")
    for name, job, has_fw in agent_jobs:
        my_gates = per_job_gates[name]
        if not my_gates and gate_jobs and not has_fw:
            flag(name, "Model job must list its firewall gate job in needs: and gate 'if:' on its decision output")
        for gate in my_gates:
            if not _if_gates_decision(job.get("if"), gate, "needs"):
                flag(name, f"Model job must gate 'if:' on needs.{gate}.outputs.decision")
        if my_gates and _agent_step_reads_raw_event(doc, job, patterns, vetted_validators):
            flag(name, "Model job behind a firewall gate must consume the sanitized artifact, not the raw event")
    return findings


def _upstream_gated(
    job_name: str,
    jobs: dict[str, Any],
    patterns: tuple[str, ...],
    vetted_validators: tuple[str, ...],
    skip_jobs: set[str],
) -> bool:
    gate_jobs, agent_jobs = _classify_gate_and_agent_jobs(jobs, patterns, vetted_validators, skip_jobs)
    gate_map = {**dict(gate_jobs), **{n: j for n, j, hf in agent_jobs if hf and n != str(job_name)}}
    job = next((v for k, v in jobs.items() if str(k) == str(job_name) and isinstance(v, dict)), None)
    if job is None:
        return False
    mine = [g for g in gate_map if g in _needs_list(job)]
    return bool(mine) and all(
        _if_gates_decision(job.get("if"), g, "needs")
        and _gate_publishes_firewall_decision(gate_map[g], vetted_validators)
        for g in mine
    )


def _audit_step_fr3(
    wf_name: str,
    job_name: str,
    step: dict[str, Any],
    triggers: set[str],
    perms: dict[str, str],
    has_untrusted: bool,
    u_caches: list[tuple[str, str, str]],
    r_caches: list[tuple[str, str, str]],
    tainted_vars: set[str] | None = None,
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
    uses_low = _safe_text(step.get("uses")).lower()
    if (triggers & HEAD_CHECKOUT_TRIGGERS) and _audit_checkout_ref(
        step_with, run_cmd, uses_low, triggers, tainted_vars or set()
    ):
        findings.append(
            Finding(wf_name, job_name, "prt-head-checkout", "error", "Untrusted trigger checks out PR head ref")
        )
    is_rel = (
        bool(RELEASE_JOB_RE.search(job_name))
        or "__default__" in perms
        or any(perms.get(sc) == "write" for sc in ("packages", "contents", "id-token", "pages"))
    )
    if uses_low.startswith("actions/cache"):
        if isinstance(step_with.get("key"), str):
            _record_cache_entry(wf_name, job_name, step_with["key"], is_rel, has_untrusted, u_caches, r_caches)
        restore_raw = step_with.get("restore-keys")
        restore_lines = (
            restore_raw.splitlines()
            if isinstance(restore_raw, str)
            else ([_safe_text(x) for x in restore_raw] if isinstance(restore_raw, list) else [])
        )
        for line in restore_lines:
            _record_cache_entry(wf_name, job_name, line, is_rel, has_untrusted, u_caches, r_caches)
    elif uses_low.startswith(("actions/setup-node", "actions/setup-python")):
        cache_name = _safe_text(step_with.get("cache")).strip()
        if cache_name:
            tool_name = uses_low.split("@", 1)[0].split("/", 1)[-1]
            _record_cache_entry(
                wf_name, job_name, f"{tool_name}:{cache_name}", is_rel, has_untrusted, u_caches, r_caches
            )
    return findings


def _audit_gate_job_privileges(
    wf_name: str, job_name: str, perms: dict[str, str], secret_hits: list[str]
) -> list[Finding]:
    """FR-2: a dedicated firewall gate job must hold explicit read-only permissions and no privileged secrets."""
    findings: list[Finding] = []
    writes = sorted(k for k, v in perms.items() if v == "write")
    if writes:
        msg, details = f"Firewall gate job write scope(s): {', '.join(writes)}", tuple(writes)
    elif "__default__" in perms:
        msg, details = "Firewall gate job has invalid or omitted permissions block", (perms["__default__"],)
    else:
        msg, details = "", ()
    if msg:
        findings.append(Finding(wf_name, job_name, "agent-write-permission", "error", msg, details=details))
    if secret_hits:
        findings.append(
            Finding(
                wf_name,
                job_name,
                "agent-write-secret",
                "error",
                f"Firewall gate job privileged secret(s): {', '.join(secret_hits)}",
                details=tuple(secret_hits),
            )
        )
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
            if (u_wf, u_job) == (r_wf, r_job):
                continue
            matches = (u_pre == "" or r_pre == "") or u_pre.startswith(r_pre) or r_pre.startswith(u_pre)
            if matches:
                label = r_pre or "<empty-prefix>"
                key = (u_wf, u_job, r_wf, r_job, label)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(
                    Finding(
                        r_wf,
                        r_job,
                        "shared-untrusted-cache",
                        "error",
                        f"Shared cache prefix '{label}' ({u_wf}:{u_job} -> {r_wf}:{r_job})",
                    )
                )
    return findings


def _collect_tainted_env_vars(doc: dict[str, Any], job_doc: dict[str, Any]) -> set[str]:
    tainted: set[str] = set()
    head_markers = (
        "github.event.pull_request.head",
        "github.event.pull_request.merge_commit_sha",
        "github.head_ref",
        "github.event.workflow_run.head_sha",
        "github.event.workflow_run.head_branch",
        "refs/pull/",
    )
    for mapping in (doc.get("env"), job_doc.get("env")):
        if isinstance(mapping, dict):
            for k, v in mapping.items():
                norm = _normalize_context_access(_safe_text(v))
                if any(m in norm for m in head_markers):
                    tainted.add(str(k).lower())
    return tainted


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
    findings.extend(_audit_cross_job_decision_gates(wf_name, doc, jobs, patterns, vetted_validators, bad_jobs))
    gate_names = {g for g, _ in _classify_gate_and_agent_jobs(jobs, patterns, vetted_validators, bad_jobs)[0]}
    for job_name, job_doc in jobs.items():
        job_key = str(job_name)
        if not isinstance(job_doc, dict) or job_key in bad_jobs:
            continue
        perms = compute_effective_permissions(doc, job_doc)
        secret_hits = _has_sensitive_secret(doc, job_doc)
        steps = [s for s in (job_doc.get("steps") or []) if isinstance(s, dict)]
        agent_steps = [s for s in steps if _matches_agent(_safe_text(s.get("uses")), patterns) or _is_cli_agent_run(s)]
        if _matches_agent(_safe_text(job_doc.get("uses")), patterns) or agent_steps:
            findings.extend(
                _audit_job_agent(
                    wf_name, doc, job_key, job_doc, perms, secret_hits, agent_steps, jobs, vetted_validators
                )
            )
        if job_key in gate_names:
            findings.extend(_audit_gate_job_privileges(wf_name, job_key, perms, secret_hits))
        findings.extend(
            _audit_inline_decision_gates(
                wf_name,
                job_key,
                steps,
                patterns,
                vetted_validators,
                _upstream_gated(job_key, jobs, patterns, vetted_validators, bad_jobs),
            )
        )
        job_tainted = _collect_tainted_env_vars(doc, job_doc)
        for step in steps:
            step_env = step.get("env")
            step_tainted = (
                job_tainted | _collect_tainted_env_vars({}, {"env": step_env})
                if isinstance(step_env, dict)
                else job_tainted
            )
            findings.extend(
                _audit_step_fr3(
                    wf_name, job_key, step, triggers, perms, has_untrusted, u_caches, r_caches, step_tainted
                )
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
