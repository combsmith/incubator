#!/usr/bin/env python3
"""DemandRadar v2 — OSS / developer / self-hosted ecosystem signal extractor.

Stdlib-only, zero required secrets (optional `GITHUB_TOKEN` raises rate limits), paced,
and aborts immediately on HTTP 403/429 with `ThrottleError`.

Queries GitHub Search API for:
  1. High-upvote open feature requests across self-hosted/developer topics.
  2. Stale OSS giants (`stars:>1000`, `pushed:<cutoff>`, filtered client-side to `open_issues_count > 50`).

Writes `output/oss-opportunities.jsonl` and `output/oss-opportunities.md`.
"""

import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta

from errors import ThrottleError, run_cli
from records import compute_recheck_by, write_jsonl_atomic

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output")
JSONL_PATH = os.path.join(OUT, "oss-opportunities.jsonl")
MD_PATH = os.path.join(OUT, "oss-opportunities.md")
API_BASE = "https://api.github.com"
UA = "DemandRadar-v2 (+combsmith/incubator; research)"
TOPICS = ("sync", "backup", "cli", "mcp", "beancount", "immich", "github-actions")

_pace_lock = threading.Lock()
_next_at = [0.0]
_min_interval = [2.0]


def pace():
    with _pace_lock:
        now = time.time()
        wait_s = max(0.0, _next_at[0] - now)
        _next_at[0] = max(now, _next_at[0]) + _min_interval[0]
    if wait_s > 0:
        time.sleep(wait_s)


def _headers(token=None):
    hdrs = {
        "User-Agent": UA,
        "Accept": "application/vnd.github+json",
    }
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    return hdrs


def _fetch_json(path, params, token=None):
    pace()
    url = f"{API_BASE}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=_headers(token))
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise ThrottleError(f"GitHub Search throttled (HTTP {e.code}) on {path}") from e
        raise


def _issue_to_record(topic, item, captured_at):
    reactions = item.get("reactions") or {}
    plus_one = reactions.get("+1")
    upvotes = int(plus_one if plus_one is not None else reactions.get("total_count") or 0)
    title = item.get("title") or ""
    repo_url = item.get("repository_url") or ""
    repo_name = "/".join(repo_url.rstrip("/").split("/")[-2:]) if "/" in repo_url else topic
    return {
        "opportunity_id": f"oss_issue_{topic}_{item.get('id', 0)}",
        "canonical_query": f"{repo_name}: {title}"[:120],
        "industry": topic,
        "discovery_channel": "oss-ecosystem",
        "captured_at": captured_at,
        "first_seen": captured_at[:10],
        "recheck_by": compute_recheck_by(captured_at, "nascent"),
        "gap": {"gap_type": "nascent"},
        "demand": {
            "app_store_volume": None,
            "web_search_volume": None,
            "community_metric": {
                "source": "github-issues",
                "mentions": upvotes,
                "comments": int(item.get("comments") or 0),
                "url": item.get("html_url"),
                "collected_at": captured_at,
            },
            "collection_method": "github-search-issues",
        },
        "supply": {
            "solution_exists": False,
            "competition_intensity": "low",
            "relevant_incumbents": 0,
            "credible_incumbents": 0,
            "market_size": upvotes,
            "disruption": False,
            "solutions": [{"app": repo_name, "url": item.get("html_url"), "rating_count": upvotes}],
        },
        "verdict_heuristic": "CANDIDATE" if upvotes >= 25 else "WATCH",
        "provenance": [
            {"mechanism": "oss-feature-request", "source": "github-search-issues", "collected_at": captured_at}
        ],
    }


def _repo_to_record(item, captured_at):
    stars = int(item.get("stargazers_count") or 0)
    issues = int(item.get("open_issues_count") or 0)
    name = item.get("full_name") or item.get("name") or "unknown"
    return {
        "opportunity_id": f"oss_stale_{name.replace('/', '_')}",
        "canonical_query": f"{name} alternative",
        "industry": (item.get("language") or "oss").lower(),
        "discovery_channel": "oss-ecosystem",
        "captured_at": captured_at,
        "first_seen": captured_at[:10],
        "recheck_by": compute_recheck_by(captured_at, "stale", disruption=True),
        "gap": {"gap_type": "stale"},
        "demand": {
            "app_store_volume": None,
            "web_search_volume": None,
            "community_metric": {
                "source": "github-repos",
                "mentions": stars,
                "open_issues": issues,
                "url": item.get("html_url"),
                "collected_at": captured_at,
            },
            "collection_method": "github-search-repositories",
        },
        "supply": {
            "solution_exists": True,
            "competition_intensity": "low",
            "relevant_incumbents": 1,
            "credible_incumbents": 1,
            "market_size": stars,
            "disruption": True,
            "solutions": [{"app": name, "url": item.get("html_url"), "rating_count": stars}],
        },
        "verdict_heuristic": "DISRUPT",
        "provenance": [{"mechanism": "oss-stale-giant", "source": "github-search-repos", "collected_at": captured_at}],
    }


def _cell(text):
    return " ".join(str(text if text is not None else "—").split()).replace("|", "\\|")


def render_markdown(records_list, today):
    lines = [
        f"# DemandRadar v2 — OSS ecosystem opportunities ({today.isoformat()})",
        "",
        f"Discovered **{len(records_list)}** developer / self-hosted signal(s).",
        "",
    ]
    if not records_list:
        lines.append("_No OSS signals collected._\n")
        return "\n".join(lines)
    lines += [
        "| # | Opportunity | Topic / Lang | Verdict | Signal | Mechanism |",
        "|--:|---|---|---|--:|---|",
    ]
    for i, r in enumerate(records_list, 1):
        cm = (r.get("demand") or {}).get("community_metric") or {}
        prov = (r.get("provenance") or [{}])[0].get("mechanism", "—")
        lines.append(
            f"| {i} | {_cell(r.get('canonical_query'))} | {_cell(r.get('industry'))} | "
            f"{r.get('verdict_heuristic', '')} | {cm.get('mentions', 0)} | {prov} |"
        )
    lines.append("")
    return "\n".join(lines)


def run(
    topics=TOPICS,
    per_topic=5,
    stale_days=365,
    out_jsonl=JSONL_PATH,
    out_md=MD_PATH,
    today=None,
    token=None,
    rate=15.0,
):
    """Collect OSS feature requests and stale giants from GitHub Search API."""
    today = today or datetime.now(UTC).date()
    token = token if token is not None else os.environ.get("GITHUB_TOKEN") or None
    eff_rate = min(rate, 9.0) if not token else rate
    _min_interval[0] = 60.0 / max(1.0, eff_rate)
    captured_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    cutoff = (today - timedelta(days=stale_days)).isoformat()
    records_list = []
    seen_issue_ids = set()

    for topic in topics:
        data = _fetch_json(
            "/search/issues",
            {
                "q": f"{topic} is:issue is:open label:enhancement",
                "sort": "reactions-+1",
                "order": "desc",
                "per_page": per_topic,
            },
            token=token,
        )
        for item in data.get("items") or []:
            issue_key = item.get("id") or item.get("html_url")
            if issue_key is not None:
                if issue_key in seen_issue_ids:
                    continue
                seen_issue_ids.add(issue_key)
            records_list.append(_issue_to_record(topic, item, captured_at))

    stale_data = _fetch_json(
        "/search/repositories",
        {
            "q": f"stars:>1000 pushed:<{cutoff} archived:false",
            "sort": "stars",
            "order": "desc",
            "per_page": 100,
        },
        token=token,
    )
    # open_issues is not a searchable qualifier: filter the returned repos client-side.
    stale_repos = [item for item in stale_data.get("items") or [] if int(item.get("open_issues_count") or 0) > 50]
    for item in stale_repos[: max(5, per_topic * 2)]:
        records_list.append(_repo_to_record(item, captured_at))

    write_jsonl_atomic(out_jsonl, records_list)
    parent = os.path.dirname(out_md)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_md, "w", encoding="utf-8") as f:
        f.write(render_markdown(records_list, today))
    print(f"wrote {len(records_list)} OSS opportunities -> {out_jsonl}, {out_md}")
    return records_list


def main():
    ap = argparse.ArgumentParser(description="DemandRadar v2 OSS/self-hosted signal extractor.")
    ap.add_argument("--per-topic", type=int, default=5)
    ap.add_argument("--stale-days", type=int, default=365)
    ap.add_argument("--rate", type=float, default=15.0)
    args = ap.parse_args()
    run_cli(run, per_topic=args.per_topic, stale_days=args.stale_days, rate=args.rate)


if __name__ == "__main__":
    main()
