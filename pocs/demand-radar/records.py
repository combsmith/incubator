"""Loading the current opportunity records for the reporting stages
(export_dashboard.py, rank_starter_list.py, promotion_queue.py, promote.py),
decay timestamps (recheck_by), community normalization, MobileAction label
merging, and atomic JSONL upserts."""

import json
import os
from datetime import date, timedelta

RECHECK_DAYS = {
    "stale": 14,
    "low-quality": 14,
    "disruption": 21,
    "nascent": 30,
    "thin": 30,
    "absent-in-store": 45,
    "served": 45,
}
# (corroborate_at, too_thin_below) — units differ wildly by source. The Hacker News and
# StackExchange cutoffs are for EXACT-PHRASE counts, set from the measured sample in
# labels/community-calibration.json (real product phrases vs. meaningless grid combinations).
COMMUNITY_THRESHOLDS = {
    "youtube": (50_000, 2_000),
    "hackernews": (50, 10),
    "stackexchange": (10, 2),
    "reddit": (10, 2),
}


# Sources whose count is only meaningful when the query was sent as an exact phrase. Metrics
# collected before that carry no `match` marker and are wildly inflated ("fuel counter": 53,314
# loose Hacker News hits, 3 for the phrase).
PHRASE_SOURCES = ("hackernews", "stackexchange", "reddit")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _key(rec):
    return rec.get("industry"), rec.get("canonical_query")


def _parse_iso_date(value):
    if isinstance(value, date):
        return value
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def compute_recheck_by(captured_iso, gap_type, disruption=False):
    """Compute ISO YYYY-MM-DD expiry date from capture date, gap_type, and disruption flag."""
    base = _parse_iso_date(captured_iso)
    if base is None:
        return None
    days = RECHECK_DAYS.get(gap_type, 30)
    if disruption:
        days = min(days, RECHECK_DAYS["disruption"])
    return (base + timedelta(days=days)).isoformat()


def is_expired(rec, today):
    """Return True when a record has a recheck_by date strictly before `today`."""
    rb = _parse_iso_date(rec.get("recheck_by"))
    ref = _parse_iso_date(today)
    if rb is None or ref is None:
        return False
    return rb < ref


def normalize_community(mentions, source):
    """Map raw per-source community mentions to a 0.0..1.0 corroboration score (3 decimals).

    Piecewise-linear anchors from COMMUNITY_THRESHOLDS:
      <= 0 -> 0.0, thin -> 0.35, corroborate -> 0.70, >= 10 * corroborate -> 1.0.
    Returns None when `mentions` is missing or non-numeric.
    """
    if mentions is None or isinstance(mentions, bool) or not isinstance(mentions, (int, float)):
        return None
    if mentions <= 0:
        return 0.0
    corr, thin = COMMUNITY_THRESHOLDS.get(source, COMMUNITY_THRESHOLDS["hackernews"])
    top = 10 * corr
    if mentions < thin:
        score = 0.35 * (mentions / thin)
    elif mentions < corr:
        score = 0.35 + 0.35 * ((mentions - thin) / (corr - thin))
    elif mentions < top:
        score = 0.70 + 0.30 * ((mentions - corr) / (top - corr))
    else:
        score = 1.0
    return round(min(1.0, max(0.0, score)), 3)


def load_labels(here):
    """Load lowercase-keyword -> MobileAction label dict from labels/mobileaction-labels.json."""
    path = os.path.join(here, "labels", "mobileaction-labels.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {lab["keyword"].lower(): lab for lab in data.get("labels", []) if lab.get("keyword")}


def apply_mobileaction_label(rec, labels):
    """Populate demand.app_store_volume from a matching MobileAction label (FR-7)."""
    if not labels:
        return rec
    kw = (rec.get("canonical_query") or "").lower()
    lab = labels.get(kw)
    if lab is None:
        return rec
    demand = dict(rec.get("demand") or {})
    demand["app_store_volume"] = lab.get("volume")
    return {**rec, "demand": demand}


def load_resented_apps(here):
    """Load lowercased leader app names marked `resented: True` in output/resented.json."""
    path = os.path.join(here, "output", "resented.json")
    if not os.path.exists(path):
        return set()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return set()
    if not isinstance(data, dict):
        return set()
    return {k.lower() for k, v in data.items() if isinstance(v, dict) and v.get("resented") is True}


def _ensure_recheck_by(rec, resented_apps=None):
    captured = rec.get("captured_at") or rec.get("first_seen")
    gap_type = (rec.get("gap") or {}).get("gap_type")
    is_disrupt = bool((rec.get("supply") or {}).get("disruption"))
    if not is_disrupt and resented_apps:
        from export_dashboard import disruption

        lapp = disruption(rec)[2]
        if lapp and lapp.lower() in resented_apps:
            is_disrupt = True
    existing = rec.get("recheck_by")
    if existing and not is_disrupt:
        return rec
    rb = compute_recheck_by(captured, gap_type, disruption=is_disrupt)
    if rb is None:
        return rec
    if not existing or (is_disrupt and rb < existing):
        return {**rec, "recheck_by": rb}
    return rec


def _overlay_newer_base(r, e):
    """Keep fresh supply/decay fields from `r` while carrying over prior community evidence from `e`."""
    merged = dict(r)
    fs = r.get("first_seen") or e.get("first_seen")
    if fs:
        merged["first_seen"] = fs
    e_cm = (e.get("demand") or {}).get("community_metric")
    if e_cm is not None:
        demand = dict(merged.get("demand") or {})
        demand["community_metric"] = e_cm
        merged["demand"] = demand
    comm_prov = [p for p in (e.get("provenance") or []) if p.get("mechanism") == "community-sizing"]
    if comm_prov:
        base_prov = [p for p in (merged.get("provenance") or []) if p.get("mechanism") != "community-sizing"]
        merged["provenance"] = base_prov + comm_prov
    if not (r.get("verdict_heuristic") or "").startswith("CANDIDATE"):
        return merged
    mentions = e_cm.get("mentions") if isinstance(e_cm, dict) else None
    has_numeric_mentions = isinstance(mentions, (int, float)) and not isinstance(mentions, bool)
    if r.get("discovery_channel") == "community" and has_numeric_mentions:
        corr, thin = COMMUNITY_THRESHOLDS.get(e_cm.get("source", ""), COMMUNITY_THRESHOLDS["hackernews"])
        if mentions >= corr:
            nv, note = "CANDIDATE", "community-corroborated"
        elif mentions < thin:
            nv, note = "REJECT", "community-too-thin"
        else:
            nv, note = "WATCH", "community-weak"
        merged["verdict_heuristic"] = nv
        merged["community_note"] = note
        merged["corroboration_count"] = 2
        return merged
    if not e.get("community_note"):
        return merged
    merged["community_note"] = e["community_note"]
    if "corroboration_count" in e:
        merged["corroboration_count"] = e["corroboration_count"]
    if e.get("verdict_heuristic"):
        merged["verdict_heuristic"] = e["verdict_heuristic"]
    return merged


def _is_loose(rec):
    cm = (rec.get("demand") or {}).get("community_metric") or {}
    return cm.get("mentions") is not None and cm.get("source") in PHRASE_SOURCES and cm.get("match") != "phrase"


def drop_loose_counts(rows, base_rows):
    """Remove community counts that were not exact-phrase counts, and the verdicts they decided.

    The verdict falls back to the supply verdict in `base_rows` ({(industry, query): record});
    without one, a verdict that a loose count decided becomes the unverified CANDIDATE*.
    A dropped record has no metric, so enrich_community counts it again."""
    out = []
    for r in rows:
        if not _is_loose(r):
            out.append(r)
            continue
        clean = {k: v for k, v in r.items() if k not in ("community_note", "corroboration_count")}
        clean["demand"] = {**r["demand"], "community_metric": None}
        if "provenance" in r:
            clean["provenance"] = [p for p in r["provenance"] or [] if p.get("mechanism") != "community-sizing"]
        if r.get("community_note"):
            clean["verdict_heuristic"] = (base_rows.get(_key(r)) or {}).get("verdict_heuristic") or "CANDIDATE*"
        out.append(clean)
    return out


def merge(base, enriched):
    """Every record in `base`, each replaced by its copy in `enriched` when it has one.

    The enriched copy is a rewrite from an earlier run, so it may predate the base row's
    first_seen stamp or a newer recheck upsert: first_seen is carried over, and when `base`
    has a strictly newer `captured_at`, fresh supply/decay fields win while prior community
    evidence is preserved."""
    if not os.path.exists(enriched):
        return _read(base)
    enriched_rows = _read(enriched)
    if not os.path.exists(base):
        return enriched_rows
    by_key = {_key(r): r for r in enriched_rows}
    out = []
    for r in _read(base):
        e = by_key.get(_key(r))
        if e is None:
            out.append(r)
        elif (r.get("captured_at") or "") > (e.get("captured_at") or ""):
            out.append(_overlay_newer_base(r, e))
        elif "first_seen" not in e and "first_seen" in r:
            out.append({**e, "first_seen": r["first_seen"]})
        else:
            out.append(e)
    return out


def load_current(here):
    """Every record scored so far, each in its most enriched form, with recheck_by backfilled
    and MobileAction volume labels merged into demand.app_store_volume (FR-5, FR-7).

    output/records.jsonl is appended to by every supply batch; output/records.enriched.jsonl
    is a full rewrite from the last *successful* enrichment. Reading only the enriched file
    would hide records appended after an enrichment that failed or was skipped, so start from
    the base file and overlay the enriched copy of each record that has one."""
    base = os.path.join(here, "output", "records.jsonl")
    rows = merge(base, os.path.join(here, "output", "records.enriched.jsonl"))
    rows = drop_loose_counts(rows, {_key(r): r for r in _read(base)} if os.path.exists(base) else {})
    labels = load_labels(here)
    resented_apps = load_resented_apps(here)
    return [apply_mobileaction_label(_ensure_recheck_by(r, resented_apps), labels) for r in rows]


def first_seen(rec):
    """The date a record entered the board: its stamp, else the day it was scored (extract
    never re-scores, so captured_at is the first sighting for records older than the stamp)."""
    return rec.get("first_seen") or (rec.get("captured_at") or "")[:10] or None


def write_jsonl_atomic(path, rows):
    """Atomically write JSONL rows via a sibling .tmp file and os.replace."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    os.replace(tmp, path)


def upsert_jsonl(path, new_rows):
    """Replace existing (industry, canonical_query) rows in `path` atomically, appending new ones.

    Preserves each existing row's original `first_seen` date when a re-scored row arrives.
    """
    existing = _read(path) if os.path.exists(path) else []
    replacements = {_key(r): r for r in new_rows}
    out = []
    seen = set()
    for row in existing:
        k = _key(row)
        if k in replacements:
            updated = dict(replacements[k])
            original = first_seen(row)
            if original:
                updated["first_seen"] = original
            out.append(updated)
            seen.add(k)
        else:
            out.append(row)
    for row in new_rows:
        k = _key(row)
        if k not in seen:
            out.append(dict(replacements[k]))
            seen.add(k)
    write_jsonl_atomic(path, out)
    return len(new_rows)


def stamp_first_seen(path, today):
    """Give every record in `path` a first_seen date (YYYY-MM-DD); return how many were
    stamped. Records that already carry one keep it, so the stamp is set exactly once."""
    if not os.path.exists(path):
        return 0
    rows = _read(path)
    n = 0
    for r in rows:
        if not r.get("first_seen"):
            r["first_seen"] = first_seen(r) or today.isoformat()
            n += 1
    if n:
        write_jsonl_atomic(path, rows)
    return n
