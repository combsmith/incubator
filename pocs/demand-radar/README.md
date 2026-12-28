# DemandRadar — extraction spike

Disposable spike for the DemandRadar idea ([incubator Discussion #44](https://github.com/combsmith/incubator/discussions/44)).
Answers: **can we extract the load-bearing signal on a schedule, headless, with no paid dependency?** Yes.

## Pipeline

```
generate_keywords.py  # 0 idea space   25 verticals x domains x tools         -> output/keywords.jsonl (11,616)
broad_pass.py         # 1 WIDE/cheap    autocomplete: DuckDuckGo (Google opt-in) -> output/keywords.broad.jsonl
select_priority.py    # 2 rank+narrow   top-K per vertical by broad demand     -> output/keywords.priority.jsonl
extract.py            # 3 SUPPLY/scarce iTunes on PRIORITY only (ban-prone)    -> output/records.jsonl
enrich_community.py   # 4 community     YouTube/StackExchange, HN fallback     -> output/records.enriched.jsonl
labels/               # 5 magnitude     MobileAction, manual, top survivors    -> app-store ground truth
rank_starter_list.py  #   merge + rank  demand-aware                           -> output/starter-list.md  <- deliverable
```

**Funnel principle (why this order):** the widest stage uses the HIGHEST-rate-limit source
(Google Suggest), and each narrower stage uses a scarcer/ban-prone source on fewer,
higher-ranked items — so iTunes only scores ~top-K/vertical, not all 11,616.

**Hard-won rule: every free endpoint IP-bans bursts** (iTunes after ~100 calls, Google
Suggest after ~6k). Use LOW concurrency + pacing from the first call; on a 403-storm go
SILENT — a job that keeps hitting a banned endpoint only extends the ban.

`starter-list.md` is the ranked idea list: non-REJECT candidates by gap severity + supply
scarcity + community corroboration + (app-store channel) MobileAction demand.

Runs weekly + on demand via [`.github/workflows/demand-radar-signal.yml`](../../.github/workflows/demand-radar-signal.yml),
which uploads `output/dashboard-data.json`, `output/starter-list.md`, `output/weekly-digest.md`,
`output/deepdive/` and `dashboard.html` as the `demand-radar` artifact (see
[Weekly research session](#weekly-research-session) below). The pipeline itself is standard-library only, so it runs on bare
`python3` (no pip). The separate repository test CI (`build-and-test` in `.github/workflows/ci.yml`)
does `pip install pytest` to run the unit tests.

```
python3 extract.py             # supply signal
python3 enrich_community.py    # + community sizing & corroboration (auto-routed per vertical)
```

## What each layer fills

| Layer | Source | Auth | Status |
|---|---|---|---|
| Supply-quality: relevant incumbents, best rating, freshness, competition, satisfaction, `gap_type` | iTunes Search API | none | ✅ |
| Community sizing: `community_metric` + corroboration of store-absent gaps | Auto-routed per vertical: YouTube or StackExchange, then Hacker News. The scheduled Action auto-routes too (set the `DR_COMMUNITY_SOURCE` variable to force one source — a forced source has no fallback); Reddit is used only when forced (`--source reddit`) | YouTube=API key; StackExchange/HN=none; Reddit=OAuth secret | ✅ |
| Demand magnitude: `app_store_volume` | MobileAction (manual) → `labels/` | paid | 🔒 manual labeled set only |

## Two load-bearing mechanics

**1. Relevance (extract.py).** v0 counted any high-rated app that *token-matched* the query as supply, so
it rated *everything* "served" (`raid dps meter` → **Decibel meters**, `valheim base builder` → **Tiny Tower**).
Now `relevance_score()` is graded — a query token in the app NAME counts full, in the DESCRIPTION counts
partial — which kills collisions while letting *branded* incumbents qualify via their description.
An app must also be **about the keyword's subject** (its words minus the trailing tool word): in the name, in
the first 100 words of the description, or mentioned at least twice. Otherwise "cbt calculator" was answered by
any calculator. `labels/app-relevance.json` holds 104 hand-labelled store results for this rule; its known
misses are synonyms ("How We Feel" for mood). Supply data carries `match_rule: subject`; older records have
their leader re-derived by name until they are rechecked.
Paired with per-record `supply_confidence`: `discovery_channel = community` ⇒ `low` (App Store is the wrong
lens), so those emit `CANDIDATE*` = "store shows a gap, verify elsewhere."

**2. Community corroboration (enrich_community.py).** Turns `CANDIDATE*` into a real `CANDIDATE` only when
community chatter confirms demand (the "≥2 independent mechanisms" rule, #44): at or above the source's
corroboration cutoff → promote, below its thin cutoff → reject, else WATCH. Cutoffs are per source because the
units differ (`THRESHOLDS`): Hacker News 50 / 10 posts, StackExchange 10 / 2, Reddit 10 / 2, YouTube
50,000 / 2,000 summed views. Hacker News, StackExchange and Reddit are searched for the **exact phrase**:
unquoted, "fuel counter" returned 53,314 Hacker News hits and the phrase itself 3. The first two cutoffs come
from the measured sample in `labels/community-calibration.json`. Counts stored before this carry no
`match: phrase` marker; they are ignored on load and counted again (up to `pipeline.COMMUNITY_FILL` a week).

## Findings from running it (this is the point of the spike)

1. **Relevance is essential** — without it the supply layer is meaningless (everything reads "served").
2. **Community source must match the vertical.** The live HN backend is *tech-skewed*: it scored
   `valheim base builder` = 6 and `couch co op finder` = 0, wrongly demoting real gaming gaps. With **Reddit**
   (r/valheim ~700k) these would corroborate. HN proves the *mechanism*; Reddit is the correct *source* for gaming.
3. **Reddit is blocked from datacenter IPs** (unauth 403 in the sandbox; OAuth is rate-limited from cloud
   ranges too) — so the CI Reddit step needs a token **and** likely a proxy. Surfaced as a real infra risk.
4. **Community search is phrasing-sensitive** — `couch co op finder` = 0 but `couch co op` = 1843. Sizing
   should query the broadened concept/aliases, not the literal app-store keyword.
5. **App Store is blind to community gaps** — `labels/`: 9/9 community gaming keywords are N/A in MobileAction,
   3/3 app-store student keywords register. Empirical basis for gating paid ASO on `discovery_channel = app-store`.
6. **Demand magnitude collapses the app-store worklist.** Of 12 app-store starter candidates checked in
   MobileAction, only **`watermark remover`** (vol 48, diff 25) has real demand — and its incumbents are weak
   (3.98★). Five read the ~5 volume floor, four are N/A. So demand-aware ranking promotes the one
   demand-validated idea and demotes the rest as "real gap, no demand" — the precise payoff of layering
   demand (MobileAction) on supply (iTunes). Community candidates are sized separately (community metric).

## Scale reality (the repeatable-process finding)

The free **iTunes Search API hard-caps at ~20–30 calls/min and IP-bans bursts** (403 for ~an hour).
So the 11,616-keyword space **cannot** be scored in one run — bulk scoring is inherently a **polite
daily-batch** process. The pipeline is built for exactly this:
- `extract.py` is **rate-limited** (`--rate`, default 20/min — within the ~20–30/min iTunes
  limit above), **resumable** (skips already-scored
  keywords), **pollution-safe** (a throttled/failed fetch is skipped, never written as a false gap),
  and has a **403-storm circuit breaker**: a 403/429 is never retried, and after 15 consecutive failed
  fetches the batch is aborted and the stage reports failure; unscored keywords stay pending for the next run.
- The scheduled Action runs the **weekly** preset with a bounded batch (`--max 240 --rate 18`) over
  a fresh, never-scored slice each week (see below); the `refresh` preset still scores the fixed
  **priority** set (top 50 per vertical ≈ 1,250 keywords). The full 11,616-keyword space is scored only by an explicit `extract.py --source all`.
  `extract.py` interleaves verticals when it loads keywords, so every partial batch spans all 25.
  It never re-scores a keyword that already has a record: once the priority set is covered, a
  refresh updates community metrics and the exports only. Remove rows from `output/records.jsonl`
  to re-score supply.
- `--preset full` resumes an existing `output/keywords.broad.jsonl`. After changing the keyword lexicon,
  delete that file first so removed/renamed keywords cannot occupy priority slots.
- Community/demand layers are quota-limited too (SE ~300/day, YouTube ~90/day) → enrich **survivors
  only**, budget-routed (`enrich_community.py --max`).

Net: "score 10k ideas" is a **cron-accumulated** deliverable, not a single run — which is the correct
architecture for a repeatable process anyway.

## Open refinement list

- **Relevance tuning** (still #1): graded token match is better but crude; branded-incumbent recall and
  semantic match remain open.
- **Wire Reddit for real** (token + proxy) so gaming candidates corroborate against their actual community.
- **Broaden community queries** with aliases before sizing.
- **Fix config channel labels** (creator-utilities is really `app-store`).
- **Merge `labels/` into records** as the `app_store_volume` field where present, and use the labeled set to
  calibrate the `supply_confidence` / satisfaction thresholds.
- Summary counter doesn't tally `CANDIDATE*` separately (cosmetic).

## Files

- `keyword-groups.json` — starter-kit app groups (edit freely)
- `extract.py` — supply extractor (stdlib)
- `enrich_community.py` — community sizing + corroboration (stdlib; Reddit/HN backends)
- `rank_starter_list.py` — merges labels, demand-aware ranking → `starter-list.md`
- `weekly.py`, `digest.py`, `keyword-seeds.json` — the weekly slice and `output/weekly-digest.md`
- `analyst_check.py`, `post_signals.py`, `prompts/weekly-signals-analyst.md` — the Analyst review
- `labels/mobileaction-labels.json` — manual MobileAction ground truth (app-store magnitude)
- `output/` — generated `records.jsonl`, `records.enriched.jsonl`, `summary.md`, `starter-list.md`

## Tests

Every stage module is unit-tested, hermetically — the suite never touches the network or
the committed `output/` data:

- `tests/test_demand_radar.py` — the pure logic (gap classification, disruption thresholds,
  relevance, resentment scoring, wedges, ranking).
- `tests/test_funnel_stages.py`, `tests/test_enrich_export_pipeline.py` — the I/O layers
  (fetchers, resume, pacing, throttle/ban handling, file outputs, CLI plumbing, the pipeline
  runner) against a faked `urlopen` and `tmp_path` files.
- `tests/test_weekly.py` — the weekly session: rotation, the slice, `first_seen` stamping, the
  digest, the `weekly` preset wiring, the Analyst comment gate and the Discussion poster.

```
cd pocs/demand-radar && python3 -m pytest tests/ -q
python3 -m pytest tests/ --cov=. --cov-report=term-missing   # needs pytest-cov
```

CI runs lint/format/typecheck and the tests in `build-and-test`, enforces an 80% coverage
floor in `coverage`, and `sonarcloud.yml` feeds the same report to SonarCloud's new-code gate.
The CI tools are installed from `requirements-ci.txt` (every package pinned by version and
hash; regenerate from `requirements-ci.in` with `pip-compile --generate-hashes`).

Stage inputs/outputs are fixed paths under this directory, not CLI options (a path read from
argv would be a path-injection sink); `extract.py --source {groups,priority,all}` picks the
keyword set by name. Each stage exposes `run(...)`, which `pipeline.py` calls in-process.

## Run it (one command)

`pipeline.py` chains the whole funnel via the stage scripts (each resumes/paces on its own;
network stages are non-fatal so a partial refresh still ships):

```
python3 pipeline.py --preset full     # bootstrap: generate→broad(DDG)→priority→extract→enrich→resented→export→build
python3 pipeline.py --preset weekly   # scheduled: NEW keywords each week (see below)
python3 pipeline.py --preset refresh  # priority→extract(bounded)→enrich→export→build
python3 pipeline.py --preset export   # re-derive dashboard only (no network)
```

The scheduled Action (`.github/workflows/demand-radar-signal.yml`) runs `--preset weekly`
every Monday and uploads `dashboard.html` + data as a build artifact. Publishing that to the
live claude.ai Artifact is a separate step (CI can't call the Artifact tool).

## Weekly research session

`--preset weekly` (issue #186) brings in new ideas each week instead of only refreshing the
numbers of the fixed priority set:

1. **Rotated slice** (`weekly.py`): every pending user-phrase seed from `keyword-seeds.json`
   (franchise / "X alternative" searches the grid can't produce) plus the never-scored keywords
   of 3 verticals in rotation. The rotation is a pure function of the ISO week (all 25 verticals
   within 9 weeks); a rotated vertical with nothing left hands its place to the next one. Then
   broad → priority (top `--per-vertical` per vertical, all seeds) → supply → enrich on that
   slice only. Every run adds keywords never scored before until the idea space is covered; the
   digest then says **Lexicon exhausted**.
2. **Resented-giant scan** of the markets that became proven since the last scan
   (`resented_giants.py` skips leaders it already scanned), capped at `--resented-max` (80).
3. **Recheck** of up to `--recheck-max` (300) expired records: the best idea of every subject first
   (by last week's board value), then the second best of each, and so on. Ideas past their recheck
   date are hidden on the board (**Show expired** brings them back; your shortlist always shows
   them) and left out of the starter list and the promotion queue.
4. **Deep-dives** (`deep_dive.run`) on our own ideas and then the top new board entries by signal /
   disruption score that have no brief yet: `--deep-dives` (3) in all, one per subject.
5. **`first_seen`** on every record (set by `extract.py`, backfilled from `captured_at`), a
   **New this week** filter on the board (first seen in the last 7 days), deep-dive links, and
   `output/weekly-digest.md`: the slice, which community source ran (YouTube is skipped without
   `YOUTUBE_API_KEY`), the new entries (the same rows as the board filter), newly resented
   leaders, deep-dives written, and what dropped off.

**Our own ideas.** `interests` in `keyword-seeds.json` lists ideas we want to build whatever the radar
says (now mood tracking and baton twirling). They are scored, rechecked and counted first, get a brief,
have a section in the digest, and stay on the board (**Our ideas**) even with a `REJECT` verdict.

**One row per idea.** The board shows the best-ranked wording of each subject per vertical; "+N similar"
or **Every wording** lists the rest.

Limits: iTunes stays at `--rate` (18/min) in the supply pass and the deep-dives, ~19/min in the
resented scan (4.5 s pacing); the slice costs at most 600 autocomplete calls (`weekly.BROAD_CAP`,
far under the ~6k burst ceiling); StackExchange / YouTube spend stays inside `enrich_community`'s
daily budgets. A 403 storm still trips extract's breaker and the run finishes DEGRADED, which
keeps the last good Pages site.

Week-to-week state (records, broad scores, the resented scan, deep-dives, last week's board)
travels as the `demand-radar-state` artifact of the last default-branch run (90-day retention);
without one the committed snapshot is the starting point.

**Analyst review.** After the run, the workflow's `analyst` job has Mary (the BMAD Analyst)
read the digest and the new deep-dives headlessly, following `prompts/weekly-signals-analyst.md`,
and draft one comment naming up to three ideas worth an Ideas Discussion. `post-signals` then
re-runs `analyst_check.py` from a clean checkout (every line cites `[record: vertical / keyword]`
or `[deep-dive: slug]` and each citation resolves; at most three ideas) and `post_signals.py`
adds the comment, once per ISO week, to the "DemandRadar — weekly signals" Discussion (General).
It never opens, comments on or labels an Ideas Discussion; promoting an idea stays a human call.
