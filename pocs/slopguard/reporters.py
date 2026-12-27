"""Deterministic JSON, SARIF v2.1.0, Markdown, and annotation reporters (FR-11, FR-12)."""

from __future__ import annotations

import json
from dataclasses import asdict

from models import ScanReport

_RULES = {
    "SG001": ("MissingPackage", "Added package does not exist on target public registry."),
    "SG002": ("MissingGitHubAction", "Referenced GitHub Action repo, ref, or definition missing."),
    "SG003": ("BlocklistedHallucination", "Package matches curated hallucination blocklist."),
    "SG004": ("NewOrUnknownAgePackage", "Package age is below threshold or unavailable."),
    "SG005": ("LowDownloadVolume", "Package downloads fall below policy threshold."),
    "SG006": ("CrossRegistryCollision", "Package collides with another supported registry."),
    "SG007": ("HalluSquattingInstallRef", "Install or clone reference could not be confirmed."),
    "SG008": ("UnverifiedRegistryLookup", "Registry lookup failed (rate limit, timeout, or 5xx)."),
}
_INFO_URI = "https://github.com/combsmith/incubator"


def _esc_md(text: str) -> str:
    return text.replace("|", r"\|").replace("`", r"\`").replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _esc_code(text: str) -> str:
    """Escape text for an inline code span: backslashes are literal there, so swap backticks out."""
    return _esc_md(text).replace(r"\`", "'")


def _esc_ann(text: str, prop: bool = False) -> str:
    out = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return out.replace(":", "%3A").replace(",", "%2C") if prop else out


def format_json(report: ScanReport) -> str:
    payload = {
        "schema_version": report.schema_version,
        "exit_code": report.exit_code,
        "summary": {
            "checked": report.checked_count,
            "hard_blocks": report.hard_block_count,
            "warnings": report.warning_count,
            "unverified": report.unverified_count,
            "clean": report.clean_count,
        },
        "findings": [asdict(f) for f in report.findings],
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def format_sarif(report: ScanReport) -> str:
    rules = [
        {
            "id": r,
            "name": _RULES.get(r, (r, r))[0],
            "shortDescription": {"text": _RULES.get(r, (r, r))[1]},
            "helpUri": _INFO_URI,
        }
        for r in sorted({f.rule_id for f in report.findings})
    ]
    results = [
        {
            "ruleId": f.rule_id,
            "level": "error" if f.status == "block" else ("warning" if f.status == "warn" else "note"),
            "message": {"text": f.message},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": f.file or "unknown"},
                        "region": {"startLine": max(1, f.line)},
                    }
                }
            ],
            "properties": {
                "ecosystem": f.ecosystem,
                "package": f.name,
                "status": f.status,
                "registryUrl": f.registry_url,
            },
        }
        for f in report.findings
    ]
    doc = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {"tool": {"driver": {"name": "SlopGuard", "informationUri": _INFO_URI, "rules": rules}}, "results": results}
        ],
    }
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def format_markdown(report: ScanReport) -> str:
    lines = [
        "## SlopGuard Scan Summary",
        "",
        f"- **Checked:** `{report.checked_count}` | **Hard blocks:** `{report.hard_block_count}` | **Warnings:** `{report.warning_count}` | **Unverified:** `{report.unverified_count}` | **Exit:** `{report.exit_code}`",
        "",
    ]
    if not report.findings:
        return "\n".join(lines + ["No findings."]) + "\n"
    lines.extend(["| Status | Rule | Ecosystem | Name | Location | Message |", "|---|---|---|---|---|---|"])
    for f in report.findings:
        loc = f"{f.file}:{max(1, f.line)}" if f.file else "-"
        lines.append(
            f"| `{f.status}` | `{f.rule_id}` | `{f.ecosystem}` | `{_esc_code(f.name)}` | `{_esc_code(loc)}` | {_esc_md(f.message)} |"
        )
    lines.extend(
        [
            "",
            "- `block`: verify target exists (add private prefixes to `.slopguard.yml`). `warn`: review provenance. `unverified`: re-run after registry recovery.",
        ]
    )
    return "\n".join(lines) + "\n"


def format_annotations(report: ScanReport) -> str:
    lines = [
        f"::{'error' if f.status == 'block' else 'warning'} file={_esc_ann(f.file or 'unknown', True)},line={max(1, f.line)},title={_esc_ann(f'SlopGuard {f.rule_id}', True)}::{_esc_ann(f.message)}"
        for f in report.findings
        if f.status in {"block", "warn", "unverified"}
    ]
    return ("\n".join(lines) + "\n") if lines else ""
