#!/usr/bin/env python3
"""DemandRadar — local handoff writer (PRD FR-3, FR-4).

Generates `ideas/<slug>/market-research.md` (`status: draft`) from a promotion-queue entry
and optional `output/deepdive/<slug>.md` brief. Strictly local & read-only with respect to
GitHub: never calls any GitHub API and never opens Discussions, issues, or PRs.
"""

import argparse
import os
import re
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


def validate_slug(value):
    """Enforce strict allowlist slug format and max length."""
    if not value or len(value) > MAX_SLUG_LEN or not SLUG_RE.fullmatch(value):
        raise StageError(f"Invalid slug {value!r}: must match {SLUG_RE.pattern} and be <= {MAX_SLUG_LEN} chars.")
    return value


def resolve_dest(ideas_dir, slug_value):
    """Validate slug, verify containment under ideas_dir, and refuse existing directories."""
    clean = validate_slug(slug_value)
    real_ideas = os.path.realpath(ideas_dir)
    dest = os.path.realpath(os.path.join(real_ideas, clean))
    if os.path.commonpath([real_ideas, dest]) != real_ideas or dest == real_ideas:
        raise StageError(f"Refusing path outside ideas directory: {dest}")
    if os.path.exists(dest):
        raise StageError(f"Refusing to overwrite existing idea package: {dest}")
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
        return f"- `{kw['kw']}` [{kw['vert']}]: no community metric (`collected: {collected}`)"
    return (
        f"- `{kw['kw']}` [{kw['vert']}]: {src} mentions={mentions}, "
        f"corroboration_score={norm}, `collected: {collected}`"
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
        lines.append(
            f"The category is currently led by **{entry['target']}** "
            f"(leader rating: `{entry['leaderR'] or '—'}`, market ratings: `{entry['market'] or 0:,}`, "
            f"resentment share: `{round((entry['resentFrac'] or 0) * 100)}%` across `{cats}`)."
        )
        if entry["gripes"]:
            lines.append("")
            lines.append("Representative 1–3★ review excerpts:")
            for g in entry["gripes"][:4]:
                clean_title = " ".join(str(g.get("t", "")).split())
                clean_body = " ".join(str(g.get("b", "")).split())
                lines.append(f"- ({g.get('r', '?')}★) **{clean_title}** — {clean_body}")
    else:
        kw = entry["keywords"][0]
        lines.append(
            f"Supply mapping for `{kw['kw']}` ({kw['vert']}) reported gap type `{kw['gap'] or 'unknown'}` "
            f"with heuristic verdict `{kw['verdict']}`."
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
            f"recheck_by `{kw['recheck_by'] or 'unknown'}`, MobileAction volume `{kw['vol'] if kw['vol'] is not None else '—'}`)"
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


def run(target=None, keyword=None, slug_override=None, here=HERE, ideas_dir=IDEAS_DIR, today=None):
    """Resolve an active promotion-queue entry and write ideas/<slug>/market-research.md."""
    today = today or datetime.now(UTC).date()
    records_list = load_current(here)
    labels = load_labels(here)
    resented = _load_resented(here)
    entries, _ = build_queue(records_list, labels, resented, today=today)
    entry = _find_entry(entries, target, keyword)
    derived = slug_override if slug_override is not None else make_slug(entry["target"])[:MAX_SLUG_LEN].strip("-")
    dest_dir = resolve_dest(ideas_dir, derived)
    deep_dive_text, deep_dive_ref = _load_deep_dive(here, entry)
    md = _render_market_research(entry, today, deep_dive_text, deep_dive_ref)
    os.makedirs(dest_dir, exist_ok=False)
    out_path = os.path.join(dest_dir, "market-research.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"wrote {out_path} ({len(entry['keywords'])} keyword record(s))")
    return out_path


def main():
    ap = argparse.ArgumentParser(description="Write draft market-research.md from a DemandRadar queue entry.")
    ap.add_argument("--target", help="Queue entry target (leader app for DISRUPT, keyword for community-gap)")
    ap.add_argument("--keyword", help="Shortcut for a keyword-keyed community-gap queue entry")
    ap.add_argument("--slug", dest="slug_override", help="Optional validated ideas/<slug> override")
    args = ap.parse_args()
    run_cli(run, target=args.target, keyword=args.keyword, slug_override=args.slug_override)


if __name__ == "__main__":
    main()
