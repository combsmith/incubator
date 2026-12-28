#!/usr/bin/env python3
"""
DemandRadar — one-command pipeline runner.

Chains the funnel by calling the existing (unit-tested) stage modules in order, in-process,
so "run DemandRadar" is one deterministic command instead of hand-orchestration. Each stage
already resumes/paces/circuit-breaks on its own; network stages are non-fatal (a throttle
or quota exhaustion warns and the run continues) so a partial refresh still ships.

Presets:
  full     bootstrap from scratch — generate -> broad(DDG) -> priority -> extract ->
           enrich -> resented -> export -> build. (broad + resented are slow/ban-prone;
           run this rarely, e.g. when the keyword lexicon changes.)
  refresh  the scheduled cadence — priority -> extract(bounded batch) -> enrich -> export
           -> build. Reuses the committed broad/priority; safe to run often. extract only
           scores priority keywords that have NO record yet (it never re-scores), so once
           the priority set is fully covered a refresh updates community metrics and the
           exports only. To re-score supply, remove those rows from output/records.jsonl.
  weekly   the scheduled research session (issue #186) — brings in NEW ideas each week:
           generate -> weekly slice (pending user-phrase seeds + never-scored keywords of
           3 rotated verticals) -> broad(slice, capped) -> priority(slice) -> extract ->
           stamp first_seen -> enrich(slice) -> resented scan (newly proven markets only,
           capped + paced) -> export -> deep dives (top --deep-dives NEW entries) -> export
           -> rank -> weekly digest -> build. Every iTunes stage stays at <= --rate/min.
  export   re-derive the dashboard only — export -> build. No network.

  python pipeline.py --preset weekly --max 240 --rate 18
  python pipeline.py --preset refresh --max 240 --rate 18
  python pipeline.py --preset full --per-vertical 50

Note: this refreshes the dashboard DATA + rebuilds dashboard.html. Publishing that to the
claude.ai Artifact is a separate step (the Artifact tool) — CI uploads the built file.
"""

import argparse
import os
import sys
import traceback
from datetime import UTC, datetime

import broad_pass
import digest
import enrich_community
import export_dashboard
import extract
import generate_keywords
import oss_signals
import promotion_queue
import rank_starter_list
import records
import resented_giants
import select_priority
import weekly
from errors import StageError, ThrottleError

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output")
TMPL = os.path.join(HERE, "dashboard.tmpl.html")
DATA = os.path.join(OUT, "dashboard-data.json")
HTML = os.path.join(HERE, "dashboard.html")
# resented_giants sleeps this long around each leader's 2-3 iTunes calls: ~19 calls/min,
# inside the ~20/min limit (its 2.2 s default is for a manual, one-off scan).
RESENTED_SLEEP = 4.5
# Records outside the weekly slice that get their missing community count per run (~0.5 s each).
COMMUNITY_FILL = 600


def _today():
    return datetime.now(UTC).date()


def run(label, fn, fatal):
    """Run a stage callable in-process; return True on success. Non-fatal stages warn and
    continue. Stages are imported and called directly (no subprocess), so no command line is
    ever assembled from this script's arguments."""
    print(f"\n\033[1m━━ {label} ━━\033[0m", flush=True)
    try:
        fn()
        return True
    except StageError as e:  # the stage reported it cannot continue (bad input / no credentials)
        print(f"  {e}", file=sys.stderr)
    except Exception:  # noqa: BLE001 — a crashed stage is a failed stage; keep its traceback
        traceback.print_exc()
    msg = f"stage '{label}' failed"
    if fatal:
        print(f"  ✗ FATAL: {msg}", file=sys.stderr)
        sys.exit(1)
    print(f"  ⚠ non-fatal: {msg} — continuing", file=sys.stderr)
    return False


def build_dashboard(tmpl_path=TMPL, data_path=DATA, html_path=HTML):
    """Inject dashboard-data.json into the template (escaping `<`) -> dashboard.html."""
    try:
        with open(tmpl_path, encoding="utf-8") as f:
            tmpl = f.read()
        with open(data_path, encoding="utf-8") as f:
            # Escape EVERY '<' (not just a lowercase '</script>') so no cased/spaced HTML
            # end tag in review text can terminate the <script> block. '<' is a valid
            # JSON/JS escape that reads back as '<', so the payload is unchanged at runtime.
            data = f.read().replace("<", "\\u003c")
    except (OSError, UnicodeError) as e:  # file-access / encoding — report, don't traceback
        print(f"Error building dashboard: {e}", file=sys.stderr)
        sys.exit(1)
    if "__DATA__" not in tmpl:  # a real programming error in the template — surface it
        raise ValueError("template missing __DATA__ placeholder")
    try:
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(tmpl.replace("__DATA__", data))
    except OSError as e:
        print(f"Error building dashboard: {e}", file=sys.stderr)
        sys.exit(1)
    return html_path


def weekly_stages(stage, a, today, info, dives):
    """The weekly preset's discovery stages, up to its first export (the common tail —
    export, rank, digest, build — runs in main). Network stages are non-fatal as elsewhere:
    a 403 storm aborts extract silently (its breaker) and the run finishes DEGRADED."""
    stage("generate keywords", generate_keywords.run, fatal=True)
    stage("weekly slice", lambda: info.update(weekly.select_slice(today, broad_cap=weekly.BROAD_CAP)), fatal=True)
    stage(
        "broad demand (slice)",
        lambda: broad_pass.run(inp=weekly.SLICE_PATH, workers=2, engine=a.engine),
        fatal=False,
    )
    stage("select priority (slice)", lambda: weekly.pick_priority(per_vertical=a.per_vertical), fatal=True)
    throttled = []
    deferred = []

    def supply():
        try:
            extract.run(keywords_path=weekly.WEEKLY_PATH, workers=2, rate=a.rate, max_n=a.max)
        except ThrottleError:
            throttled.append("supply (iTunes)")  # defer downstream iTunes stages
            raise

    stage("supply (iTunes)", supply, fatal=False)
    refresh = set()
    rescored_rows = []
    if a.recheck_max > 0 and throttled:
        print(f"  ~~ iTunes throttled in {throttled[0]}: deferring rechecks to a later run", flush=True)
        deferred.append("recheck expired (iTunes)")
    elif a.recheck_max > 0:
        expired = weekly.select_expired_recheck(today, max_n=a.recheck_max)
        if expired:

            def do_recheck():
                try:
                    extract.recheck(expired, workers=2, rate=a.rate, rescored_out=rescored_rows)
                except ThrottleError:
                    throttled.append("recheck expired (iTunes)")
                    raise

            stage("recheck expired (iTunes)", do_recheck, fatal=False)
            for rec in rescored_rows:
                lapp = promotion_queue.disruption(rec)[2]
                if lapp:
                    refresh.add(lapp.lower())
    stage("stamp first_seen", lambda: records.stamp_first_seen(extract.OUT_PATH, today), fatal=True)
    stage(
        "community enrich (slice)",
        lambda: enrich_community.run(
            source=enrich_community.default_source(),
            max_n=a.max,
            only=weekly.priority_keys(),
            fill=COMMUNITY_FILL,
        ),
        fatal=False,
    )
    # resented_giants skips every leader it already scanned, so this covers exactly the
    # markets that became proven since the last scan (plus earlier fetch failures).
    if throttled:
        print(
            f"  ~~ iTunes throttled in {throttled[0]}: deferring resented-giant scan to a later run",
            flush=True,
        )
        deferred.append("resented-giant scan (new proven markets)")
    else:

        def scan_resented():
            try:
                resented_giants.run(
                    max_n=a.resented_max, sleep=RESENTED_SLEEP, **({"refresh": refresh} if refresh else {})
                )
            except ThrottleError:
                throttled.append("resented-giant scan")
                raise

        stage("resented-giant scan (new proven markets)", scan_resented, fatal=False)
    # deep dives pick from the exported board (new rows, by score), then the common tail
    # re-exports so the board links the briefs just written
    stage("export dashboard data", export_dashboard.main, fatal=True)
    if throttled:
        print(
            f"  ~~ iTunes throttled in {throttled[0]}: deferring deep dives to a later run",
            flush=True,
        )
        deferred.append("deep dives")
    else:
        stage("deep dives", lambda: weekly.deep_dives(n=a.deep_dives, rate=a.rate, written=dives), fatal=False)
    if deferred:
        info["deferred"] = deferred


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", choices=["full", "refresh", "weekly", "export"], default="refresh")
    ap.add_argument("--max", type=int, default=240, help="extract/enrich batch cap (0 = no cap)")
    ap.add_argument("--rate", type=float, default=18, help="iTunes calls/min")
    ap.add_argument("--per-vertical", type=int, default=50)
    ap.add_argument("--engine", default="ddg", choices=list(broad_pass.ENGINES), help="broad autocomplete engine")
    ap.add_argument("--deep-dives", type=int, default=3, help="weekly: briefs for the top N new entries")
    ap.add_argument("--resented-max", type=int, default=80, help="weekly: newly proven leaders scanned per run")
    ap.add_argument("--recheck-max", type=int, default=300, help="weekly: expired records re-scored per run (0 = off)")
    ap.add_argument("--include-oss", action="store_true", default=False, help="also collect OSS ecosystem signals")
    a = ap.parse_args()
    if a.max < 0 or a.per_vertical < 0 or a.rate <= 0 or a.deep_dives < 0 or a.resented_max < 0 or a.recheck_max < 0:
        ap.error(
            "--max, --per-vertical, --deep-dives, --resented-max and --recheck-max must be >= 0, and --rate must be > 0"
        )

    degraded = []  # non-fatal stages that failed — the run ships but must NOT report clean success

    def stage(label, fn, fatal):
        if not run(label, fn, fatal):
            degraded.append(label)

    if a.preset == "full":
        stage("generate keywords", generate_keywords.run, fatal=True)
        stage("broad demand (autocomplete)", lambda: broad_pass.run(workers=2, engine=a.engine), fatal=False)

    if a.preset == "weekly":
        today = _today()
        before = weekly.snapshot()
        info = {}
        dives = []
        weekly_stages(stage, a, today, info, dives)

    if a.preset in ("full", "refresh"):
        stage("select priority", lambda: select_priority.run(per_vertical=a.per_vertical), fatal=True)
        stage(
            "supply (iTunes)",
            lambda: extract.run(keywords_path=extract.PRIORITY_PATH, workers=2, rate=a.rate, max_n=a.max),
            fatal=False,
        )
        stage(
            "community enrich",
            lambda: enrich_community.run(source=enrich_community.default_source(), max_n=a.max),
            fatal=False,
        )
        if a.preset == "full":
            stage("resented-giant scan", resented_giants.run, fatal=False)

    if a.include_oss and a.preset != "export":
        stage("oss ecosystem signals", oss_signals.run, fatal=False)

    stage("export dashboard data", export_dashboard.main, fatal=True)
    # Refresh the ranked starter list too — it's an uploaded deliverable, so exporting the
    # dashboard data without re-ranking would ship a stale starter-list.md.
    stage("rank starter list", rank_starter_list.main, fatal=True)
    stage("promotion queue", promotion_queue.main, fatal=True)
    if a.preset == "weekly":
        info.update(
            week=weekly.iso_week(today),
            scored=max(0, weekly.count_records() - before.get("records", 0)),
            youtube_key=bool(os.environ.get("YOUTUBE_API_KEY")),
        )
        stage(
            "weekly digest",
            lambda: digest.run(today=today, info=info, before=before, dives=dives, degraded=list(degraded)),
            fatal=False,
        )

    print("\n\033[1m━━ build dashboard.html ━━\033[0m", flush=True)
    build_dashboard()
    print(f"  ✓ wrote {HTML}")

    if degraded:
        # A network stage failed: the dashboard/starter-list were still rebuilt from whatever
        # records survived, but that data may be stale/partial — do NOT report clean success.
        print(
            f"\n⚠ pipeline finished DEGRADED — {len(degraded)} stage(s) failed: "
            f"{', '.join(degraded)}. Published data may be stale or partial.",
            file=sys.stderr,
        )
        sys.exit(1)
    print("\n✓ pipeline complete. Publish dashboard.html via the Artifact tool to refresh the live board.")


if __name__ == "__main__":
    main()
