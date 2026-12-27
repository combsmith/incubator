"""Deterministic formatters: terminal table, JSON, Markdown, and SARIF 2.1.0 (FR-12)."""

from __future__ import annotations

import json
from typing import Any

from differ import DiffResult
from parser import Diagnostic

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_NAME = "workflow-lab"
TOOL_VERSION = "0.1.0"


def format_json(payload: dict[str, Any]) -> str:
    """Serialize payload as deterministic sorted pretty JSON."""
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def format_check_json(findings: list[Diagnostic]) -> str:
    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    payload = {
        "findings": [f.to_dict() for f in findings],
        "schema_version": "1.0",
        "summary": {"errors": errors, "total": len(findings), "warnings": warnings},
    }
    return format_json(payload)


def format_terminal(findings: list[Diagnostic]) -> str:
    if not findings:
        return "0 findings.\n"
    lines = [f"{'SEV':<7} {'RULE':<6} {'LOCATION':<48} MESSAGE"]
    lines.append("-" * 96)
    for f in findings:
        prefix = f"{f.repo}:" if f.repo else ""
        loc = f"{prefix}{f.file}:{f.line}"
        lines.append(f"{f.severity.upper():<7} {f.rule_id:<6} {loc:<48} {f.message}")
    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    lines.append(f"\nSummary: {errors} error(s), {warnings} warning(s).")
    return "\n".join(lines) + "\n"


def _md_cell(text: str) -> str:
    return text.replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def format_markdown(findings: list[Diagnostic]) -> str:
    errors = sum(1 for f in findings if f.severity == "error")
    warnings = sum(1 for f in findings if f.severity == "warning")
    lines = [
        "## WorkflowLab Report",
        "",
        f"**Summary:** {errors} error(s), {warnings} warning(s)",
        "",
    ]
    if not findings:
        lines.append("No findings.")
        return "\n".join(lines) + "\n"
    lines.extend(["| Severity | Rule | Location | Message |", "|---|---|---|---|"])
    for f in findings:
        prefix = f"{f.repo}:" if f.repo else ""
        loc = f"`{prefix}{f.file}:{f.line}`"
        msg = _md_cell(f.message)
        lines.append(f"| {f.severity} | `{f.rule_id}` | {loc} | {msg} |")
    return "\n".join(lines) + "\n"


def format_sarif(findings: list[Diagnostic]) -> str:
    rule_ids = sorted({f.rule_id for f in findings})
    rules = [{"id": rid, "shortDescription": {"text": f"WorkflowLab rule {rid}"}} for rid in rule_ids]
    results: list[dict[str, Any]] = []
    for f in findings:
        item: dict[str, Any] = {
            "level": "error" if f.severity == "error" else "warning",
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": f.file},
                        "region": {"startLine": max(1, f.line)},
                    }
                }
            ],
            "message": {"text": f.message},
            "ruleId": f.rule_id,
        }
        if f.repo:
            item["properties"] = {"repo": f.repo}
        results.append(item)
    sarif = {
        "$schema": SARIF_SCHEMA,
        "runs": [
            {
                "results": results,
                "tool": {
                    "driver": {
                        "name": TOOL_NAME,
                        "rules": rules,
                        "version": TOOL_VERSION,
                    }
                },
            }
        ],
        "version": "2.1.0",
    }
    return format_json(sarif)


def format_diff_terminal(result: DiffResult) -> str:
    lines = [f"Recommended bump: {result.recommended_bump}"]
    if not result.changes:
        lines.append("No contract changes.")
        return "\n".join(lines) + "\n"
    lines.append("")
    for c in result.changes:
        lines.append(f"{c.severity.upper():<10} {c.bump:<5} {c.callee_id} {c.target}: {c.message}")
    if result.impacts:
        lines.extend(["", "Blast radius:"])
        for i in result.impacts:
            chan = ""
            if i.on_affected_channel is True:
                chan = " [affected-channel]"
            elif i.on_affected_channel is False:
                chan = " [other-ref]"
            lines.append(f"  - {i.repo}:{i.file} ({i.job_id}) @{i.pinned_ref}{chan}: {i.reason}")
    return "\n".join(lines) + "\n"


def format_diff_markdown(result: DiffResult) -> str:
    lines = [
        "## WorkflowLab Contract Diff",
        "",
        f"**Recommended bump:** `{result.recommended_bump}`",
        "",
    ]
    if not result.changes:
        lines.append("No contract changes.")
        return "\n".join(lines) + "\n"
    lines.extend(["| Severity | Bump | Callee | Target | Change |", "|---|---|---|---|---|"])
    for c in result.changes:
        msg = _md_cell(c.message)
        lines.append(f"| {c.severity} | `{c.bump}` | `{c.callee_id}` | `{c.target}` | {msg} |")
    if result.impacts:
        lines.extend(
            [
                "",
                "### Downstream Blast Radius",
                "",
                "| Repo | Workflow | Job | Ref | Channel Match | Reason |",
                "|---|---|---|---|---|---|",
            ]
        )
        for i in result.impacts:
            ch = "yes" if i.on_affected_channel is True else ("no" if i.on_affected_channel is False else "n/a")
            rsn = _md_cell(i.reason)
            lines.append(f"| `{i.repo}` | `{i.file}` | `{i.job_id}` | `{i.pinned_ref}` | {ch} | {rsn} |")
    return "\n".join(lines) + "\n"


def format_diff_sarif(result: DiffResult) -> str:
    diags = [
        Diagnostic(
            rule_id="WL_DIFF",
            severity="error" if c.severity == "breaking" else "warning",
            message=f"[{c.bump}] {c.target}: {c.message}",
            file=c.callee_id,
            line=1,
        )
        for c in result.changes
        if c.severity != "compatible"
    ]
    return format_sarif(diags)
