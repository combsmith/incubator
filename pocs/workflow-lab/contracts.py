"""Contract IR, caller invocation extraction, manifest loading, and call-graph resolution (FR-2..FR-4)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from parser import MAX_FILE_BYTES, Diagnostic, ParsedWorkflow, parse_workflow_file, safe_load_yaml

MAX_WORKFLOW_CALL_DEPTH = 10

PERM_RANK: dict[str, int] = {"none": 0, "read": 1, "write": 2}

_REMOTE_USES_RE = re.compile(
    r"^(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)/(?P<path>[^@\s]+?\.(?:yml|yaml))@(?P<ref>[^\s]+)$"
)
_LOCAL_USES_RE = re.compile(r"^\./(?P<path>[^@\s]+?\.(?:yml|yaml))$")
_BRACKET_STR_RE = re.compile(r"\[\s*'([A-Za-z_][A-Za-z0-9_-]*)'\s*\]")
_JOBS_CTX_RE = re.compile(r"(?<![.\w-])jobs(?![\w-])")
# After `normalize_expr`, a literal key that is not an identifier is left as `['']`; no job or output can have that name.
_JOBS_BAD_KEY_RE = re.compile(r"(?<![.\w-])jobs(?:\.[A-Za-z0-9_*-]+)*\s*\[\s*''\s*\]")
_DANGLING_DOT_RE = re.compile(r"\.(?![A-Za-z0-9_*])")
_JOB_REF_RE = re.compile(
    r"(?<![.\w-])jobs\.([A-Za-z_][A-Za-z0-9_-]*)(?:\.([A-Za-z_][A-Za-z0-9_-]*)(?:\.([A-Za-z_][A-Za-z0-9_-]*))?)?"
)
_PURE_EXPR_RE = re.compile(r"^\$\{\{(.*)\}\}$", re.DOTALL)
_QUOTED_STR_RE = re.compile(r"'(?:[^']|'')*'")
_NUM_LIT_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_STR_LIT_RE = re.compile(r"^'(?:[^']|'')*'$")


class ConfigError(Exception):
    """Raised on invalid manifest, policy, or CLI input paths (exit code 1)."""


@dataclass
class InputSpec:
    name: str
    type: str
    required: bool
    has_default: bool
    default: Any = None
    description: str = ""
    line: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "default": self.default,
            "description": self.description,
            "has_default": self.has_default,
            "line": self.line,
            "name": self.name,
            "required": self.required,
            "type": self.type,
        }


@dataclass
class OutputSpec:
    name: str
    value: str
    valid_ref: bool
    description: str = ""
    line: int = 1
    # (job_id, output) pairs served by a nested reusable call; checked once the workspace is resolved.
    nested_refs: list[tuple[str, str]] = field(default_factory=list)
    no_job_ref: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "line": self.line,
            "name": self.name,
            "valid_ref": self.valid_ref,
            "value": self.value,
        }


@dataclass
class SecretSpec:
    name: str
    required: bool
    description: str = ""
    line: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "line": self.line,
            "name": self.name,
            "required": self.required,
        }


@dataclass
class NestedCallEdge:
    job_id: str
    uses: str
    target_id: str | None
    line: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "line": self.line,
            "target_id": self.target_id,
            "uses": self.uses,
        }


@dataclass
class CalleeContract:
    id: str
    repo: str
    path: str
    name: str
    inputs: dict[str, InputSpec] = field(default_factory=dict)
    outputs: dict[str, OutputSpec] = field(default_factory=dict)
    secrets: dict[str, SecretSpec] = field(default_factory=dict)
    permissions: dict[str, str] = field(default_factory=dict)
    transitive_permissions: dict[str, str] = field(default_factory=dict)
    top_level_permissions: dict[str, str] | None = None
    runs_on: list[str] = field(default_factory=list)
    nested_calls: list[NestedCallEdge] = field(default_factory=list)
    channel: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "id": self.id,
            "inputs": {k: self.inputs[k].to_dict() for k in sorted(self.inputs)},
            "name": self.name,
            "nested_calls": [e.to_dict() for e in sorted(self.nested_calls, key=lambda x: (x.line, x.job_id))],
            "outputs": {k: self.outputs[k].to_dict() for k in sorted(self.outputs)},
            "path": self.path,
            "permissions": dict(sorted(self.permissions.items())),
            "repo": self.repo,
            "runs_on": sorted(self.runs_on),
            "secrets": {k: self.secrets[k].to_dict() for k in sorted(self.secrets)},
            "top_level_permissions": (
                dict(sorted(self.top_level_permissions.items())) if self.top_level_permissions is not None else None
            ),
            "transitive_permissions": dict(sorted(self.transitive_permissions.items())),
        }


@dataclass
class ParsedUses:
    kind: Literal["local", "remote"]
    owner: str
    repo_name: str
    path: str
    ref: str

    @property
    def canonical_id(self) -> str:
        if self.kind == "remote":
            return f"{self.owner}/{self.repo_name}/{self.path}"
        return self.path


@dataclass
class ArgValue:
    raw: Any
    inferred_type: str
    line: int


@dataclass
class CallerInvocation:
    repo: str
    file: str
    job_id: str
    uses: str
    parsed_uses: ParsedUses | None
    with_args: dict[str, ArgValue]
    secrets_mode: Literal["none", "inherit", "explicit"]
    secrets_map: dict[str, tuple[Any, int]]
    effective_permissions: dict[str, str] | None
    top_level_permissions: dict[str, str] | None
    job_permissions: dict[str, str] | None
    triggers: list[str]
    if_cond: str | None
    run_name: str | None
    line: int

    def resolve_target_id(self) -> str | None:
        if self.parsed_uses is None:
            return None
        if self.parsed_uses.kind == "remote":
            return self.parsed_uses.canonical_id
        if self.repo:
            return f"{self.repo}/{self.parsed_uses.path}"
        return self.parsed_uses.path


@dataclass
class Workspace:
    """Loaded workflows, contracts, caller invocations, and parse diagnostics."""

    repos: dict[str, Path]
    workflows: list[ParsedWorkflow] = field(default_factory=list)
    callees: dict[str, CalleeContract] = field(default_factory=dict)
    callers: list[CallerInvocation] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    has_manifest: bool = False


def canonical_callee_id(repo: str, path: str) -> str:
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return f"{repo}/{norm}" if repo else norm


def parse_uses(uses: str) -> ParsedUses | None:
    """Parse a job-level `uses:` reference into local or remote form."""
    if not isinstance(uses, str):
        return None
    stripped = uses.strip()
    if stripped.startswith("./") or stripped.startswith("../"):
        m_local = _LOCAL_USES_RE.match(stripped)
        if not m_local:
            return None
        rel = m_local.group("path")
        if any(seg in {"", ".", ".."} for seg in rel.split("/")):
            return None
        return ParsedUses(kind="local", owner="", repo_name="", path=rel, ref="")
    m_remote = _REMOTE_USES_RE.match(stripped)
    if m_remote:
        owner = m_remote.group("owner")
        repo_name = m_remote.group("repo")
        rel = m_remote.group("path")
        if owner in {".", ".."} or repo_name in {".", ".."} or any(seg in {"", ".", ".."} for seg in rel.split("/")):
            return None
        return ParsedUses(
            kind="remote",
            owner=owner,
            repo_name=repo_name,
            path=rel,
            ref=m_remote.group("ref"),
        )
    return None


def extract_triggers(data: dict[str, Any]) -> list[str]:
    """Return sorted unique trigger event names from top-level `on:`."""
    raw_on = data.get("on")
    if isinstance(raw_on, str):
        return [raw_on]
    if isinstance(raw_on, list):
        return sorted({str(item) for item in raw_on})
    if isinstance(raw_on, dict):
        return sorted(str(k) for k in raw_on)
    return []


def read_bounded_text(path: Path) -> str:
    """Read UTF-8 text enforcing `MAX_FILE_BYTES`, converting OS/decode errors to `ConfigError`."""
    if "\x00" in str(path):
        raise ConfigError(f"Invalid path containing NUL byte: {path!r}")
    try:
        resolved = path.resolve()
        size = resolved.stat().st_size
        if size > MAX_FILE_BYTES:
            raise ConfigError(f"File exceeds maximum size cap ({size} > {MAX_FILE_BYTES} bytes): {resolved}")
        return resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ConfigError(f"Unable to read '{path}': {exc}") from exc


def normalize_permissions(raw: Any) -> dict[str, str]:
    """Normalize an explicit GitHub Actions `permissions:` value (YAML `None` -> `{}`)."""
    if raw is None:
        return {}
    if isinstance(raw, str):
        if raw == "read-all":
            return {"__all__": "read"}
        if raw == "write-all":
            return {"__all__": "write"}
        return {}
    if isinstance(raw, dict):
        out: dict[str, str] = {}
        for k, v in raw.items():
            level = str(v).lower()
            if level in PERM_RANK:
                out[str(k)] = level
        return out
    return {}


def perm_union(a: dict[str, str], b: dict[str, str]) -> dict[str, str]:
    """Compute scope-wise maximum of two permission maps, dropping `none`."""
    merged: dict[str, str] = {}
    for src in (a, b):
        for scope, level in src.items():
            rank = PERM_RANK.get(level, 0)
            if rank <= 0:
                continue
            if rank > PERM_RANK.get(merged.get(scope, "none"), 0):
                merged[scope] = level
    return merged


def perm_missing(caller_perms: dict[str, str], required_perms: dict[str, str]) -> list[tuple[str, str, str]]:
    """Return `(scope, required, actual)` tuples where caller falls short."""
    wildcard = PERM_RANK.get(caller_perms.get("__all__", "none"), 0)
    missing: list[tuple[str, str, str]] = []
    for scope, req in sorted(required_perms.items()):
        req_rank = PERM_RANK.get(req, 0)
        if req_rank <= 0:
            continue
        if scope == "__all__":
            actual_rank = wildcard
            actual = caller_perms.get("__all__", "none")
        else:
            actual = caller_perms.get(scope, caller_perms.get("__all__", "none"))
            actual_rank = max(PERM_RANK.get(caller_perms.get(scope, "none"), 0), wildcard)
        if actual_rank < req_rank:
            missing.append((scope, req, actual))
    return missing


def infer_arg_type(raw: Any) -> str:
    """Infer literal GitHub Actions input type, widening dynamic expressions safely."""
    if isinstance(raw, bool):
        return "boolean"
    if isinstance(raw, (int, float)):
        return "number"
    if raw is None:
        return "null"
    if isinstance(raw, str):
        if "${{" not in raw:
            return "string"
        m = _PURE_EXPR_RE.match(raw.strip())
        if not m:
            return "string"
        expr = m.group(1).strip()
        stripped_expr = _QUOTED_STR_RE.sub("''", expr)
        if "}}" in stripped_expr or "${{" in stripped_expr:
            return "string"
        if expr.lower() in {"true", "false"}:
            return "boolean"
        if _NUM_LIT_RE.match(expr):
            return "number"
        if _STR_LIT_RE.match(expr):
            return "string"
        return "dynamic"
    return "dynamic"


def _collect_runs_on(jobs: dict[str, Any]) -> list[str]:
    labels: set[str] = set()
    for job_def in jobs.values():
        if not isinstance(job_def, dict):
            continue
        runs_on = job_def.get("runs-on")
        if isinstance(runs_on, str) and "${{" not in runs_on:
            labels.add(runs_on)
        elif isinstance(runs_on, list):
            for item in runs_on:
                if isinstance(item, str) and "${{" not in item:
                    labels.add(item)
    return sorted(labels)


def iter_expr_spans(text: str) -> list[str]:
    """Extract `${{ ... }}` expression interiors without terminating on `}}` inside single-quoted literals."""
    spans: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        start = text.find("${{", i)
        if start == -1:
            break
        j = start + 3
        in_quote = False
        closed = False
        while j < n:
            ch = text[j]
            if in_quote:
                if ch == "'":
                    if j + 1 < n and text[j + 1] == "'":
                        j += 2
                        continue
                    in_quote = False
            elif ch == "'":
                in_quote = True
            elif ch == "}" and j + 1 < n and text[j + 1] == "}":
                spans.append(text[start + 3 : j])
                i = j + 2
                closed = True
                break
            j += 1
        if not closed:
            break
    return spans


def _strip_quoted(expr: str) -> str:
    return _QUOTED_STR_RE.sub("''", expr)


def normalize_expr(expr: str) -> str:
    """Normalize bracket string-key lookups (`['prop']` -> `.prop`) before stripping string literals."""
    return _strip_quoted(_BRACKET_STR_RE.sub(r".\1", expr))


def _job_ref_is_valid(ref: tuple[str, str, str], jobs: dict[str, Any], nested: list[tuple[str, str]]) -> bool:
    """Check one `jobs.<job>[.<prop>[.<output>]]` reference, recording outputs owned by a nested callee."""
    job_id, prop, out_name = ref
    job = jobs.get(job_id)
    if not isinstance(job, dict) or prop not in {"", "outputs", "result"}:
        return False
    if prop != "outputs" or not out_name:
        return True
    job_outputs = job.get("outputs")
    if isinstance(job_outputs, dict) and out_name in job_outputs:
        return True
    if "uses" in job:
        # Provisional until workspace check verifies `out_name` on nested callee.
        nested.append((job_id, out_name))
        return True
    return False


def _resolve_output_value(value: str, jobs: dict[str, Any]) -> tuple[bool, list[tuple[str, str]], bool]:
    """Resolve every `jobs.*` reference in an output value to `(valid, nested_refs, no_job_ref)`."""
    spans = iter_expr_spans(value)
    if not value.strip() or value.count("${{") > sum(s.count("${{") + 1 for s in spans):
        return False, [], False  # missing value or unterminated expression
    # Whitespace around `.` is legal between expression tokens; drop it so references match whole.
    exprs = [".".join(part.strip() for part in normalize_expr(s).split(".")) for s in spans]
    if any(_DANGLING_DOT_RE.search(e) or _JOBS_BAD_KEY_RE.search(e) for e in exprs):
        return False, [], False  # malformed access such as `jobs.build.` or `jobs.build.outputs['a.b']`
    if not any(_JOBS_CTX_RE.search(e) for e in exprs):
        return False, [], True
    nested: list[tuple[str, str]] = []
    refs = [m.groups(default="") for e in exprs for m in _JOB_REF_RE.finditer(e)]
    valid = all(_job_ref_is_valid((r[0], r[1], r[2]), jobs, nested) for r in refs)
    return valid, nested, False


def nested_output_refs_resolve(
    out_spec: OutputSpec, edges_by_job: dict[str, NestedCallEdge], callees: dict[str, CalleeContract]
) -> bool:
    """False when a resolved nested callee does not declare an output that `out_spec` reads from it."""
    for job_id, out_name in out_spec.nested_refs:
        edge = edges_by_job.get(job_id)
        nested = callees.get(edge.target_id) if (edge and edge.target_id) else None
        if nested is not None and out_name not in nested.outputs:
            return False
    return True


def extract_callee_contract(parsed: ParsedWorkflow) -> CalleeContract | None:
    """Extract `CalleeContract` from a workflow declaring `on.workflow_call` (FR-2)."""
    data = parsed.data
    if not isinstance(data, dict):
        return None
    raw_on = data.get("on")
    wc: Any = None
    if isinstance(raw_on, str) and raw_on == "workflow_call":
        wc = {}
    elif isinstance(raw_on, list) and "workflow_call" in raw_on:
        wc = {}
    elif isinstance(raw_on, dict) and "workflow_call" in raw_on:
        wc = raw_on.get("workflow_call") or {}
    if wc is None or not isinstance(wc, dict):
        return None

    raw_jobs = data.get("jobs")
    jobs: dict[str, Any] = raw_jobs if isinstance(raw_jobs, dict) else {}
    top_perms = normalize_permissions(data.get("permissions")) if "permissions" in data else None

    inputs: dict[str, InputSpec] = {}
    raw_inputs = wc.get("inputs")
    if isinstance(raw_inputs, dict):
        for name, spec in raw_inputs.items():
            key = str(name)
            line = parsed.line_of("on", "workflow_call", "inputs", key, default=1)
            if not isinstance(spec, dict):
                inputs[key] = InputSpec(name=key, type="unknown", required=False, has_default=False, line=line)
                continue
            raw_type = str(spec.get("type", "unknown")).lower()
            if raw_type not in {"string", "boolean", "number"}:
                raw_type = "unknown"
            has_default = "default" in spec
            inputs[key] = InputSpec(
                name=key,
                type=raw_type,
                required=bool(spec.get("required", False)),
                has_default=has_default,
                default=spec.get("default") if has_default else None,
                description=str(spec.get("description", "")),
                line=line,
            )

    outputs: dict[str, OutputSpec] = {}
    raw_outputs = wc.get("outputs")
    if isinstance(raw_outputs, dict):
        for name, spec in raw_outputs.items():
            key = str(name)
            line = parsed.line_of("on", "workflow_call", "outputs", key, default=1)
            raw_value = spec.get("value") if isinstance(spec, dict) else None
            value = "" if raw_value is None else str(raw_value)
            valid, nested_refs, no_job_ref = _resolve_output_value(value, jobs)
            outputs[key] = OutputSpec(
                name=key,
                value=value,
                valid_ref=valid,
                description=str(spec.get("description", "")) if isinstance(spec, dict) else "",
                line=line,
                nested_refs=nested_refs,
                no_job_ref=no_job_ref,
            )

    secrets: dict[str, SecretSpec] = {}
    raw_secrets = wc.get("secrets")
    if isinstance(raw_secrets, dict):
        for name, spec in raw_secrets.items():
            key = str(name)
            line = parsed.line_of("on", "workflow_call", "secrets", key, default=1)
            req = bool(spec.get("required", False)) if isinstance(spec, dict) else False
            desc = str(spec.get("description", "")) if isinstance(spec, dict) else ""
            secrets[key] = SecretSpec(name=key, required=req, description=desc, line=line)

    direct_perms: dict[str, str] = {}
    nested_calls: list[NestedCallEdge] = []
    for job_id, job_def in sorted(jobs.items()):
        if not isinstance(job_def, dict):
            continue
        job_key = str(job_id)
        if "uses" in job_def and isinstance(job_def["uses"], str):
            parsed_uses = parse_uses(job_def["uses"])
            target_id: str | None = None
            if parsed_uses is not None:
                target_id = (
                    parsed_uses.canonical_id
                    if parsed_uses.kind == "remote"
                    else canonical_callee_id(parsed.repo, parsed_uses.path)
                )
            nested_calls.append(
                NestedCallEdge(
                    job_id=job_key,
                    uses=job_def["uses"].strip(),
                    target_id=target_id,
                    line=parsed.line_of("jobs", job_key, "uses", default=parsed.line_of("jobs", job_key)),
                )
            )
        eff = normalize_permissions(job_def.get("permissions")) if "permissions" in job_def else top_perms
        if eff is not None:
            direct_perms = perm_union(direct_perms, eff)

    cid = canonical_callee_id(parsed.repo, parsed.path)
    return CalleeContract(
        id=cid,
        repo=parsed.repo,
        path=parsed.path,
        name=str(data.get("name", parsed.path)),
        inputs=inputs,
        outputs=outputs,
        secrets=secrets,
        permissions=direct_perms,
        transitive_permissions=dict(direct_perms),
        top_level_permissions=top_perms,
        runs_on=_collect_runs_on(jobs),
        nested_calls=nested_calls,
    )


def extract_caller_invocations(parsed: ParsedWorkflow) -> list[CallerInvocation]:
    """Extract all reusable-workflow caller jobs from a parsed workflow (FR-3)."""
    data = parsed.data
    if not isinstance(data, dict):
        return []
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return []

    triggers = extract_triggers(data)
    top_perms = normalize_permissions(data.get("permissions")) if "permissions" in data else None
    run_name = data.get("run-name") if isinstance(data.get("run-name"), str) else None
    out: list[CallerInvocation] = []

    for job_id, job_def in sorted(jobs.items()):
        if not isinstance(job_def, dict) or "uses" not in job_def:
            continue
        job_key = str(job_id)
        uses_raw = job_def.get("uses")
        uses_str = uses_raw.strip() if isinstance(uses_raw, str) else ""
        job_line = parsed.line_of("jobs", job_key, "uses", default=parsed.line_of("jobs", job_key))
        job_perms = normalize_permissions(job_def.get("permissions")) if "permissions" in job_def else None
        eff_perms = job_perms if job_perms is not None else top_perms

        with_args: dict[str, ArgValue] = {}
        raw_with = job_def.get("with")
        if isinstance(raw_with, dict):
            for k, v in raw_with.items():
                key = str(k)
                with_args[key] = ArgValue(
                    raw=v,
                    inferred_type=infer_arg_type(v),
                    line=parsed.line_of("jobs", job_key, "with", key, default=job_line),
                )

        raw_secrets = job_def.get("secrets")
        secrets_mode: Literal["none", "inherit", "explicit"] = "none"
        secrets_map: dict[str, tuple[Any, int]] = {}
        if raw_secrets == "inherit":
            secrets_mode = "inherit"
        elif isinstance(raw_secrets, dict):
            secrets_mode = "explicit"
            for sk, sv in raw_secrets.items():
                skey = str(sk)
                secrets_map[skey] = (
                    sv,
                    parsed.line_of("jobs", job_key, "secrets", skey, default=job_line),
                )

        if_cond = str(job_def["if"]) if "if" in job_def and job_def["if"] is not None else None
        out.append(
            CallerInvocation(
                repo=parsed.repo,
                file=parsed.path,
                job_id=job_key,
                uses=uses_str,
                parsed_uses=parse_uses(uses_str) if uses_str else None,
                with_args=with_args,
                secrets_mode=secrets_mode,
                secrets_map=secrets_map,
                effective_permissions=eff_perms,
                top_level_permissions=top_perms,
                job_permissions=job_perms,
                triggers=triggers,
                if_cond=if_cond,
                run_name=run_name,
                line=job_line,
            )
        )
    return out


def discover_workflow_files(root: Path) -> list[tuple[Path, str]]:
    """Return sorted `(absolute_path, relative_display_path)` workflow files under `root`."""
    if not root.exists():
        raise ConfigError(f"Path does not exist: {root}")
    if root.is_file():
        return [(root, root.name)]
    resolved_root = root.resolve()
    wf_dir = root / ".github" / "workflows"
    if wf_dir.is_dir():
        search_dir = wf_dir
    elif (root / "workflows").is_dir() and resolved_root.name == ".github":
        search_dir = root / "workflows"
    elif resolved_root.name == "workflows" and resolved_root.parent.name == ".github":
        search_dir = root
    else:
        return []
    if not search_dir.resolve().is_relative_to(resolved_root):
        return []
    files = sorted(
        p
        for p in search_dir.iterdir()
        if p.is_file() and p.suffix in {".yml", ".yaml"} and p.resolve().is_relative_to(resolved_root)
    )
    return [(p, f".github/workflows/{p.name}") for p in files]


def load_manifest(manifest_path: Path) -> dict[str, Path]:
    """Load offline `workflow-lab.yaml` manifest mapping `owner/repo` -> local Path (FR-4)."""
    if not manifest_path.is_file():
        raise ConfigError(f"Manifest file not found: {manifest_path}")
    try:
        data, _, dups = safe_load_yaml(read_bounded_text(manifest_path))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid manifest YAML ({manifest_path}): {exc}") from exc
    if dups:
        raise ConfigError(f"Duplicate key '{dups[0][0]}' in manifest {manifest_path}")
    if not isinstance(data, dict) or not isinstance(data.get("repos"), dict) or not data["repos"]:
        raise ConfigError(f"Manifest {manifest_path} must define a non-empty 'repos:' mapping")

    base_dir = manifest_path.resolve().parent
    resolved: dict[str, Path] = {}
    for repo_name, raw_path in sorted(data["repos"].items()):
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ConfigError(f"Manifest entry for '{repo_name}' must be a non-empty path string")
        target = Path(raw_path)
        if not target.is_absolute():
            if ".." in target.parts:
                raise ConfigError(f"Manifest path for '{repo_name}' must not contain '..': {raw_path}")
            resolved_target = (base_dir / target).resolve()
            if not resolved_target.is_relative_to(base_dir):
                raise ConfigError(f"Manifest path for '{repo_name}' escapes manifest directory via symlink: {raw_path}")
        else:
            resolved_target = target.resolve()
        if not resolved_target.is_dir():
            raise ConfigError(f"Manifest directory for '{repo_name}' does not exist: {resolved_target}")
        resolved[str(repo_name)] = resolved_target
    return resolved


def load_workspace(repos: dict[str, Path], has_manifest: bool = True) -> Workspace:
    """Parse all workflows across `repos` and extract callee contracts + caller invocations."""
    ws = Workspace(repos=dict(sorted(repos.items())), has_manifest=has_manifest)
    for repo_name, repo_path in ws.repos.items():
        for abs_path, rel_path in discover_workflow_files(repo_path):
            parsed = parse_workflow_file(abs_path, path=rel_path, repo=repo_name)
            ws.workflows.append(parsed)
            ws.diagnostics.extend(parsed.diagnostics)
            contract = extract_callee_contract(parsed)
            if contract is not None:
                ws.callees[contract.id] = contract
            ws.callers.extend(extract_caller_invocations(parsed))
    return ws


def resolve_callee_graph(
    callees: dict[str, CalleeContract],
    *,
    ignore_unresolved: bool = False,
    skip_unresolved_owners: frozenset[str] = frozenset(),
) -> list[Diagnostic]:
    """Compute transitive effective permissions and detect cycles, depth > 10, and unresolved edges."""
    diagnostics: list[Diagnostic] = []
    seen_diags: set[tuple[str, str, int, str]] = set()

    def _emit(rule_id: str, message: str, callee: CalleeContract, edge: NestedCallEdge) -> None:
        key = (rule_id, callee.id, edge.line, message)
        if key in seen_diags:
            return
        seen_diags.add(key)
        diagnostics.append(
            Diagnostic(
                rule_id=rule_id,
                severity="error",
                message=message,
                file=callee.path,
                line=edge.line,
                repo=callee.repo,
                job=edge.job_id,
            )
        )

    def _should_skip_unresolved(edge: NestedCallEdge) -> bool:
        if ignore_unresolved:
            return True
        parsed_u = parse_uses(edge.uses)
        if parsed_u is not None and parsed_u.kind == "remote" and parsed_u.owner in skip_unresolved_owners:
            return True
        return False

    def _dfs(cid: str, stack: list[str], depth: int) -> dict[str, str]:
        contract = callees[cid]
        eff = dict(contract.permissions)
        for edge in contract.nested_calls:
            tid = edge.target_id
            if tid is None:
                continue
            if tid not in callees:
                if not _should_skip_unresolved(edge):
                    _emit(
                        "WL016",
                        f"Unresolved nested callee '{edge.uses}' in active snapshot",
                        contract,
                        edge,
                    )
                continue
            if tid in stack:
                cycle = " -> ".join([*stack[stack.index(tid) :], tid])
                _emit(
                    "WL014",
                    f"Cycle detected in nested workflow_call graph: {cycle}",
                    contract,
                    edge,
                )
                continue
            next_depth = depth + 1
            if next_depth > MAX_WORKFLOW_CALL_DEPTH:
                _emit(
                    "WL015",
                    f"Nested workflow_call chain exceeds GitHub Actions limit of {MAX_WORKFLOW_CALL_DEPTH} levels (depth {next_depth} at '{tid}')",
                    contract,
                    edge,
                )
                continue
            child_perms = _dfs(tid, [*stack, tid], next_depth)
            eff = perm_union(eff, child_perms)
        return eff

    for cid in sorted(callees):
        callees[cid].transitive_permissions = _dfs(cid, [cid], 1)

    for cid in sorted(callees):
        contract = callees[cid]
        edges_by_job = {edge.job_id: edge for edge in contract.nested_calls}
        for out_spec in contract.outputs.values():
            if out_spec.valid_ref and not nested_output_refs_resolve(out_spec, edges_by_job, callees):
                out_spec.valid_ref = False

    return diagnostics
