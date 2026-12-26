#!/usr/bin/env python3
"""DemandRadar — reviewed promotion queue generator (PRD FR-2).

Reads current opportunity records, MobileAction labels, and resented-giant data; excludes
records past `recheck_by`; applies strict eligibility rules; deduplicates DISRUPT targets
by leader app (retaining every matched keyword as evidence); and writes
`output/promotion-queue.md`.

Never opens Discussions, issues, or PRs (FR-4).
"""

import json
import os
import shlex
from datetime import UTC, datetime

from export_dashboard import disruption
from records import first_seen, is_expired, load_current, load_labels, normalize_community

HERE = os.path.dirname(os.path.abspath(__file__))
RESENT_MIN = 0.40
VOLUME_FLOOR = 5


def _load_resented(here):
    path = os.path.join(here, "output", "resented.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def _community_collected_at(rec):
    cm = (rec.get("demand") or {}).get("community_metric") or {}
    if cm.get("collected_at"):
        return cm["collected_at"]
    for p in reversed(rec.get("provenance") or []):
        if p.get("mechanism") == "community-sizing" and p.get("collected_at"):
            return p["collected_at"]
    return None


def _kw_evidence(rec, labels, volume_status="n/a"):
    kw = rec.get("canonical_query", "")
    cm = (rec.get("demand") or {}).get("community_metric") or {}
    mentions = cm.get("mentions") if isinstance(cm.get("mentions"), int) else None
    src = cm.get("source")
    lab = labels.get(kw.lower())
    vol = lab.get("volume") if lab else None
    return {
        "kw": kw,
        "vert": rec.get("industry", ""),
        "ch": rec.get("discovery_channel", ""),
        "verdict": rec.get("verdict_heuristic", ""),
        "gap": (rec.get("gap") or {}).get("gap_type", ""),
        "first_seen": first_seen(rec),
        "recheck_by": rec.get("recheck_by"),
        "comm": mentions,
        "commSrc": src,
        "commNorm": normalize_community(mentions, src),
        "commCollectedAt": _community_collected_at(rec),
        "vol": vol,
        "volumeStatus": volume_status,
        "communityCorroborated": rec.get("community_note") == "community-corroborated",
        "provenance": list(rec.get("provenance") or []),
    }


def _disrupt_volume_gate(rec, labels):
    """Return (allowed, volume_status) for a DISRUPT record per FR-2."""
    if rec.get("discovery_channel") != "app-store":
        return True, "n/a"
    kw = (rec.get("canonical_query") or "").lower()
    lab = labels.get(kw)
    if lab is None:
        return True, "volume-unverified"
    vol = lab.get("volume")
    if vol is not None and vol > VOLUME_FLOOR:
        return True, "verified"
    return False, "excluded-low-volume"


def _is_community_gap(rec):
    verdict = rec.get("verdict_heuristic") or ""
    if verdict.startswith("REJECT"):
        return False
    if rec.get("community_note") != "community-corroborated":
        return False
    return (rec.get("corroboration_count") or 0) >= 2


def _disrupt_rank_score(resent_frac, leader_r, star_dis=False):
    star_score = round(min(1.0, max(0.1, (4.6 - (leader_r if leader_r is not None else 4.2)) / 2.0)), 3)
    if resent_frac > 0.0:
        resent_score = round(min(1.0, max(0.0, resent_frac)), 3)
        return max(resent_score, star_score) if star_dis else resent_score
    return star_score


def _add_disrupt(disrupt_map, lapp, ms, lr, rg, rec, labels, vol_status, star_dis=False):
    key = lapp.lower()
    rg = rg or {}
    ev = _kw_evidence(rec, labels, volume_status=vol_status)
    resent_frac = float(rg.get("resent_frac") or 0.0)
    eff_lr = lr if lr is not None else rg.get("leaderR")
    rank_score = _disrupt_rank_score(resent_frac, eff_lr, star_dis=star_dis)
    if key not in disrupt_map:
        disrupt_map[key] = {
            "kind": "disrupt",
            "target": lapp,
            "market": ms or rg.get("market") or 0,
            "leaderR": eff_lr,
            "resentFrac": resent_frac,
            "cats": [c for c in ("pricing", "ads", "enshittification") if (rg.get("cat_hits") or {}).get(c)],
            "gripes": list(rg.get("gripes") or []),
            "keywords": [ev],
            "volumeStatus": vol_status,
            "rankScore": rank_score,
        }
        return
    entry = disrupt_map[key]
    entry["keywords"].append(ev)
    if (ms or 0) > (entry["market"] or 0):
        entry["market"] = ms
    if resent_frac > entry["resentFrac"]:
        entry["resentFrac"] = resent_frac
        if not entry["cats"] and rg.get("cat_hits"):
            entry["cats"] = [c for c in ("pricing", "ads", "enshittification") if (rg.get("cat_hits") or {}).get(c)]
        if not entry["gripes"] and rg.get("gripes"):
            entry["gripes"] = list(rg.get("gripes") or [])
    if rank_score > entry["rankScore"]:
        entry["rankScore"] = rank_score
    if vol_status == "verified":
        entry["volumeStatus"] = "verified"
    elif vol_status == "volume-unverified" and entry["volumeStatus"] == "n/a":
        entry["volumeStatus"] = "volume-unverified"


def _community_entry(rec, labels):
    ev = _kw_evidence(rec, labels, volume_status="n/a")
    score = ev["commNorm"] if ev["commNorm"] is not None else 0.0
    return {
        "kind": "community-gap",
        "target": rec.get("canonical_query", ""),
        "market": (rec.get("supply") or {}).get("market_size") or 0,
        "leaderR": (rec.get("supply") or {}).get("leader_rating"),
        "resentFrac": None,
        "cats": [],
        "gripes": [],
        "keywords": [ev],
        "volumeStatus": "n/a",
        "rankScore": round(score, 3),
    }


def build_queue(records_list, labels, resented, today=None):
    """Build sorted, deduplicated promotion queue entries and count excluded expired records."""
    today = today or datetime.now(UTC).date()
    disrupt_map = {}
    community_entries = []
    excluded_expired = 0
    for rec in records_list:
        if is_expired(rec, today):
            excluded_expired += 1
            continue
        ms, lr, lapp, star_dis = disruption(rec)
        rg = resented.get((lapp or "").lower()) if lapp else None
        res_flag = bool(rg and rg.get("resented"))
        resent_frac = rg.get("resent_frac") if rg else None
        qualifies_resent = bool(
            res_flag
            and not isinstance(resent_frac, bool)
            and isinstance(resent_frac, (int, float))
            and resent_frac >= RESENT_MIN
        )
        is_disrupt = bool(lapp) and (qualifies_resent or star_dis)
        if is_disrupt:
            allowed, vol_status = _disrupt_volume_gate(rec, labels)
            if allowed:
                _add_disrupt(
                    disrupt_map,
                    lapp,
                    ms,
                    lr,
                    rg if qualifies_resent else None,
                    rec,
                    labels,
                    vol_status,
                    star_dis=star_dis,
                )
            continue
        if _is_community_gap(rec):
            community_entries.append(_community_entry(rec, labels))
    entries = list(disrupt_map.values()) + community_entries
    entries.sort(key=lambda e: (-e["rankScore"], -(e.get("market") or 0), e["target"].lower()))
    return entries, excluded_expired


def _cell(text):
    return " ".join(str(text if text is not None else "—").split()).replace("|", "\\|")


def _code_span(text):
    ticks = "`"
    while ticks in text:
        ticks += "`"
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


def render_markdown(entries, today, excluded_expired):
    """Render `output/promotion-queue.md` with summary table and per-entry evidence previews."""
    lines = [
        "---",
        "status: ready-for-review",
        f"generated: {today.isoformat()}",
        f"entries: {len(entries)}",
        f"excluded_expired: {excluded_expired}",
        "---",
        "",
        f"# DemandRadar — promotion queue ({today.isoformat()})",
        "",
        f"- **Eligible entries:** {len(entries)}",
        f"- **Excluded (expired past `recheck_by`):** {excluded_expired}",
        "- **Human gate:** review an entry here, open an Ideas Discussion with its preview, and only after",
        '  it reaches Ripe run `python3 pocs/demand-radar/promote.py --target "<target>"`.',
        "",
    ]
    if not entries:
        lines.append("_No active (non-expired) entries currently meet the promotion criteria._\n")
        return "\n".join(lines)

    lines += [
        "| # | Target | Type | Score | Keywords | Vertical(s) | Volume gate | Command |",
        "|--:|---|---|--:|--:|---|---|---|",
    ]
    for i, e in enumerate(entries, 1):
        verts = ", ".join(sorted({k["vert"] for k in e["keywords"] if k["vert"]}))
        quoted_target = shlex.quote(str(e["target"]))
        cmd = _code_span(f"promote.py --target {_cell(quoted_target)}")
        lines.append(
            f"| {i} | {_cell(e['target'])} | {e['kind']} | {e['rankScore']:.3f} | "
            f"{len(e['keywords'])} | {_cell(verts)} | {e['volumeStatus']} | {cmd} |"
        )
    lines.append("")
    lines.append("## Evidence preview")
    lines.append("")
    for e in entries:
        lines.append(f"### {_cell(e['target'])} (`{e['kind']}`, score {e['rankScore']:.3f})")
        if e["kind"] == "disrupt":
            cats = ", ".join(e["cats"]) or "—"
            lines.append(
                f"- Leader resentment: **{round((e['resentFrac'] or 0) * 100)}%** ({cats}); "
                f"market {e['market'] or 0:,} ratings; leader rating {e['leaderR'] or '—'}; gate `{e['volumeStatus']}`"
            )
        kws = ", ".join(
            f"`{k['kw']}` [{k['vert']}, first_seen={k['first_seen'] or 'unknown'}, commNorm={k['commNorm']}]"
            for k in e["keywords"]
        )
        quoted_target = shlex.quote(str(e["target"]))
        lines.append(f"- Matched keywords ({len(e['keywords'])}): {kws}")
        lines.append(f"- Promote: {_code_span(f'python3 pocs/demand-radar/promote.py --target {quoted_target}')}")
        lines.append("")
    return "\n".join(lines)


def main(today=None, here=HERE):
    today = today or datetime.now(UTC).date()
    records_list = load_current(here)
    labels = load_labels(here)
    resented = _load_resented(here)
    entries, excluded_expired = build_queue(records_list, labels, resented, today=today)
    out_dir = os.path.join(here, "output")
    os.makedirs(out_dir, exist_ok=True)
    dest = os.path.join(out_dir, "promotion-queue.md")
    md = render_markdown(entries, today, excluded_expired)
    with open(dest, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"wrote {len(entries)} queue entries ({excluded_expired} expired excluded) -> {dest}")
    return entries


if __name__ == "__main__":
    main()
