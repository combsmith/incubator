"""Contract verifier, expression-context validators, hygiene rules, and policy loader (FR-5..FR-9, FR-13)."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from contracts import (
    CalleeContract,
    CallerInvocation,
    ConfigError,
    Workspace,
    extract_triggers,
    normalize_permissions,
    perm_missing,
    read_bounded_text,
    resolve_callee_graph,
)
from parser import Diagnostic, ParsedWorkflow, Severity, safe_load_yaml

ALLOWED_INPUTS_TRIGGERS: frozenset[str] = frozenset({"workflow_dispatch", "workflow_call"})

# Verified built-in GitHub webhook events whose `github.event.action` is a fixed enum.
# Intentionally excludes `repository_dispatch` (custom caller-supplied event_type) and
# `workflow_call` (inherits caller event), plus push/schedule/workflow_dispatch.
FIXED_VOCAB_ACTION_EVENTS: frozenset[str] = frozenset(
    {
        "branch_protection_rule",
        "check_run",
        "check_suite",
        "code_scanning_alert",
        "dependabot_alert",
        "deployment",
        "deployment_status",
        "discussion",
        "discussion_comment",
        "fork",
        "installation",
        "installation_repositories",
        "issue_comment",
        "issues",
        "label",
        "member",
        "membership",
        "merge_group",
        "milestone",
        "package",
        "projects_v2",
        "projects_v2_item",
        "pull_request",
        "pull_request_review",
        "pull_request_review_comment",
        "pull_request_target",
        "registry_package",
        "release",
        "repository_ruleset",
        "secret_scanning_alert",
        "sponsorship",
        "star",
        "sub_issues",
        "team",
        "team_add",
        "watch",
        "workflow_job",
        "workflow_run",
    }
)

SAFE_NUMERIC_REFS: frozenset[str] = frozenset(
    {
        "github.event.number",
        "github.event.pull_request.number",
        "github.event.issue.number",
        "github.event.discussion.number",
        "github.run_id",
        "github.run_number",
        "github.run_attempt",
    }
)

_UNTRUSTED_EXACT_REFS: frozenset[str] = frozenset(
    {
        "github.head_ref",
        "github.ref_name",
        "github.ref",
        "github.actor",
        "github.triggering_actor",
    }
)

_BRACKET_STR_RE = re.compile(r"\[\s*'([A-Za-z_][A-Za-z0-9_-]*)'\s*\]")
_QUOTED_STR_RE = re.compile(r"'(?:[^']|'')*'")
_INPUTS_REF_RE = re.compile(r"(?<![.\w-])inputs(?![\w-])")
_CTX_REF_RE = re.compile(
    r"(?<![.\w-])(?:github|inputs|steps|needs|vars|env)(?:\.(?:[A-Za-z_][A-Za-z0-9_-]*|\*)|\[\d+\])+"
)
_BARE_UNTRUSTED_RE = re.compile(r"(?<![.\w-])(?:inputs(?![\w.-])|github\[|github(?![\w.\[-]))")

_ALLOWED_POLICY_KEYS: frozenset[str] = frozenset(
    {
        "ref_pattern",
        "disallow_refs",
        "paired_refs",
        "enterprise_owners",
        "max_timeout_minutes",
        "require_top_level_permissions_empty",
        "ignore_unresolved_callees",
        "skip_unresolved_owners",
        "rule_severity",
        "ignores",
    }
)

DEFAULT_HINT_571_STRING = (
    "Use `needs.prep.outputs.*`, split into event-specific workflows, or — strictly for "
    '`type: string` callee inputs whose non-dispatch fallback is `""` — `github.event.inputs.*` '
    "(deprecated/discouraged in favor of `inputs`)."
)
DEFAULT_HINT_571_NONSTRING = (
    "Use `needs.prep.outputs.*` or split into event-specific workflows. For non-string inputs, "
    'avoid the deprecated event-inputs fallback (`null` coerces to `""`, breaking boolean/number '
    "validation and clobbering non-empty defaults)."
)


@dataclass(frozen=True)
class PairedRefRule:
    input_name: str
    workflows: tuple[str, ...] = ()


@dataclass(frozen=True)
class IgnoreRule:
    file: str
    rule: str
    reason: str


@dataclass(frozen=True)
class Policy:
    ref_pattern: str | None = None
    disallow_refs: frozenset[str] = field(default_factory=frozenset)
    paired_refs: tuple[PairedRefRule, ...] = ()
    enterprise_owners: frozenset[str] = field(default_factory=frozenset)
    max_timeout_minutes: int = 60
    require_top_level_permissions_empty: bool = False
    ignore_unresolved_callees: bool = False
    skip_unresolved_owners: frozenset[str] = field(default_factory=frozenset)
    rule_severity: dict[str, Severity] = field(default_factory=dict)
    ignores: tuple[IgnoreRule, ...] = ()


def _require_str_list(data: dict[str, Any], key: str) -> frozenset[str]:
    if key not in data or data[key] is None:
        return frozenset()
    raw = data[key]
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ConfigError(f"policy.{key} must be a list of strings")
    return frozenset(raw)


def _require_bool(data: dict[str, Any], key: str) -> bool:
    if key not in data or data[key] is None:
        return False
    raw = data[key]
    if not isinstance(raw, bool):
        raise ConfigError(f"policy.{key} must be a boolean")
    return raw


def load_policy(policy_path: Path) -> Policy:
    """Load and validate `.workflow-lab.yml` policy configuration (FR-13)."""
    if not policy_path.is_file():
        raise ConfigError(f"Policy file not found: {policy_path}")
    try:
        data, _, dups = safe_load_yaml(read_bounded_text(policy_path))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid policy YAML ({policy_path}): {exc}") from exc
    if dups:
        raise ConfigError(f"Duplicate key '{dups[0][0]}' in policy {policy_path}")
    if data is None:
        return Policy()
    if not isinstance(data, dict):
        raise ConfigError(f"Policy {policy_path} must be a YAML mapping")

    unknown = sorted(set(map(str, data.keys())) - _ALLOWED_POLICY_KEYS)
    if unknown:
        raise ConfigError(f"Unknown key(s) in policy {policy_path}: {', '.join(unknown)}")

    ref_pattern = data.get("ref_pattern")
    if ref_pattern is not None:
        if not isinstance(ref_pattern, str):
            raise ConfigError("policy.ref_pattern must be a regex string")
        try:
            re.compile(ref_pattern)
        except re.error as exc:
            raise ConfigError(f"Invalid policy.ref_pattern regex: {exc}") from exc

    disallow = _require_str_list(data, "disallow_refs")
    ent_owners = _require_str_list(data, "enterprise_owners")
    skip_owners = _require_str_list(data, "skip_unresolved_owners")

    raw_paired = data.get("paired_refs")
    if raw_paired is not None and not isinstance(raw_paired, list):
        raise ConfigError("policy.paired_refs must be a list")
    paired: list[PairedRefRule] = []
    for item in raw_paired or []:
        if not isinstance(item, dict) or not isinstance(item.get("input"), str) or not item["input"].strip():
            raise ConfigError("Each policy.paired_refs entry must define a non-empty 'input' string")
        raw_wfs = item.get("workflows")
        if raw_wfs is not None and (not isinstance(raw_wfs, list) or not all(isinstance(w, str) for w in raw_wfs)):
            raise ConfigError("policy.paired_refs[].workflows must be a list of strings")
        paired.append(PairedRefRule(input_name=item["input"].strip(), workflows=tuple(raw_wfs or [])))

    raw_max = data.get("max_timeout_minutes", 60)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int) or raw_max <= 0:
        raise ConfigError("policy.max_timeout_minutes must be a positive integer")

    raw_sev = data.get("rule_severity")
    if raw_sev is not None and not isinstance(raw_sev, dict):
        raise ConfigError("policy.rule_severity must be a mapping")
    rule_sev: dict[str, Severity] = {}
    for rk, rv in (raw_sev or {}).items():
        if rv not in ("error", "warning"):
            raise ConfigError(f"Invalid severity '{rv}' for rule '{rk}' (expected 'error' or 'warning')")
        rule_sev[str(rk)] = rv

    raw_ignores = data.get("ignores")
    if raw_ignores is not None and not isinstance(raw_ignores, list):
        raise ConfigError("policy.ignores must be a list")
    ignores: list[IgnoreRule] = []
    for idx, ig in enumerate(raw_ignores or []):
        if not isinstance(ig, dict):
            raise ConfigError(f"policy.ignores[{idx}] must be a mapping")
        f_pat = ig.get("file")
        r_id = ig.get("rule")
        reason = ig.get("reason")
        if not isinstance(f_pat, str) or not f_pat.strip():
            raise ConfigError(f"policy.ignores[{idx}] must include a non-empty 'file'")
        if not isinstance(r_id, str) or not r_id.strip():
            raise ConfigError(f"policy.ignores[{idx}] must include a non-empty 'rule'")
        if not isinstance(reason, str) or not reason.strip():
            raise ConfigError(f"policy.ignores[{idx}] must include a non-empty 'reason' (blind ignores are rejected)")
        ignores.append(IgnoreRule(file=f_pat.strip(), rule=r_id.strip(), reason=reason.strip()))

    return Policy(
        ref_pattern=ref_pattern,
        disallow_refs=disallow,
        paired_refs=tuple(paired),
        enterprise_owners=ent_owners,
        max_timeout_minutes=raw_max,
        require_top_level_permissions_empty=_require_bool(data, "require_top_level_permissions_empty"),
        ignore_unresolved_callees=_require_bool(data, "ignore_unresolved_callees"),
        skip_unresolved_owners=skip_owners,
        rule_severity=rule_sev,
        ignores=tuple(ignores),
    )


def _iter_expr_spans(text: str) -> list[str]:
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


def _normalize_expr(expr: str) -> str:
    """Normalize bracket string-key lookups (`['prop']` -> `.prop`) before stripping string literals."""
    return _strip_quoted(_BRACKET_STR_RE.sub(r".\1", expr))


def _contains_inputs_context(val: Any) -> bool:
    if isinstance(val, str):
        for span in _iter_expr_spans(val):
            if _INPUTS_REF_RE.search(_normalize_expr(span)):
                return True
        return False
    if isinstance(val, list):
        return any(_contains_inputs_context(item) for item in val)
    if isinstance(val, dict):
        return any(_contains_inputs_context(v) for v in val.values())
    return False


def _owner_of_repo(repo: str) -> str:
    return repo.split("/", 1)[0] if "/" in repo else ""


def _check_callee_contract(contract: CalleeContract, ws: Workspace, out: list[Diagnostic]) -> None:
    edges_by_job = {edge.job_id: edge for edge in contract.nested_calls}
    for out_spec in contract.outputs.values():
        valid = out_spec.valid_ref
        if valid and out_spec.ref_job:
            edge = edges_by_job.get(out_spec.ref_job)
            nested_callee = ws.callees.get(edge.target_id) if (edge and edge.target_id) else None
            if nested_callee is not None and out_spec.ref_out not in nested_callee.outputs:
                valid = False
        if not valid:
            out.append(
                Diagnostic(
                    rule_id="WL004",
                    severity="error",
                    message=(f"Output '{out_spec.name}' references invalid job output '{out_spec.value}'"),
                    file=contract.path,
                    line=out_spec.line,
                    repo=contract.repo,
                    hint="Reference an existing `jobs.<job_id>.outputs.<key>` declared in this workflow.",
                )
            )
    for inp in contract.inputs.values():
        if inp.required and inp.has_default:
            out.append(
                Diagnostic(
                    rule_id="WL025",
                    severity="warning",
                    message=(
                        f"Input '{inp.name}' sets 'default:' alongside 'required: true' (dead default — "
                        "callers must still pass this input)"
                    ),
                    file=contract.path,
                    line=inp.line,
                    repo=contract.repo,
                    hint="Remove the dead `default:` or change `required:` to `false`.",
                )
            )


def _check_workflow_hygiene(parsed: ParsedWorkflow, policy: Policy, out: list[Diagnostic]) -> None:
    data = parsed.data
    if not isinstance(data, dict):
        return
    triggers = extract_triggers(data)
    has_non_input_trigger = any(t not in ALLOWED_INPUTS_TRIGGERS for t in triggers)
    action_is_fixed_vocab = bool(triggers) and all(t in FIXED_VOCAB_ACTION_EVENTS for t in triggers)

    if policy.require_top_level_permissions_empty:
        top_perms = normalize_permissions(data.get("permissions")) if "permissions" in data else None
        if top_perms is None or top_perms != {}:
            out.append(
                Diagnostic(
                    rule_id="WL026",
                    severity="error",
                    message="Top-level 'permissions:' must be '{}' under active policy",
                    file=parsed.path,
                    line=parsed.line_of("permissions", default=1),
                    repo=parsed.repo,
                )
            )

    run_name = data.get("run-name")
    if has_non_input_trigger and isinstance(run_name, str) and _contains_inputs_context(run_name):
        out.append(
            Diagnostic(
                rule_id="WL023",
                severity="error",
                message=(
                    "Top-level 'run-name:' references '${{ inputs.* }}' on a workflow triggered outside "
                    "{workflow_dispatch, workflow_call} (#571 class)"
                ),
                file=parsed.path,
                line=parsed.line_of("run-name", default=1),
                repo=parsed.repo,
                hint=DEFAULT_HINT_571_STRING,
            )
        )

    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        return
    for job_id, job_def in sorted(jobs.items()):
        if not isinstance(job_def, dict) or "uses" in job_def:
            continue
        job_key = str(job_id)
        job_line = parsed.line_of("jobs", job_key, default=1)
        if "timeout-minutes" not in job_def:
            out.append(
                Diagnostic(
                    rule_id="WL022",
                    severity="warning",
                    message=f"Job '{job_key}' is missing 'timeout-minutes'",
                    file=parsed.path,
                    line=job_line,
                    repo=parsed.repo,
                    job=job_key,
                    hint=f"Add a bounded `timeout-minutes` (<= {policy.max_timeout_minutes}).",
                )
            )
        else:
            tm = job_def.get("timeout-minutes")
            if isinstance(tm, str) and _iter_expr_spans(tm):
                pass
            elif isinstance(tm, bool) or not isinstance(tm, int) or tm <= 0 or tm > policy.max_timeout_minutes:
                out.append(
                    Diagnostic(
                        rule_id="WL022",
                        severity="warning",
                        message=(
                            f"Job '{job_key}' timeout-minutes '{tm}' exceeds ceiling "
                            f"({policy.max_timeout_minutes}) or is invalid"
                        ),
                        file=parsed.path,
                        line=parsed.line_of("jobs", job_key, "timeout-minutes", default=job_line),
                        repo=parsed.repo,
                        job=job_key,
                    )
                )

        steps = job_def.get("steps")
        if not isinstance(steps, list):
            continue
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            run_script = step.get("run")
            if not isinstance(run_script, str) or "${{" not in run_script:
                continue
            run_line = parsed.line_of("jobs", job_key, "steps", str(idx), "run", default=job_line)
            flagged_refs: set[str] = set()
            for span in _iter_expr_spans(run_script):
                cleaned = _normalize_expr(span)
                for ref in _CTX_REF_RE.findall(cleaned):
                    if ref in SAFE_NUMERIC_REFS or ref in flagged_refs:
                        continue
                    if ref == "github.event.action" and action_is_fixed_vocab:
                        continue
                    sev: Severity | None = None
                    if (
                        ref == "github.event"
                        or ref == "github.*"
                        or ref == "github.event.action"
                        or ref.startswith("github.event.")
                        or ref.startswith("inputs.")
                        or ref in _UNTRUSTED_EXACT_REFS
                    ):
                        sev = "error"
                    elif ref.startswith(("steps.", "needs.", "vars.", "env.")):
                        sev = "warning"
                    if sev is None:
                        continue
                    flagged_refs.add(ref)
                    out.append(
                        Diagnostic(
                            rule_id="WL024",
                            severity=sev,
                            message=f"Raw '${{{{ {ref} }}}}' interpolated in shell 'run:' block",
                            file=parsed.path,
                            line=run_line,
                            repo=parsed.repo,
                            job=job_key,
                            hint="Bind the expression to a step `env:` variable and reference it quoted in shell.",
                        )
                    )
                for bare in _BARE_UNTRUSTED_RE.findall(cleaned):
                    label = "github[...]" if bare == "github[" else bare
                    if label in flagged_refs:
                        continue
                    flagged_refs.add(label)
                    out.append(
                        Diagnostic(
                            rule_id="WL024",
                            severity="error",
                            message=f"Raw '${{{{ {label} }}}}' interpolated in shell 'run:' block",
                            file=parsed.path,
                            line=run_line,
                            repo=parsed.repo,
                            job=job_key,
                            hint="Bind the expression to a step `env:` variable and reference it quoted in shell.",
                        )
                    )


def _check_invocation(
    inv: CallerInvocation,
    ws: Workspace,
    policy: Policy,
    out: list[Diagnostic],
) -> None:
    if not inv.uses or inv.parsed_uses is None:
        out.append(
            Diagnostic(
                rule_id="WL010",
                severity="error",
                message=f"Invalid or missing reusable workflow 'uses:' reference '{inv.uses}'",
                file=inv.file,
                line=inv.line,
                repo=inv.repo,
                job=inv.job_id,
                hint="Use `./.github/workflows/<file>.yml` or `owner/repo/.github/workflows/<file>.yml@<ref>`.",
            )
        )
        return

    parsed_u = inv.parsed_uses
    target_id = inv.resolve_target_id()
    callee = ws.callees.get(target_id) if target_id is not None else None

    if parsed_u.kind == "remote":
        if parsed_u.ref in policy.disallow_refs:
            out.append(
                Diagnostic(
                    rule_id="WL021",
                    severity="error",
                    message=f"Reusable ref '@{parsed_u.ref}' is disallowed by policy",
                    file=inv.file,
                    line=inv.line,
                    repo=inv.repo,
                    job=inv.job_id,
                )
            )
        if policy.ref_pattern and not re.fullmatch(policy.ref_pattern, parsed_u.ref):
            out.append(
                Diagnostic(
                    rule_id="WL021",
                    severity="error",
                    message=f"Reusable ref '@{parsed_u.ref}' does not match policy ref_pattern '{policy.ref_pattern}'",
                    file=inv.file,
                    line=inv.line,
                    repo=inv.repo,
                    job=inv.job_id,
                )
            )
        basename = Path(inv.file).name
        for pair in policy.paired_refs:
            if pair.workflows and not any(
                fnmatch.fnmatch(inv.file, pat) or fnmatch.fnmatch(basename, pat) for pat in pair.workflows
            ):
                continue
            arg = inv.with_args.get(pair.input_name)
            if arg is None:
                if (pair.workflows and callee is None) or (callee is not None and pair.input_name in callee.inputs):
                    out.append(
                        Diagnostic(
                            rule_id="WL021",
                            severity="error",
                            message=(
                                f"Missing paired input '{pair.input_name}' required to match 'uses:' ref '@{parsed_u.ref}'"
                            ),
                            file=inv.file,
                            line=inv.line,
                            repo=inv.repo,
                            job=inv.job_id,
                            hint=f"Pass `with.{pair.input_name}: {parsed_u.ref}` to match the `@<ref>` suffix on `uses:`.",
                        )
                    )
            elif not isinstance(arg.raw, str):
                out.append(
                    Diagnostic(
                        rule_id="WL021",
                        severity="error",
                        message=(
                            f"Paired input '{pair.input_name}' must be a string matching 'uses:' ref '@{parsed_u.ref}'"
                        ),
                        file=inv.file,
                        line=arg.line,
                        repo=inv.repo,
                        job=inv.job_id,
                    )
                )
            elif "${{" not in arg.raw and arg.raw != parsed_u.ref:
                out.append(
                    Diagnostic(
                        rule_id="WL021",
                        severity="error",
                        message=(
                            f"Paired input '{pair.input_name}' ('{arg.raw}') does not match 'uses:' ref '@{parsed_u.ref}'"
                        ),
                        file=inv.file,
                        line=arg.line,
                        repo=inv.repo,
                        job=inv.job_id,
                        hint=f"Keep `with.{pair.input_name}` synchronized with the `@<ref>` suffix on `uses:`.",
                    )
                )

    has_non_input_trigger = any(t not in ALLOWED_INPUTS_TRIGGERS for t in inv.triggers)
    if has_non_input_trigger:
        for arg_name, arg_val in sorted(inv.with_args.items()):
            if _contains_inputs_context(arg_val.raw):
                inp_spec = callee.inputs.get(arg_name) if callee is not None else None
                safe_str_fallback = (
                    inp_spec is not None
                    and inp_spec.type == "string"
                    and (not inp_spec.has_default or inp_spec.default in ("", None))
                )
                hint = DEFAULT_HINT_571_STRING if safe_str_fallback else DEFAULT_HINT_571_NONSTRING
                out.append(
                    Diagnostic(
                        rule_id="WL023",
                        severity="error",
                        message=(
                            f"Caller 'with.{arg_name}' references '${{{{ inputs.* }}}}' on a workflow triggered "
                            "outside {workflow_dispatch, workflow_call} (#571 class)"
                        ),
                        file=inv.file,
                        line=arg_val.line,
                        repo=inv.repo,
                        job=inv.job_id,
                        hint=hint,
                    )
                )
        for sec_name, (sec_val, sec_line) in sorted(inv.secrets_map.items()):
            if _contains_inputs_context(sec_val):
                out.append(
                    Diagnostic(
                        rule_id="WL023",
                        severity="error",
                        message=(
                            f"Caller 'secrets.{sec_name}' references '${{{{ inputs.* }}}}' on a workflow triggered "
                            "outside {workflow_dispatch, workflow_call} (#571 class)"
                        ),
                        file=inv.file,
                        line=sec_line,
                        repo=inv.repo,
                        job=inv.job_id,
                        hint=DEFAULT_HINT_571_STRING,
                    )
                )

    # Cross-owner secrets: inherit check applies even if callee YAML is absent from snapshot.
    if inv.secrets_mode == "inherit" and parsed_u.kind == "remote":
        caller_owner = _owner_of_repo(inv.repo)
        callee_owner = parsed_u.owner
        if caller_owner and callee_owner and caller_owner != callee_owner:
            if not {caller_owner, callee_owner}.issubset(policy.enterprise_owners):
                out.append(
                    Diagnostic(
                        rule_id="WL019",
                        severity="error",
                        message=(
                            f"Cross-owner 'secrets: inherit' from '{caller_owner}' to '{callee_owner}' "
                            "is forbidden unless both owners belong to policy.enterprise_owners"
                        ),
                        file=inv.file,
                        line=inv.line,
                        repo=inv.repo,
                        job=inv.job_id,
                    )
                )
        elif not caller_owner and policy.enterprise_owners and callee_owner not in policy.enterprise_owners:
            out.append(
                Diagnostic(
                    rule_id="WL019",
                    severity="error",
                    message=(
                        f"Cross-owner 'secrets: inherit' with unknown caller owner to '{callee_owner}' "
                        "is forbidden outside policy.enterprise_owners"
                    ),
                    file=inv.file,
                    line=inv.line,
                    repo=inv.repo,
                    job=inv.job_id,
                )
            )

    if callee is None:
        if parsed_u.kind == "local" or ws.has_manifest:
            skip = policy.ignore_unresolved_callees or (
                parsed_u.kind == "remote" and parsed_u.owner in policy.skip_unresolved_owners
            )
            if not skip:
                out.append(
                    Diagnostic(
                        rule_id="WL016",
                        severity="error",
                        message=f"Unresolved callee workflow '{inv.uses}' in active snapshot",
                        file=inv.file,
                        line=inv.line,
                        repo=inv.repo,
                        job=inv.job_id,
                    )
                )
        return

    # FR-5(a): Required inputs (even when `default:` is also set).
    for name, spec in sorted(callee.inputs.items()):
        if spec.required and name not in inv.with_args:
            suffix = (
                " (note: callee also declares a dead 'default:' which GitHub Actions ignores)"
                if spec.has_default
                else ""
            )
            out.append(
                Diagnostic(
                    rule_id="WL011",
                    severity="error",
                    message=f"Missing required input '{name}' for callee '{callee.id}'{suffix}",
                    file=inv.file,
                    line=inv.line,
                    repo=inv.repo,
                    job=inv.job_id,
                )
            )

    # FR-5(b)/(c): Unknown inputs & static type matching.
    for arg_name, arg_val in sorted(inv.with_args.items()):
        spec_opt = callee.inputs.get(arg_name)
        if spec_opt is None:
            out.append(
                Diagnostic(
                    rule_id="WL013",
                    severity="error",
                    message=f"Unknown input '{arg_name}' passed to callee '{callee.id}'",
                    file=inv.file,
                    line=arg_val.line,
                    repo=inv.repo,
                    job=inv.job_id,
                )
            )
            continue
        if spec_opt.type in {"string", "boolean", "number"} and arg_val.inferred_type != "dynamic":
            if arg_val.inferred_type != spec_opt.type:
                out.append(
                    Diagnostic(
                        rule_id="WL012",
                        severity="error",
                        message=(f"Input '{arg_name}' expects type '{spec_opt.type}', got '{arg_val.inferred_type}'"),
                        file=inv.file,
                        line=arg_val.line,
                        repo=inv.repo,
                        job=inv.job_id,
                    )
                )

    # FR-6(a): Non-transitive per-hop required secret check.
    if inv.secrets_mode != "inherit":
        for sec_name, sec_spec in sorted(callee.secrets.items()):
            if sec_spec.required and sec_name not in inv.secrets_map:
                out.append(
                    Diagnostic(
                        rule_id="WL017",
                        severity="error",
                        message=(
                            f"Missing required secret '{sec_name}' on direct call to '{callee.id}' "
                            "(GitHub Actions secret passing is non-transitive)"
                        ),
                        file=inv.file,
                        line=inv.line,
                        repo=inv.repo,
                        job=inv.job_id,
                    )
                )

    # FR-6(b): Undeclared explicit secrets.
    if inv.secrets_mode == "explicit":
        for sec_name, (_, sec_line) in sorted(inv.secrets_map.items()):
            if sec_name not in callee.secrets:
                out.append(
                    Diagnostic(
                        rule_id="WL018",
                        severity="error",
                        message=f"Undeclared explicit secret '{sec_name}' passed to callee '{callee.id}'",
                        file=inv.file,
                        line=sec_line,
                        repo=inv.repo,
                        job=inv.job_id,
                    )
                )

    # FR-6(d): Effective permission superset check against callee transitive effective permissions.
    if callee.transitive_permissions and inv.effective_permissions is not None:
        gaps = perm_missing(inv.effective_permissions, callee.transitive_permissions)
        for scope, req, actual in gaps:
            out.append(
                Diagnostic(
                    rule_id="WL020",
                    severity="error",
                    message=(
                        f"Insufficient permission '{scope}': caller grants '{actual}', "
                        f"callee '{callee.id}' requires '{req}' (transitive)"
                    ),
                    file=inv.file,
                    line=inv.line,
                    repo=inv.repo,
                    job=inv.job_id,
                )
            )


def _is_ignored(diag: Diagnostic, policy: Policy) -> bool:
    for ig in policy.ignores:
        if ig.rule != diag.rule_id:
            continue
        if (
            diag.file == ig.file
            or fnmatch.fnmatch(diag.file, ig.file)
            or fnmatch.fnmatch(Path(diag.file).name, ig.file)
        ):
            return True
    return False


def check_workspace(ws: Workspace, policy: Policy | None = None) -> list[Diagnostic]:
    """Run all WorkflowLab static checks across `ws` and return sorted unique diagnostics."""
    pol = policy or Policy()
    raw_findings: list[Diagnostic] = list(ws.diagnostics)

    raw_findings.extend(
        resolve_callee_graph(
            ws.callees,
            ignore_unresolved=pol.ignore_unresolved_callees,
            skip_unresolved_owners=pol.skip_unresolved_owners,
        )
    )

    for contract in sorted(ws.callees.values(), key=lambda c: c.id):
        _check_callee_contract(contract, ws, raw_findings)

    for wf in ws.workflows:
        _check_workflow_hygiene(wf, pol, raw_findings)

    for inv in ws.callers:
        _check_invocation(inv, ws, pol, raw_findings)

    deduped: list[Diagnostic] = []
    seen: set[tuple[str, str, int, str, str]] = set()
    for diag in raw_findings:
        if diag.rule_id in pol.rule_severity:
            diag = Diagnostic(
                rule_id=diag.rule_id,
                severity=pol.rule_severity[diag.rule_id],
                message=diag.message,
                file=diag.file,
                line=diag.line,
                repo=diag.repo,
                job=diag.job,
                hint=diag.hint,
            )
        if _is_ignored(diag, pol):
            continue
        key = (diag.repo, diag.file, diag.line, diag.rule_id, diag.message)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(diag)

    deduped.sort(key=lambda d: (d.repo, d.file, d.line, d.rule_id, d.job, d.message))
    return deduped
