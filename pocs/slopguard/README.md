# SlopGuard POC (`pocs/slopguard/`)

Zero-secret, read-only PR-diff gate for hallucinated dependencies, GitHub Actions `uses:` refs, cross-registry collisions, and HalluSquatting install URLs (`FR-1`–`FR-14` in [`ideas/slopguard/prd.md`](../../ideas/slopguard/prd.md)).

## Usage

Requires Python `>= 3.11` and `PyYAML==6.0.3`.

```bash
python3 pocs/slopguard --base origin/main --head HEAD --format markdown \
  --json-out slopguard.json --sarif-out slopguard.sarif --annotations
python3 pocs/slopguard --diff-file pr.diff --format json
python3 pocs/slopguard --full --fail-on-registry-error
```

Composite Action (`action.yml`): `contents: read`, zero required secrets, SHA-pinned `actions/setup-python`, no `pull-requests: write`.

## Rules & Exit Codes

- `SG001` (`block`): missing `pip`/`npm`/`cargo`/`go` entry (`404`; `404`/`410` on `proxy.golang.org`).
- `SG002` (`block`): missing GitHub Actions repo, ref, subpath, or definition (`action.yml`/`action.yaml`/`Dockerfile`/workflow). With `skip_local_actions: false`, a local `uses: ./...` must name an action directory or an existing `.yml`/`.yaml` file under `.github/workflows/`. Trusted-org `404` degrades to `unverified`.
- `SG003` (`block`): curated blocklist match (blocks even if squatted).
- `SG004` (`warn`/`unverified`): age `< min_age_days` (default `30`), or `unverified_age` (non-blocking) when timestamp unavailable (e.g. untagged Go pseudo-versions).
- `SG005` (`warn`): downloads `< min_downloads` (default `100`) where exposed (`npm`, `crates.io`).
- `SG006` (`warn`): cross-registry collision across `pip`/`npm`/`cargo` (queries `-` and `_` on `npm`; skips `@scope/pkg` and Go).
- `SG007` (`warn`): HalluSquatting `git clone`, `gh repo clone`, `npx`, `uvx`, or skill URL target not found.
- `SG008` (`unverified`): `429`/`5xx`/timeout/GitHub `403` rate limit — never reported `clean`.

Exit codes: `0` clean/warn, `1` invalid CLI/YAML/blocklist/git, `2` hard block (overrides `3`), `3` outage with `--fail-on-registry-error`.

## `.slopguard.yml` & Design Notes

Optional strict YAML policy supports `allowlists`, `internal_prefixes` (skip network — never leaks private names), `allow_cross_registry`, `trusted_orgs`, `min_age_days`, `min_downloads`, `established_min_age_days`, `established_min_downloads`, `rules`, `blocklist_paths`, `skip_local_actions`, `skip_docker_actions`.

- **Go proxy:** case-encodes `A` -> `!a`; `404`/`410` hard-block; earliest tag `.info` `Time` from `/@v/list` supplies age; downloads `not_applicable`.
- **Supported manifests & parser limits:** Scans `requirements*.txt`, `requirements/*.txt`, `*-requirements.txt`, `*_requirements.txt`, `pyproject.toml` (PEP 621, `[build-system] requires`, `optional-dependencies`, `dependency-groups`, Poetry inline/multi-line/subtable/multiple-constraint arrays), `package.json`, `package-lock.json` (`lockfileVersion` 1/2/3), `Cargo.toml`, `Cargo.lock`, `go.mod`, `.github/workflows/*.{yml,yaml}`, `action.{yml,yaml}`, and HalluSquatting install refs in Markdown/shell files. In `--base`/`--head` mode, a parsed head-vs-base AST diff safety net catches newly added registry dependencies even when formatted unusually; malformed manifests fall back to diff-only line parsing. Recommended deployment: dogfood in shadow mode (non-blocking) before enabling as a required branch-protection check.
- **Diff & outage hardening:** `git diff` passes `--no-color --no-textconv` so `color.ui=always` cannot emit ANSI escapes that break parsing (`#265`), and cross-registry `SG006` is skipped for established-age packages (`age_days >= established_min_age_days`) during a downloads outage so outages only emit `SG008` (`#266`).
- **Cache:** negative (`404`/`410`) and failed lookups are in-memory single-run only (never written to disk); `--cache-dir` stores HTTP `200` positives only with TTL + ETag.
- **PyPI downloads:** `not_applicable` in POC (PyPI JSON API lacks download counts).
- **Blocklist license:** `data/blocklist.json` is MIT-clean (synthetic markers + publicly noted `react-codeshift`); zero Spracklen et al. (2025) redistribution.

## `0xToxSec/slopcheck` Build-vs-Extend Evaluation

Verified `2026-12-27` via GitHub API metadata and README inspection ([`market-research.md`](../../ideas/slopguard/market-research.md)): `0xToxSec/slopcheck` (MIT, `4`★, Python, default branch `main`, last pushed `2026-04-02T02:22:33Z`) supports 7 ecosystems (`PyPI`, `npm`, `crates.io`, `Go`, `RubyGems`, `Maven`, `Packagist`), not 1 as earlier triage claimed. Its README documents age `< 7` days, `< 100` downloads, LLM naming patterns, Levenshtein typosquats, missing repo links, `.slopcheck` allowlists, `--json`, `--fix`, `slopcheck install`, and a git hook (`slopcheck init`), with exit codes `0/1/2/3`. However, it does not document PR lockfile-diff scoping (`package-lock.json`, `Cargo.lock`), cross-registry collision checks, GitHub Actions `uses:` ref/definition verification, HalluSquatting repo/skill-install URL checks, SARIF v2.1.0 output, curated blocklists, or YAML policy thresholds, and its example workflow uses `permissions: pull-requests: write`, `uses: actions/checkout@v4`, and floating `uses: 0xToxSec/slopcheck@main`. Decision: keep the greenfield stdlib-first POC (`FR-1`–`FR-14`) rather than forking/extending `slopcheck`; re-evaluate only if an incumbent ships a free, MIT, zero-secret PR-diff gate covering these capabilities.

## POC Gate Validation (`2026-12-27`)

Offline evaluation harness: [`replay_eval.py`](./replay_eval.py) (`evaluate_seeded_corpus()`, `replay_git_commits()`, `verify_incubator_baseline()`) verified by [`tests/test_graduation_gates.py`](./tests/test_graduation_gates.py) (zero live network calls; all graduation gate tests run unconditionally without skips; full-history baseline verification runs via `python3 pocs/slopguard/replay_eval.py --verify-incubator`, which fails closed with `RuntimeError` on shallow checkouts).

- **Seeded corpus (`evaluate_seeded_corpus()`):** `60` phantom entries (`12` each across `pip`, `npm`, `cargo`, `go`, `github_actions`), `5` established controls (`0` false positives, `0` `unverified`), `4` cross-registry collisions (`SG006`), and `4` HalluSquatting `repo`/`skill`/`npx`/`uvx` targets (`SG007`). Result: **`60/60` (`100.0%`) phantom recall**, **`4/4` collisions flagged**, **`4/4` HalluSquatting targets flagged (`100.0%` warning flag rate)**, **`5/5` controls clean** in `3.22 ms` offline.
- **Historical replay (`combsmith/incubator`, pinned `start_ref=c70e64882362ade27c61871e196c9a8737812bfe`, `max_commits=60`, `replace(default_policy(), trusted_orgs=frozenset({"combsmith"}))`):** deterministic offline transport modeling real public deps, Actions refs, and doc repos as existing/established with a fixed 2020 PyPI upload date (bundled MIT-clean blocklist active; private `combsmith/.github-private` simulated as HTTP `404` to exercise `trusted_orgs` fallback; `client=None` fails closed offline with HTTP `503`). Result: **`60` non-merge commits scanned** (`26` with extracted entries, `23` touching Markdown, `36` touching workflows), **`97` extracted entries** (`50` `github_actions`, `33` `pip`, `14` `install_url`), **`0` hard blocks**, **`0` warnings**, **`2` `unverified`** (`combsmith/.github-private` degraded via `trusted_orgs` in commits `d9d1aaa` and `5da84b2`), **`p95 = 30.59 ms`**, **`max = 119.82 ms`** (offline compute time; excludes live HTTP latency). This checks extraction and rule wiring; real-world FP rate remains unmeasured until the live 2-week CI soak.
- **Replay observations:** Commit `9ba5de5` references legacy pre-rename `petry-projects/.github` and `petry-projects/.github-private` (modeled as existing pre-rename org repos in the offline transport). All `14` `install_url` entries came from `3` Markdown commits (`01eb733`, `2acb058`, `d4cb9e6`) and referenced real public GitHub repos; note that `diff_parser.py` tags rows mentioning `skill` as `ref_kind="skill"` and emits one entry per matching line (e.g., repeated `icloud-photos-downloader/icloud_photos_downloader` mentions). Note on `#266`: if a custom YAML policy promotes `SG006` from `warn` to `block`, an outage on an established package (`>= established_min_age_days`) degrades to `SG008` (`unverified`) rather than blocking.
- **Remaining pre-graduation gate:** A **live 2-week CI dogfood soak** (report-only shadow mode against live registry APIs, measuring real HTTP latency, rate-limit `429`/`403`/`5xx` behavior, and PR noise) remains required before graduating to a standalone `combsmith/slopguard` repository.
