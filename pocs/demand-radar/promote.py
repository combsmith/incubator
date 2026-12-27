#!/usr/bin/env python3
"""DemandRadar — local handoff writer (PRD FR-3, FR-4).

Generates `ideas/<slug>/market-research.md` (`status: draft`) from a promotion-queue entry
and optional `output/deepdive/<slug>.md` brief. Strictly local & read-only with respect to
GitHub: never calls any GitHub API and never opens Discussions, issues, or PRs.
"""

import argparse
import errno
import os
import re
import shutil
import tempfile
from datetime import UTC, datetime

from errors import StageError, run_cli
from patterns import slug as make_slug
from promotion_queue import _load_resented, build_queue
from records import load_current, load_labels

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
IDEAS_DIR = os.path.join(REPO_ROOT, "ideas")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_SLUG_LEN = 48
CLAIM_RE = re.compile(
    r"(\$[0-9][0-9,]*(?:\.[0-9]+)?[ \t]*(?:billion|million|trillion|bn|b|m|k)(?:[^a-z0-9]|$)"
    r"|(?<![0-9])[0-9]+(?:\.[0-9]+)?%[ \t]+of[ \t]+(?:users|developers|orgs|organizations|companies"
    r"|subscribers|parents|players|teams|repos|repositories)(?:[^a-z0-9]|$))",
    re.IGNORECASE,
)
FENCE_RE = re.compile(r"^[ \t]{0,3}(?:```|~~~)", re.ASCII)
HEADING_RE = re.compile(r"^[ \t]*#{1,6}[ \t]", re.ASCII)
CLEARTEXT_HTTP_RE = re.compile("http" + r"://", re.IGNORECASE)
TODO_PLACEHOLDER_RE = re.compile(r"TODO\s*(?:—|:)\s*needs discovery", re.IGNORECASE)
CLEARTEXT_SAFE = "http" + "[:]//"
CITATION_MARKERS = (
    "https://",
    "[assumption",
    "[record:",
    "[deep-dive:",
    "unknown — needs discovery",
    "](",
)


def validate_slug(value):
    """Enforce strict allowlist slug format and max length."""
    if not value or len(value) > MAX_SLUG_LEN or not SLUG_RE.fullmatch(value):
        raise StageError(f"Invalid slug {value!r}: must match {SLUG_RE.pattern} and be <= {MAX_SLUG_LEN} chars.")
    return value


def resolve_dest(ideas_dir, slug_value):
    """Validate slug, verify containment under ideas_dir, and refuse existing directories."""
    clean = validate_slug(slug_value)
    real_ideas = os.path.realpath(ideas_dir)
    candidate = os.path.join(real_ideas, clean)
    dest = os.path.realpath(candidate)
    if os.path.commonpath([real_ideas, dest]) != real_ideas or dest == real_ideas:
        raise StageError(f"Refusing path outside ideas directory: {dest}")
    if os.path.lexists(candidate) or os.path.lexists(dest):
        raise StageError(f"Refusing to overwrite existing idea package: {candidate}")
    return dest


def _find_entry(entries, target, keyword):
    if target:
        want = target.strip().lower()
        for e in entries:
            if e["target"].lower() == want:
                return e
        raise StageError(f"Target {target!r} is not in the active (non-expired) promotion queue.")
    if keyword:
        want = keyword.strip().lower()
        for e in entries:
            if e["kind"] == "community-gap" and e["target"].lower() == want:
                return e
        raise StageError(f"Keyword {keyword!r} is not a keyword-keyed entry in the active promotion queue.")
    raise StageError("Either --target or --keyword is required.")


def _load_deep_dive(here, entry):
    candidates = [make_slug(entry["target"])]
    candidates.extend(make_slug(k["kw"]) for k in entry["keywords"])
    seen = set()
    for s in candidates:
        if not s or s in seen:
            continue
        seen.add(s)
        path = os.path.join(here, "output", "deepdive", f"{s}.md")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return f.read().strip(), f"pocs/demand-radar/output/deepdive/{s}.md"
    return None, None


def _format_community_line(kw):
    src = kw.get("commSrc") or "none"
    mentions = kw.get("comm")
    norm = kw.get("commNorm")
    collected = kw.get("commCollectedAt") or "unknown (pre-timestamp snapshot)"
    if mentions is None:
        return f"- `{kw['kw']}` [{kw['vert']}]: no community metric (`collected: {collected}`) [record: {kw['kw']}]"
    return (
        f"- `{kw['kw']}` [{kw['vert']}]: {src} mentions={mentions}, "
        f"corroboration_score={norm}, `collected: {collected}` [record: {kw['kw']}]"
    )


def _render_market_research(entry, today, deep_dive_text, deep_dive_ref):
    lines = [
        "---",
        "artifact: market-research",
        "status: draft",
        "---",
        "",
        f"# Market Research — {entry['target']}",
        "",
        f"- **Generated:** {today.isoformat()} by `pocs/demand-radar/promote.py`",
        f"- **Queue type:** `{entry['kind']}` (rank score `{entry['rankScore']:.3f}`)",
        f"- **Volume gate:** `{entry['volumeStatus']}`",
    ]
    if deep_dive_ref:
        lines.append(f"- **Deep dive source:** `{deep_dive_ref}`")
    lines.append("")

    lines += ["## How it's solved today", ""]
    if entry["kind"] == "disrupt":
        cats = ", ".join(entry["cats"]) or "none recorded"
        primary_kw = entry["keywords"][0]["kw"] if entry["keywords"] else entry["target"]
        has_resent = bool(entry.get("resentFrac") or entry.get("cats") or entry.get("gripes"))
        source_ref = f"resented.json/{entry['target']}" if has_resent else primary_kw
        lines.append(
            f"The category is currently led by **{entry['target']}** "
            f"(leader rating: `{entry['leaderR'] or '—'}`, market ratings: `{entry['market'] or 0:,}`, "
            f"resentment share: `{round((entry['resentFrac'] or 0) * 100)}%` across `{cats}`) "
            f"[record: {source_ref}]."
        )
        if entry["gripes"]:
            lines.append("")
            lines.append("Representative 1–3★ review excerpts:")
            for g in entry["gripes"][:4]:
                clean_title = " ".join(str(g.get("t", "")).split())
                clean_body = " ".join(str(g.get("b", "")).split())
                lines.append(
                    f"- ({g.get('r', '?')}★) **{clean_title}** — {clean_body} [record: resented.json/{entry['target']}]"
                )
    else:
        kw = (
            entry["keywords"][0]
            if entry["keywords"]
            else {"kw": entry["target"], "vert": "general", "gap": "unknown", "verdict": "unknown"}
        )
        lines.append(
            f"Supply mapping for `{kw['kw']}` ({kw['vert']}) reported gap type `{kw['gap'] or 'unknown'}` "
            f"with heuristic verdict `{kw['verdict']}` [record: {kw['kw']}]."
        )
    if deep_dive_text:
        lines += ["", "### Deep-dive excerpt", "", deep_dive_text]
    lines.append("")

    lines += ["## The gap", ""]
    if entry["kind"] == "disrupt":
        if entry["gripes"] or entry["cats"]:
            lines.append(
                f"Users across {len(entry['keywords'])} matched keyword(s) converge on **{entry['target']}**, "
                "yet recent low-star reviews cite recurring monetization/experience friction. "
                "Verify the wedge through user interviews before scoping an MVP."
            )
        else:
            lines.append(
                f"Users across {len(entry['keywords'])} matched keyword(s) converge on **{entry['target']}**, "
                "whose aggregate App Store rating is low. No review-level evidence was collected, so the "
                "cause of the low rating is unknown. Read the incumbent's reviews and interview users "
                "before scoping an MVP."
            )
    else:
        lines.append(
            "Demand is corroborated in community sources while App Store supply appears absent, nascent, "
            "stale, or low-quality. Validate willingness to switch and incumbent branding misses directly."
        )
    lines.append("")

    lines += ["## Market signal", ""]
    lines.append(f"Aggregated across **{len(entry['keywords'])}** matched keyword record(s):")
    lines.append("")
    for kw in entry["keywords"]:
        lines.append(
            f"- **`{kw['kw']}`** (`{kw['vert']}`, channel `{kw['ch']}`, first_seen `{kw['first_seen'] or 'unknown'}`, "
            f"recheck_by `{kw['recheck_by'] or 'unknown'}`, MobileAction volume `{kw['vol'] if kw['vol'] is not None else '—'}`) "
            f"[record: {kw['kw']}]"
        )
    lines += ["", "### Community evidence & timestamps", ""]
    for kw in entry["keywords"]:
        lines.append(_format_community_line(kw))
    lines += ["", "### Provenance", ""]
    seen_prov = set()
    for kw in entry["keywords"]:
        for p in kw.get("provenance") or []:
            key = (p.get("mechanism"), p.get("source"), p.get("collected_at"))
            if key in seen_prov:
                continue
            seen_prov.add(key)
            lines.append(
                f"- `{p.get('mechanism', 'unknown')}` · source `{p.get('source', 'unknown')}` · "
                f"collected `{p.get('collected_at') or 'unknown (pre-timestamp snapshot)'}`"
            )
    if not seen_prov:
        lines.append("- No provenance entries recorded (`collected: unknown (pre-timestamp snapshot)`).")
    lines.append("")
    return "\n".join(lines)


def _sanitize_external(text):
    """Neutralize cleartext URLs, angle-bracket placeholders, and TODO tokens in scraped text."""
    s = CLEARTEXT_HTTP_RE.sub(CLEARTEXT_SAFE, str(text))
    s = TODO_PLACEHOLDER_RE.sub("unknown — needs discovery", s)
    return s.replace("<", "‹").replace(">", "›")


def _one_line(text):
    return " ".join(_sanitize_external(text).split())


_PLACEHOLDER_RE = re.compile(r"\*\*\*REDACTED_SECRET_ASSIGNMENT\*\*\*|</?[A-Za-z][^<>\n]*>?")


def _sanitize_deep_dive(text):
    """Like _sanitize_external but keeps Markdown/Mermaid angle brackets; only gate placeholders are neutralized."""
    s = CLEARTEXT_HTTP_RE.sub(CLEARTEXT_SAFE, str(text))
    s = TODO_PLACEHOLDER_RE.sub("unknown — needs discovery", s)
    return _PLACEHOLDER_RE.sub(lambda m: m.group(0).replace("<", "‹").replace(">", "›").replace("*", "∗"), s)


def _sanitize_dict_strings(obj):
    if isinstance(obj, str):
        return _one_line(obj)
    if isinstance(obj, list):
        return [_sanitize_dict_strings(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _sanitize_dict_strings(v) for k, v in obj.items()}
    return obj


def _sanitize_entry_for_package(entry):
    return {
        **entry,
        "target": _one_line(entry["target"]),
        "cats": [_one_line(c) for c in (entry.get("cats") or [])],
        "gripes": [_sanitize_dict_strings(g) for g in (entry.get("gripes") or [])],
        "keywords": [_sanitize_dict_strings(k) for k in (entry.get("keywords") or [])],
    }


def _table_cell(text):
    cleaned = " ".join(str(text).split())
    return cleaned.replace("`", "'").replace("|", "\\|")


def _insert_marker_on_line(line, marker):
    stripped_right = line.rstrip()
    if line.lstrip().startswith("|") and stripped_right.endswith("|"):
        trailing = line[len(stripped_right) :]
        inner = stripped_right[:-1].rstrip(" \t")
        return f"{inner} [{marker}] |{trailing}"
    return f"{line} [{marker}]"


def _apply_provenance_markers(text, marker):
    """Append `[<marker>]` to non-fence, non-heading lines matching uncited market claims."""
    out = []
    infence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            infence = not infence
            out.append(line)
            continue
        if infence or HEADING_RE.match(line):
            out.append(line)
            continue
        low = line.lower()
        if CLAIM_RE.search(low) and not any(tok in low for tok in CITATION_MARKERS):
            out.append(_insert_marker_on_line(line, marker))
        else:
            out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def _mermaid_label(text, max_len=72):
    cleaned = " ".join(str(text).split())
    for bad in ('"', "\\", "[", "]", "<", ">", "`", "#"):
        cleaned = cleaned.replace(bad, "")
    return cleaned[:max_len].strip() or "signal"


def _format_signal_and_wedge(entry, kws, primary_kw, cats):
    if entry["kind"] == "disrupt":
        has_resent = bool(entry.get("resentFrac") or entry.get("cats") or entry.get("gripes"))
        source_ref = f"resented.json/{entry['target']}" if has_resent else primary_kw
        signal_summary = (
            f"Incumbent **{entry['target']}** carries leader rating `{entry['leaderR'] or '—'}` "
            f"across `{entry['market'] or 0:,}` market ratings with `{round((entry['resentFrac'] or 0) * 100)}%` "
            f"resentment share across `{', '.join(cats) or 'none recorded'}` "
            f"[record: {source_ref}]."
        )
        wedge = (
            f"Focused alternative addressing {', '.join(cats) or 'core low-star friction'} "
            f"reported against {entry['target']}"
        )
        return signal_summary, wedge
    kw0 = kws[0] if kws else {"kw": entry["target"], "gap": "unknown", "verdict": "unknown", "commCollectedAt": None}
    collected = kw0.get("commCollectedAt") or "unknown (pre-timestamp snapshot)"
    signal_summary = (
        f"Community-corroborated gap `{kw0['kw']}` (`{kw0['gap'] or 'unknown'}`, "
        f"verdict `{kw0['verdict']}`, collected `{collected}`) [record: {primary_kw}]."
    )
    return signal_summary, f"Purpose-built tool serving the corroborated `{primary_kw}` gap"


def _package_context(entry, slug_value, today, deep_dive_ref):
    kws = entry["keywords"]
    primary_kw = kws[0]["kw"] if kws else entry["target"]
    verticals = sorted({k["vert"] for k in kws if k.get("vert")})
    channels = sorted({k["ch"] for k in kws if k.get("ch")})
    cats = list(entry.get("cats") or [])
    gripes = [
        f"({g.get('r', '?')}★) {' '.join(str(g.get('t', '')).split())} — {' '.join(str(g.get('b', '')).split())}".strip(
            " —"
        )
        for g in (entry.get("gripes") or [])[:4]
    ]
    comm_timestamps = sorted({k.get("commCollectedAt") or "unknown (pre-timestamp snapshot)" for k in kws})
    signal_summary, wedge = _format_signal_and_wedge(entry, kws, primary_kw, cats)
    return {
        "slug": slug_value,
        "target": entry["target"],
        "kind": entry["kind"],
        "today": today.isoformat(),
        "primary_kw": primary_kw,
        "kw_count": len(kws),
        "verticals": ", ".join(verticals) or "general",
        "channels": ", ".join(channels) or "unknown",
        "cats": cats,
        "gripes": gripes,
        "comm_timestamps": ", ".join(comm_timestamps) or "unknown (pre-timestamp snapshot)",
        "signal_summary": signal_summary,
        "wedge": wedge,
        "deep_dive_ref": deep_dive_ref,
        "rank_score": f"{entry['rankScore']:.3f}",
        "volume_status": entry["volumeStatus"],
    }


def _render_brainstorm(ctx):
    deep_note = f" Deep-dive input: `{ctx['deep_dive_ref']}`." if ctx["deep_dive_ref"] else ""
    cat_phrase = ", ".join(ctx["cats"]) if ctx["cats"] else "unmet workflow demand"
    gripe_line = f" Observed review excerpt: {ctx['gripes'][0]}." if ctx["gripes"] else ""
    return "\n".join(
        [
            "---",
            "artifact: brainstorm",
            "status: draft",
            "---",
            "",
            f"# Brainstorm — {ctx['target']}",
            "",
            f"- **Slug:** `{ctx['slug']}`",
            f"- **Queue type:** `{ctx['kind']}` (rank score `{ctx['rank_score']}`)",
            f"- **Last updated:** {ctx['today']}",
            "- **Seeded from:** `pocs/demand-radar/promote.py`",
            "",
            "## Problem space",
            "",
            f"DemandRadar surfaced **{ctx['target']}** across {ctx['kw_count']} matched keyword record(s) "
            f"in `{ctx['verticals']}` via `{ctx['channels']}`.{deep_note} {ctx['signal_summary']}{gripe_line}",
            "",
            "## Ideas explored",
            "",
            "| Idea | Promise | Why kept / dropped |",
            "|------|---------|--------------------|",
            f"| Narrow wedge MVP | Directly resolves {_table_cell(cat_phrase)} with transparent pricing and minimal setup | **Kept** — smallest testable bet tied to recorded signal |",
            f"| Full feature-parity clone of {_table_cell(ctx['target'])} | Matches every incumbent capability on day one | **Dropped** — excessive build scope before validating switching intent |",
            "| Manual guide / checklist workaround | Zero-code workaround documentation | **Dropped** — fails to remove recurring user friction |",
            "",
            "## Selected direction",
            "",
            f"Pursue **{ctx['wedge']}**. Keep the initial scope limited to the core pain reflected in "
            f"`market-research.md` (community timestamps: `{ctx['comm_timestamps']}`), and validate "
            "switching willingness before building secondary workflows.",
            "",
            "## Open questions",
            "",
            f"- Which exact segment within `{ctx['verticals']}` feels the `{cat_phrase}` pain most acutely?",
            "- What migration or data-import friction blocks users from trying an alternative?",
            "- What pricing model earns trust without triggering the resentment pattern captured in DemandRadar?",
            "",
        ]
    )


def _render_brief(ctx):
    deep_line = (
        f" Detailed analysis lives in [`market-research.md`](./market-research.md) and `{ctx['deep_dive_ref']}`."
        if ctx["deep_dive_ref"]
        else " Detailed signal evidence lives in [`market-research.md`](./market-research.md)."
    )
    gripe_rows = ""
    if ctx["gripes"]:
        gripe_rows = "\n\nRecorded review evidence:\n" + "\n".join(
            f"- {g} [record: resented.json/{ctx['target']}]" for g in ctx["gripes"]
        )
    cat_list = ", ".join(ctx["cats"]) or "core workflow friction"
    return "\n".join(
        [
            "---",
            "artifact: brief",
            "status: draft",
            "---",
            "",
            f"# Decision Brief — {ctx['target']}",
            "",
            f"- **Slug:** `{ctx['slug']}`",
            "- **Author / owner:** DemandRadar promote.py (draft — assign human owner before final)",
            f"- **Queue type:** `{ctx['kind']}` (rank score `{ctx['rank_score']}`, volume gate `{ctx['volume_status']}`)",
            f"- **Last updated:** {ctx['today']}",
            "",
            "## 1. Problem",
            "",
            f"{ctx['signal_summary']} Users searching across `{ctx['kw_count']}` DemandRadar record(s) "
            f"in `{ctx['verticals']}` face `{cat_list}` friction, with community corroboration timestamps "
            f"`{ctx['comm_timestamps']}`.{gripe_rows}",
            "",
            "## 2. Target user & JTBD",
            "",
            f"- **Who:** Users in `{ctx['verticals']}` currently relying on `{ctx['target']}` or ad-hoc workarounds (`{ctx['channels']}`).",
            f"- **Job to be done:** When encountering `{cat_list}` friction, I want a reliable alternative with predictable value, so I can complete my workflow without wasted time or surprise costs.",
            "",
            "## 3. Market & competitive context",
            "",
            f"{ctx['signal_summary']}{deep_line}",
            "",
            "## 4. Opportunity & solution",
            "",
            "Mapped in [`ost.md`](./ost.md):",
            "- **Desired outcome (metric):** Confirmed switching intent from target-user discovery interviews `[ASSUMPTION — baseline unknown — needs discovery]`.",
            f"- **Opportunity addressed:** `{cat_list}` pain documented across `{ctx['kw_count']}` keyword record(s).",
            f"- **Proposed solution:** {ctx['wedge']}.",
            "",
            "## 5. Value & feasibility",
            "",
            f"- **Impact:** medium — queue rank score `{ctx['rank_score']}` `[ASSUMPTION — refine after interviews]`.",
            "- **Effort:** small-to-medium (2–4 week thin POC) `[ASSUMPTION — estimate before build]`.",
            f"- **Prioritization basis:** DemandRadar rank score `{ctx['rank_score']}` with volume gate `{ctx['volume_status']}`.",
            "",
            "## 6. Riskiest assumptions & cheapest test",
            "",
            "| # | Assumption | If wrong | Cheapest test | Result |",
            "|---|------------|----------|---------------|--------|",
            f"| 1 | Users actively experience `{_table_cell(cat_list)}` pain strong enough to switch | Low adoption despite demand signal | 5 structured interviews with `{_table_cell(ctx['verticals'])}` users | pending |",
            "| 2 | Core wedge workflow works without replicating full incumbent scope | Users stay on incumbent for missing features | Clickable prototype walkthrough with 5 prospects | pending |",
            "| 3 | Proposed pricing avoids incumbent resentment triggers | Poor conversion or churn | Pricing card comparison during interviews | pending |",
            "",
            "## 7. Recommendation",
            "",
            f"**Conditional proceed to discovery** (draft — human decision required before flipping to `final`). "
            f"Do not commit full product engineering until a thin POC demonstrates that target users validate "
            f"`{cat_list}` pain and complete the core workflow end-to-end.",
            "",
            "## 8. Open questions",
            "",
            "- Assign a human owner and link the approved Ideas Discussion before moving to `final`.",
            "- Confirm whether existing data import/export is required for initial switching.",
            "- Validate willingness to pay versus free or open-source workarounds.",
            "",
        ]
    )


def _render_prd(ctx):
    cat_list = ", ".join(ctx["cats"]) or "core workflow friction"
    return "\n".join(
        [
            "---",
            "artifact: prd",
            "status: draft",
            "---",
            "",
            f"# PRD — {ctx['target']}",
            "",
            f"- **Slug:** `{ctx['slug']}`",
            "- **Seeded from:** `brief.md`",
            f"- **Last updated:** {ctx['today']}",
            "",
            "## Vision",
            "",
            f"Deliver {ctx['wedge']} so users in `{ctx['verticals']}` can replace frustrating `{cat_list}` "
            "workflows with a fast, predictable, transparent product backed by the evidence captured in "
            f"`market-research.md` (`{ctx['comm_timestamps']}`).",
            "",
            "## Target User & JTBD",
            "",
            f"Serves the primary user segment defined in [`brief.md`](./brief.md): `{ctx['verticals']}` users "
            f"encountering `{cat_list}` pain across `{ctx['channels']}` discovery channels.",
            "",
            "## Functional Requirements",
            "",
            "| ID | Requirement | Priority |",
            "|----|-------------|----------|",
            f"| FR-1 | Execute the core `{_table_cell(ctx['primary_kw'])}` workflow end-to-end without paywall traps or ad interruptions | must |",
            "| FR-2 | Import or onboard starter user data in under 3 minutes with clear validation errors | must |",
            f"| FR-3 | Export user-owned data in a standard portable format so switching away from `{_table_cell(ctx['target'])}` carries low lock-in risk | should |",
            "| FR-4 | Provide lightweight usage feedback capture to measure friction and feature requests inside the POC | could |",
            "",
            "## Non-Functional Requirements",
            "",
            "- **Security & privacy:** Store minimum required user data, encrypt in transit over HTTPS, and never collect secrets without explicit consent.",
            "- **Reliability:** Core workflow must succeed deterministically on supported platforms with actionable error states.",
            "- **Cost & operability:** Stay within zero- or low-cost tier limits during POC validation.",
            "- **Accessibility:** Keyboard-navigable primary flows with readable contrast.",
            "",
            "## Success Metrics",
            "",
            "| Metric | Target | Measurement | Notes |",
            "|--------|--------|-------------|-------|",
            "| Discovery pain confirmation | >= 3 of 5 interviewed users (60%) confirm acute pain | Structured interview log | `[ASSUMPTION — calibrate during discovery]` |",
            "| Core workflow activation | >= 40% of trial users complete FR-1 within 7 days | Anonymous event count | `[ASSUMPTION — calibrate during POC]` |",
            "| Day-14 retention | >= 25% of activated users return by day 14 | Cohort check | `[ASSUMPTION — calibrate during POC]` |",
            "",
            "## Scope & Non-Goals",
            "",
            "**In scope (v1 POC):** FR-1 through FR-3 covering the minimum wedge validated in `brief.md`, plus optional FR-4 feedback hook.",
            "",
            "**Explicit Non-Goals (v1):**",
            f"- Full feature parity with `{ctx['target']}` beyond the `{cat_list}` wedge.",
            "- Enterprise SSO, multi-tenant RBAC, or custom SLA contracts during POC.",
            "- Paid acquisition campaigns before interview and activation targets are met.",
            "",
            "## Open Questions",
            "",
            "- Which platform (web, mobile, CLI, or desktop) maximizes early access for interviewed users?",
            "- What exact import format matters most to early switchers?",
            "- What free-tier vs. paid boundary keeps unit economics sustainable?",
            "",
            "## Assumptions",
            "",
            f"1. Demand signal recorded in `market-research.md` (`{ctx['kw_count']}` keyword record(s)) reflects durable pain `[ASSUMPTION — verify in interviews]`.",
            f"2. Users will switch away from `{ctx['target']}` for a narrower tool focused on `{cat_list}` `[ASSUMPTION — verify via prototype]`.",
            "3. Operating cost remains negligible for the first 100 POC users `[ASSUMPTION — verify hosting quota]`.",
            "",
        ]
    )


def _render_ost(ctx):
    cat_list = ", ".join(ctx["cats"]) or "core workflow friction"
    o_lbl = _mermaid_label(f"Outcome: 60% of 5 interviewed users validate {ctx['target']} wedge")
    opp1_lbl = _mermaid_label(f"Opportunity: Resolve {cat_list} pain")
    opp2_lbl = _mermaid_label(f"Opportunity: Reduce switching friction from {ctx['target']}")
    s1_lbl = _mermaid_label(f"Solution: Thin wedge MVP for {ctx['primary_kw']}")
    s2_lbl = _mermaid_label("Solution: Transparent pricing and zero ad clutter")
    s3_lbl = _mermaid_label("Solution: Guided import and portable export")
    a1_lbl = _mermaid_label("Assumption test: 5 problem interviews")
    a2_lbl = _mermaid_label("Assumption test: Pricing preference check")
    a3_lbl = _mermaid_label("Assumption test: Sample data import spike")
    return "\n".join(
        [
            "---",
            "artifact: ost",
            "status: draft",
            "---",
            "",
            f"# Opportunity–Solution Tree — {ctx['target']}",
            "",
            f"- **Slug:** `{ctx['slug']}`",
            f"- **Last updated:** {ctx['today']}",
            f"- **Evidence source:** [`market-research.md`](./market-research.md) (timestamps: `{ctx['comm_timestamps']}`)",
            "",
            "```mermaid",
            "flowchart TD",
            f'    O["{o_lbl}"]',
            "",
            f'    O --> OPP1["{opp1_lbl}"]',
            f'    O --> OPP2["{opp2_lbl}"]',
            "",
            f'    OPP1 --> S1["{s1_lbl}"]',
            f'    OPP1 --> S2["{s2_lbl}"]',
            f'    OPP2 --> S3["{s3_lbl}"]',
            "",
            f'    S1 --> A1["{a1_lbl}"]',
            f'    S2 --> A2["{a2_lbl}"]',
            f'    S3 --> A3["{a3_lbl}"]',
            "```",
            "",
            "## Notes",
            "",
            "- **Outcome** is measurable and tied to `prd.md` Success Metrics.",
            "- Revisit opportunity branches after completing interviews linked in `brief.md`.",
            "- Each solution maps to the cheapest falsification test before building full scope.",
            "",
        ]
    )


FALLBACK_MARKER = "ASSUMPTION — unverified derived claim; verify primary source"


def _render_sanitized_market_research(clean_entry, today, deep_dive_text, deep_dive_ref):
    clean_dive = _sanitize_deep_dive(deep_dive_text) if deep_dive_text else deep_dive_text
    marked_dive = (
        _apply_provenance_markers(clean_dive, f"deep-dive: {deep_dive_ref}")
        if clean_dive and deep_dive_ref
        else clean_dive
    )
    return _apply_provenance_markers(
        _render_market_research(clean_entry, today, marked_dive, deep_dive_ref), FALLBACK_MARKER
    )


def _render_package_files(entry, slug_value, today, deep_dive_text, deep_dive_ref):
    clean_entry = _sanitize_entry_for_package(entry)
    ctx = _package_context(clean_entry, slug_value, today, deep_dive_ref)
    market_md = _render_sanitized_market_research(clean_entry, today, deep_dive_text, deep_dive_ref)
    return {
        "brainstorm.md": _apply_provenance_markers(_render_brainstorm(ctx), FALLBACK_MARKER),
        "market-research.md": market_md,
        "brief.md": _apply_provenance_markers(_render_brief(ctx), FALLBACK_MARKER),
        "prd.md": _render_prd(ctx),
        "ost.md": _render_ost(ctx),
    }


def run(target=None, keyword=None, slug_override=None, here=HERE, ideas_dir=IDEAS_DIR, today=None, full_package=False):
    """Resolve an active promotion-queue entry and write draft idea artifacts under ideas/<slug>/."""
    today = today or datetime.now(UTC).date()
    records_list = load_current(here)
    labels = load_labels(here)
    resented = _load_resented(here)
    entries, _ = build_queue(records_list, labels, resented, today=today)
    entry = _find_entry(entries, target, keyword)
    derived = slug_override if slug_override is not None else make_slug(entry["target"])[:MAX_SLUG_LEN].strip("-")
    dest_dir = resolve_dest(ideas_dir, derived)
    deep_dive_text, deep_dive_ref = _load_deep_dive(here, entry)
    out_path = os.path.join(dest_dir, "market-research.md")
    if full_package:
        files = _render_package_files(entry, derived, today, deep_dive_text, deep_dive_ref)
        summary = f"wrote {dest_dir} ({len(files)} files, {len(entry['keywords'])} keyword record(s))"
    else:
        clean_entry = _sanitize_entry_for_package(entry)
        files = {
            "market-research.md": _render_sanitized_market_research(clean_entry, today, deep_dive_text, deep_dive_ref)
        }
        summary = f"wrote {out_path} ({len(entry['keywords'])} keyword record(s))"
    real_ideas = os.path.realpath(ideas_dir)
    os.makedirs(real_ideas, exist_ok=True)
    stage_dir = tempfile.mkdtemp(prefix=f".{derived}.staging-", dir=real_ideas)
    published = False
    try:
        for name, content in files.items():
            with open(os.path.join(stage_dir, name), "w", encoding="utf-8") as f:
                f.write(content)
        if os.path.lexists(dest_dir):
            raise StageError(f"Refusing to overwrite existing idea package: {dest_dir}")
        try:
            os.rename(stage_dir, dest_dir)
        except OSError as exc:
            if os.path.lexists(dest_dir) or exc.errno in (errno.EEXIST, errno.ENOTEMPTY):
                raise StageError(f"Refusing to overwrite existing idea package: {dest_dir}") from exc
            raise StageError(f"Failed to publish idea package {dest_dir}: {exc}") from exc
        published = True
    finally:
        if not published:
            shutil.rmtree(stage_dir, ignore_errors=True)
    print(summary)
    return out_path


def main():
    ap = argparse.ArgumentParser(
        description="Write draft market-research.md (or 5-file package) from a DemandRadar queue entry."
    )
    ap.add_argument("--target", help="Queue entry target (leader app for DISRUPT, keyword for community-gap)")
    ap.add_argument("--keyword", help="Shortcut for a keyword-keyed community-gap queue entry")
    ap.add_argument("--slug", dest="slug_override", help="Optional validated ideas/<slug> override")
    ap.add_argument(
        "--full-package",
        action="store_true",
        help="Write a complete 5-file draft package (brainstorm, market-research, brief, prd, ost).",
    )
    args = ap.parse_args()
    run_cli(
        run,
        target=args.target,
        keyword=args.keyword,
        slug_override=args.slug_override,
        full_package=args.full_package,
    )


if __name__ == "__main__":
    main()
