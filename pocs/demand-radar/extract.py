#!/usr/bin/env python3
"""
DemandRadar — supply-signal extractor (spike; scale build).

Scripted, headless, ZERO-SECRET implementation of the load-bearing *free* layer
(#44 schema v3): supply-quality / gap detection via Apple's public iTunes Search
API (no auth). Scores each candidate idea and emits an `opportunity_record`.

Scale features:
  * reads output/keywords.jsonl (from generate_keywords.py) — 10k+ candidates.
  * concurrent workers (ThreadPoolExecutor) with polite jitter + backoff.
  * RESUMABLE: skips keywords already in output/records.jsonl; streams new records
    to disk as they complete, so an interrupted/throttled run just continues.

Usage:
  python extract.py --source priority --workers 2   # output/keywords.priority.jsonl
  python extract.py --source all --workers 6        # output/keywords.jsonl (10k+)
  python extract.py                                 # keyword-groups.json (small mode)
"""

import argparse
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime

from errors import StageError, ThrottleError, run_cli
from generate_keywords import TOOLS
from records import compute_recheck_by, upsert_jsonl

ITUNES_SEARCH = "https://itunes.apple.com/search"
UA = "DemandRadar-spike/0.4 (+combsmith/incubator; research)"
HERE = os.path.dirname(os.path.abspath(__file__))
# Fixed data locations. Deliberately NOT CLI options: a path taken from argv would flow into
# open()/makedirs (path injection). The CLI picks a keyword SOURCE by name (--source); callers
# that need other locations (tests, pipeline.py) pass paths to run() directly.
GROUPS_PATH = os.path.join(HERE, "keyword-groups.json")
KEYWORDS_PATH = os.path.join(HERE, "output", "keywords.jsonl")
PRIORITY_PATH = os.path.join(HERE, "output", "keywords.priority.jsonl")
OUT_PATH = os.path.join(HERE, "output", "records.jsonl")
CREDIBLE_MIN_RATINGS = 50
TOP_N = 8
STOP = {"app", "apps", "the", "for", "best", "free", "pro", "plus", "with", "your"}
RELEVANCE_THRESHOLD = 0.6
# Words that say what KIND of tool a keyword asks for, not what it is about.
TOOL_WORDS = set(TOOLS) | {"maker", "keeper", "alternative", "diary"}
# A description is about the subject when it says so early on, or more than once; one late mention
# ("...gardening, canning, camping") is a passing reference.
SUBJECT_EARLY_WORDS = 100
SUBJECT_MIN_MENTIONS = 2
WORD_ENDINGS = {"s", "es", "ed", "er", "ers", "ing", "ings"}
# Stamped on supply data matched by subject. Data without it may name a leader that only shares the
# tool word ("cbt calculator" -> a plain calculator); export_dashboard.disruption() re-checks it.
MATCH_RULE = "subject"


# Cross-domain App Store genres that should not satisfy a vertical unless the query asks for them.
INCOMPATIBLE_GENRES = {
    "mental-wellness": ("utilities", "finance", "shopping", "food & drink", "navigation", "sports", "developer tools"),
    "faith-spiritual": ("utilities", "finance", "shopping", "food & drink", "navigation", "sports", "developer tools"),
    "finance-money": ("health & fitness", "food & drink", "sports", "photo & video", "games", "music"),
    "finance-personal": ("health & fitness", "food & drink", "sports", "photo & video", "games", "music"),
    "collectors-hobbies": ("finance", "health & fitness", "food & drink", "navigation", "medical"),
    "tabletop-ttrpg": ("sports", "finance", "health & fitness", "food & drink", "navigation", "medical", "shopping"),
    "gaming-companions": ("sports", "finance", "health & fitness", "food & drink", "navigation", "medical", "shopping"),
    "music-audio": ("finance", "health & fitness", "food & drink", "navigation", "medical", "sports"),
    "pets-animals": ("finance", "developer tools", "music", "photo & video"),
    "pets": ("finance", "developer tools", "music", "photo & video"),
}
GENRE_EXCEPTIONS = {
    "utilities": {"calculator", "calc", "converter", "timer", "scanner", "widget"},
    "finance": {"budget", "expense", "finance", "money", "tax", "invoice", "ledger", "price", "cost"},
    "health & fitness": {"health", "fitness", "workout", "calorie", "sleep", "meditation", "breath", "step"},
    "food & drink": {"food", "meal", "recipe", "cook", "diet", "calorie", "grocery", "sourdough"},
    "entertainment": {"ticket", "tickets", "movie", "music", "stream", "show", "event", "concert"},
    "sports": {"sport", "dive", "scuba", "golf", "tennis", "swim", "bike", "hike"},
}
CALC_ALLOWED_VERTICALS = {
    "everyday-utilities",
    "finance-money",
    "finance-personal",
    "student-education",
    "student-tools",
    "productivity-work",
    "small-business",
    "home-diy",
}
_TICKETING_WORDS = {"ticket", "tickets", "seat", "concert", "stubhub", "ticketmaster"}
_last_throttled = threading.local()


def _now():
    return datetime.now(UTC)


# --- global rate limiter (Apple Search API ~20-30/min; over that => throttle+empty) ---
_pace_lock = threading.Lock()
_next_at = [0.0]
_min_interval = [2.0]  # seconds between calls; set from --rate
_jitter = secrets.SystemRandom()  # retry-backoff jitter (OS entropy; no seeded PRNG to reason about)


def pace():
    with _pace_lock:
        now = time.time()
        wait = max(0.0, _next_at[0] - now)
        _next_at[0] = max(now, _next_at[0]) + _min_interval[0]
    if wait > 0:
        time.sleep(wait)


def fetch(term, country="us", limit=20, entity="software", retries=4):
    _last_throttled.value = False
    _last_throttled.code = None
    params = urllib.parse.urlencode({"term": term, "country": country, "entity": entity, "limit": limit})
    url = f"{ITUNES_SEARCH}?{params}"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8")).get("results", []), True
        except Exception as e:  # noqa: BLE001 — network blip: backoff and retry
            # 403/429 is Apple's throttle/ban, not a blip: retrying only sends more requests
            # into an active ban. Fail this keyword now and let the runner abort immediately.
            banned = isinstance(e, urllib.error.HTTPError) and e.code in (403, 429)
            if banned:
                _last_throttled.value = True
                _last_throttled.code = e.code
                return [], False
            if attempt == retries - 1:
                return [], False
            time.sleep(2.0 * (attempt + 1) + _jitter.random())
    return [], False


def fetch_result(term, country="us", limit=20, entity="software", retries=4):
    """Fetch wrapper returning (results, ok, throttled) for callers that inspect throttle state."""
    results, ok = fetch(term, country=country, limit=limit, entity=entity, retries=retries)
    return results, ok, bool(getattr(_last_throttled, "value", False))


def days_since(iso):
    if not iso:
        return None
    try:
        return (_now() - datetime.fromisoformat(iso.replace("Z", "+00:00"))).days
    except Exception:  # noqa: BLE001
        return None


def _words(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def content_tokens(term):
    """The keyword's words without filler. Short words stay: in "cbt calculator" or "mod timer" the
    short word is the whole subject."""
    return [w for w in _words(term) if w not in STOP and len(w) >= 2]


def subject_tokens(term):
    """What the keyword is about: its content words without a trailing tool word."""
    toks = content_tokens(term)
    return toks[:-1] if len(toks) > 1 and toks[-1] in TOOL_WORDS else toks


def subject_key(term):
    """One key for every wording of an idea: "mood tracker" and "mood log" are both "mood"."""
    return " ".join(subject_tokens(term))


def _same_word(a, b):
    """Equal, or one is the other plus a grammatical ending ("recipe"/"recipes",
    "mirror"/"mirroring"). A shared start is not enough: "watermark" is not "water"."""
    short, long = sorted((a, b), key=len)
    if a == b or long == short + "s":
        return True
    return len(short) >= 4 and long.startswith(short) and long[len(short) :] in WORD_ENDINGS


def _in_words(token, words):
    return any(_same_word(token, w) for w in words)


def subject_in_name(term, name):
    """Every subject word of `term` appears in the app name."""
    subject, words = subject_tokens(term), _words(name)
    return bool(subject) and all(_in_words(t, words) for t in subject)


def _described(token, desc_words):
    hits = [i for i, w in enumerate(desc_words) if _same_word(token, w)]
    return len(hits) >= SUBJECT_MIN_MENTIONS or bool(hits and hits[0] < SUBJECT_EARLY_WORDS)


def about_subject(term, app):
    """Every subject word of `term` is in the app's name, or its description is about it."""
    name, desc = _words(app.get("trackName")), _words(app.get("description"))
    return all(_in_words(t, name) or _described(t, desc) for t in subject_tokens(term))


def _word_set(text):
    return set(_words(text))


def relevance_score(term, app):
    toks = content_tokens(term)
    if not toks:
        return 1.0
    # Word-boundary match (not substring) so 'counter' no longer matches 'encounter'
    # and admits an unrelated app: tokenize name/description and compare whole tokens.
    name = _word_set(app.get("trackName"))
    desc = _word_set(app.get("description"))
    score = sum(1.0 if _in_words(t, name) else 0.6 if _in_words(t, desc) else 0.0 for t in toks)
    return score / len(toks)


def is_relevant(term, app):
    """Enough of the keyword matches AND the app is about its subject. The score alone let a plain
    calculator with "subscription" in its fine print answer "subscription calculator"."""
    return relevance_score(term, app) >= RELEVANCE_THRESHOLD and about_subject(term, app)


def _genre_allowed_by_query(genre, query_words):
    exc = GENRE_EXCEPTIONS.get(genre)
    return bool(exc and (query_words & exc))


def genre_compatible(vertical, term, app):
    """Reject clear cross-domain App Store genre collisions while preserving legacy records.

    Missing/empty primaryGenreName/genre always returns True for backward compatibility.
    """
    genre = (app.get("primaryGenreName") or app.get("genre") or "").strip().lower()
    if not genre:
        return True
    query_words = _word_set(term)
    name_words = _word_set(app.get("trackName") or app.get("app"))
    if genre == "utilities" and "calculator" in name_words and vertical not in CALC_ALLOWED_VERTICALS:
        return bool(query_words & {"calc", "calculator"})
    if (
        vertical in ("tabletop-ttrpg", "gaming-companions")
        and genre == "entertainment"
        and (name_words & _TICKETING_WORDS)
        and not _genre_allowed_by_query(genre, query_words)
    ):
        return False
    blocked = INCOMPATIBLE_GENRES.get(vertical or "", ())
    if genre in blocked and not _genre_allowed_by_query(genre, query_words):
        return False
    return True


def _top_app_entry(app):
    entry = {
        "app": app.get("trackName"),
        "seller": app.get("sellerName"),
        "id": app.get("trackId"),
        "rating": app.get("averageUserRating"),
        "rating_count": app.get("userRatingCount"),
        "last_updated_days": days_since(app.get("currentVersionReleaseDate")),
        "price": app.get("formattedPrice"),
    }
    if app.get("primaryGenreName"):
        entry["genre"] = app["primaryGenreName"]
    return entry


def gap_verdict(gap_type, satisfaction, supply_confidence):
    """The verdict of the gap lens alone, before the disruption lens can override it."""
    if gap_type in ("absent-in-store", "nascent", "stale", "low-quality") and satisfaction in ("none", "low"):
        return "CANDIDATE" if supply_confidence != "low" else "CANDIDATE*"
    if satisfaction == "medium" or gap_type == "thin":
        return "WATCH"
    return "REJECT"


def analyze(term, results, discovery_channel=None, vertical=None):
    top = results[:TOP_N]
    relevant = [a for a in top if is_relevant(term, a) and genre_compatible(vertical, term, a)]
    credible = [a for a in relevant if (a.get("userRatingCount") or 0) >= CREDIBLE_MIN_RATINGS]
    rs = [a.get("averageUserRating") or 0 for a in credible]
    br = round(max(rs), 2) if rs else None
    ds = [d for a in credible if (d := days_since(a.get("currentVersionReleaseDate"))) is not None]
    fresh = min(ds) if ds else None
    n_credible, n_relevant = len(credible), len(relevant)

    if n_credible == 0:
        satisfaction = "none"
    elif br >= 4.5 and fresh is not None and fresh <= 180 and n_credible >= 2:
        satisfaction = "high"
    elif br >= 4.0 and fresh is not None and fresh <= 365:
        satisfaction = "medium"
    else:
        satisfaction = "low"

    if n_relevant == 0:
        gap_type = "absent-in-store"
    elif n_credible == 0:
        gap_type = "nascent"
    elif fresh is not None and fresh > 365:
        gap_type = "stale"
    elif br is not None and br < 3.5:
        gap_type = "low-quality"
    elif satisfaction == "high":
        gap_type = "served"
    else:
        gap_type = "thin"

    if n_credible >= 8:
        competition = "high"
    elif n_credible >= 3:
        competition = "medium"
    else:
        competition = "low"
    if discovery_channel == "community":
        supply_confidence = "low"
    elif n_relevant == 0 and len(results) > 0:
        supply_confidence = "low"
    else:
        supply_confidence = "medium"

    verdict = gap_verdict(gap_type, satisfaction, supply_confidence)

    # --- DISRUPTION LENS: proven market (high usage) + beatable leader (mediocre rating).
    # The opposite of the gap lens — a crowded, hated category (Quizlet/Splitwise-style) is a
    # target, not a reject. market_size = review count of the most-used RELEVANT incumbent. ---
    market_size = max((a.get("userRatingCount") or 0) for a in relevant) if relevant else 0
    leader = max(relevant, key=lambda a: a.get("userRatingCount") or 0) if relevant else None
    leader_rating = round(leader.get("averageUserRating"), 2) if leader and leader.get("averageUserRating") else None
    disruption = market_size >= 8000 and leader_rating is not None and 1.0 < leader_rating <= 4.2
    if disruption:
        verdict = "DISRUPT"  # override so proven-but-hated markets surface instead of REJECTing as "served"

    return {
        "results_total": len(results),
        "relevant_incumbents": n_relevant,
        "credible_incumbents": n_credible,
        "best_existing_rating": br,
        "freshest_incumbent_days": fresh,
        "best_existing_satisfaction": satisfaction,
        "gap_type": gap_type,
        "competition_intensity": competition,
        "market_size": market_size,
        "leader_rating": leader_rating,
        "disruption": disruption,
        "supply_confidence": supply_confidence,
        "verdict": verdict,
        "top_apps": [_top_app_entry(a) for a in top],
    }


def to_record(group, term, signal, captured_at):
    slug = term.lower().replace(" ", "-")
    return {
        "opportunity_id": f"og_{captured_at[:7].replace('-', '_')}_{group['name']}_{slug}",
        "canonical_query": term,
        "industry": group["name"],
        "vertical_dynamics": group.get("vertical_dynamics"),
        "discovery_channel": group.get("discovery_channel"),
        "captured_at": captured_at,
        # the day this opportunity first entered the records (extract never re-scores, so
        # this is set once); the board's "New this week" filter keys on it
        "first_seen": captured_at[:10],
        "recheck_by": compute_recheck_by(captured_at, signal["gap_type"], disruption=signal["disruption"]),
        "gap": {"gap_type": signal["gap_type"]},
        "demand": {
            "app_store_volume": None,
            "web_search_volume": None,
            "community_metric": None,
            "collection_method": "itunes-search-api (supply-only)",
        },
        "supply": {
            "match_rule": MATCH_RULE,
            "solution_exists": signal["relevant_incumbents"] > 0,
            "best_existing_satisfaction": signal["best_existing_satisfaction"],
            "best_existing_rating": signal["best_existing_rating"],
            "freshest_incumbent_days": signal["freshest_incumbent_days"],
            "competition_intensity": signal["competition_intensity"],
            "relevant_incumbents": signal["relevant_incumbents"],
            "credible_incumbents": signal["credible_incumbents"],
            "market_size": signal["market_size"],
            "leader_rating": signal["leader_rating"],
            "disruption": signal["disruption"],
            "supply_confidence": signal["supply_confidence"],
            # persist all TOP_N (not just 5) so a leader ranked 6th-8th stays
            # available to resented_giants.py's market-leader lookup.
            "solutions": signal["top_apps"],
        },
        "verdict_heuristic": signal["verdict"],
        "provenance": [{"mechanism": "supply-mapping", "source": "itunes-search-api", "collected_at": captured_at}],
        "downstream": {"score": None, "rank": None, "market_research": None, "dedup_verdict": None},
    }


def load_keywords(path):
    by_vert = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            k = json.loads(line)
            by_vert.setdefault(k["vertical"], []).append(
                {
                    "name": k["vertical"],
                    "discovery_channel": k.get("discovery_channel"),
                    "vertical_dynamics": k.get("vertical_dynamics"),
                    "keyword": k["keyword"],
                }
            )
    # round-robin interleave across verticals so any partial run covers all 25
    recs, lists = [], list(by_vert.values())
    if not lists:  # empty keyword file -> zero records (don't call max() on an empty seq)
        return recs
    for i in range(max(len(v) for v in lists)):
        for v in lists:
            if i < len(v):
                recs.append(v[i])
    return recs


def load_groups_json(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    recs = []
    for g in cfg["groups"]:
        for kw in g["keywords"]:
            recs.append(
                {
                    "name": g["name"],
                    "discovery_channel": g.get("discovery_channel"),
                    "vertical_dynamics": g.get("vertical_dynamics"),
                    "keyword": kw,
                }
            )
    return recs, cfg.get("store", "us")


def _record_failure(counts, abort, is_throttle, code, throttle_info):
    counts["fail"] += 1
    if is_throttle and not abort.is_set():
        throttle_info["hit"] = True
        throttle_info["code"] = code
        abort.set()
        print(
            f"  ~~ throttle breaker (HTTP {code}): ABORTING batch immediately; "
            f"{counts['ok']} scored this batch, pending preserved for next cooldown ~~",
            flush=True,
        )
    elif counts["consec"] >= 15 and not abort.is_set():
        abort.set()
        print(
            f"  ~~ breaker: ABORTING batch after {counts['fail']} fails (15 consecutive); "
            f"{counts['ok']} scored this batch, pending preserved for next cooldown ~~",
            flush=True,
        )


def _execute_batch(pending, workers, limit, country, captured_at, write_fn):
    lock = threading.Lock()
    counts = {"ok": 0, "fail": 0, "n": 0, "consec": 0}
    abort = threading.Event()
    throttle_info = {"hit": False, "code": None}

    def work(kw):
        if abort.is_set():
            return False
        pace()
        if abort.is_set():  # re-check: breaker may have tripped while this worker was pacing
            return False
        _last_throttled.value = False
        _last_throttled.code = None
        try:
            results, ok = fetch(kw["keyword"], country=country, limit=limit)
            is_throttle = bool(getattr(_last_throttled, "value", False))
            code = getattr(_last_throttled, "code", None)
        except ThrottleError as e:
            results, ok, is_throttle, code = [], False, True, str(e)
        with lock:
            counts["n"] += 1
            counts["consec"] = 0 if ok else counts["consec"] + 1
            if not ok:
                _record_failure(counts, abort, is_throttle, code, throttle_info)
                return False
            sig = analyze(
                kw["keyword"],
                results,
                discovery_channel=kw.get("discovery_channel"),
                vertical=kw.get("name"),
            )
            rec = to_record(kw, kw["keyword"], sig, captured_at)
            write_fn(rec)
            counts["ok"] += 1
            if counts["ok"] % 100 == 0:
                print(f"  {counts['ok']} scored / {counts['fail']} fail  ({kw['keyword']})", flush=True)
        return True

    with ThreadPoolExecutor(max_workers=workers) as ex:
        # Read every result: an exception inside work() must fail the stage, not vanish
        # with its future and leave records silently unwritten.
        for fut in as_completed([ex.submit(work, k) for k in pending]):
            fut.result()
    return counts, abort.is_set(), throttle_info


def _raise_if_aborted(aborted, counts, throttle_info):
    if not aborted:
        return
    if throttle_info["hit"]:
        raise ThrottleError(
            f"iTunes throttle (HTTP {throttle_info['code']}): batch aborted immediately after "
            f"{counts['fail']} failed fetch(es) ({counts['ok']} scored; the rest stay pending for a later run)"
        )
    raise StageError(
        f"iTunes fetches kept failing (throttle/ban or network outage): batch aborted after "
        f"{counts['fail']} failed fetches ({counts['ok']} scored; the rest stay pending for a later run)"
    )


def recheck(targets, out_path=OUT_PATH, workers=2, limit=20, rate=18.0, country="us", rescored_out=None):
    """Re-score an explicit list of expired records and atomically upsert them into out_path."""
    _min_interval[0] = 60.0 / max(1.0, rate)
    pending = [
        {
            "name": r["industry"],
            "keyword": r["canonical_query"],
            "discovery_channel": r.get("discovery_channel"),
            "vertical_dynamics": r.get("vertical_dynamics"),
        }
        for r in targets
        if r.get("industry") and r.get("canonical_query")
    ]
    if not pending:
        return {"ok": 0, "fail": 0, "n": 0, "consec": 0}
    captured_at = _now().strftime("%Y-%m-%dT%H:%M:%SZ")
    rescored = []
    counts, aborted, throttle_info = _execute_batch(pending, workers, limit, country, captured_at, rescored.append)
    if rescored:
        upsert_jsonl(out_path, rescored)
        if rescored_out is not None:
            rescored_out.extend(rescored)
    _raise_if_aborted(aborted, counts, throttle_info)
    print(f"RECHECK DONE. refreshed {counts['ok']} records ({counts['fail']} failed) -> {out_path}", flush=True)
    return counts


def run(
    keywords_path=None,
    config_path=GROUPS_PATH,
    out_path=OUT_PATH,
    workers=3,
    limit=20,
    max_n=0,
    rate=20.0,
    country="us",
):
    """Score pending keywords and append records to out_path. keywords_path=None => small
    mode (keyword-groups.json, which also supplies the store country). max_n=0 => no cap."""
    if max_n < 0:
        raise StageError(f"--max must be >= 0 (got {max_n})")
    _min_interval[0] = 60.0 / max(1.0, rate)

    if keywords_path:
        kwrecs = load_keywords(keywords_path)
    else:
        kwrecs, country = load_groups_json(config_path)

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    # RESUME: skip keywords already scored. Key on (industry, canonical_query): the same
    # phrase recurs across verticals (e.g. "medication tracker" in pets vs. seniors) as a
    # DISTINCT opportunity, so a keyword-only key would skip the second vertical's record.
    done = set()
    if os.path.exists(out_path):
        try:
            with open(out_path, encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                        done.add((rec["industry"], rec["canonical_query"]))
                    except Exception:  # noqa: BLE001
                        pass
        except OSError as e:
            raise StageError(f"Error reading existing records from {out_path}: {e}") from e
    pending = [k for k in kwrecs if (k["name"], k["keyword"]) not in done]
    if max_n:
        pending = pending[:max_n]
    captured_at = _now().strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"total={len(kwrecs)} done={len(done)} pending={len(pending)} workers={workers}", flush=True)

    with open(out_path, "a", encoding="utf-8") as out_f:

        def write_row(rec):
            out_f.write(json.dumps(rec) + "\n")
            out_f.flush()

        counts, aborted, throttle_info = _execute_batch(pending, workers, limit, country, captured_at, write_row)
    _raise_if_aborted(aborted, counts, throttle_info)
    print(
        f"DONE. wrote {counts['ok']} records ({counts['fail']} failed fetches left pending) -> {out_path}", flush=True
    )
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--source",
        choices=["groups", "priority", "all"],
        default="groups",
        help="keyword set: groups=keyword-groups.json (small), priority=output/keywords.priority.jsonl, "
        "all=output/keywords.jsonl",
    )
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--max", type=int, default=0)
    ap.add_argument("--rate", type=float, default=20.0, help="max iTunes calls/min (Apple throttles ~>30; stay 20–30)")
    ap.add_argument("--country", default="us")
    args = ap.parse_args()
    # Map the source NAME to a fixed path (never build a path from the argument's text).
    if args.source == "priority":
        keywords_path = PRIORITY_PATH
    elif args.source == "all":
        keywords_path = KEYWORDS_PATH
    else:
        keywords_path = None
    run_cli(
        run,
        keywords_path=keywords_path,
        workers=args.workers,
        limit=args.limit,
        max_n=args.max,
        rate=args.rate,
        country=args.country,
    )


if __name__ == "__main__":
    main()
