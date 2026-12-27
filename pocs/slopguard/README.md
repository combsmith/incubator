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
- `SG002` (`block`): missing GitHub Actions repo, ref, subpath, or definition (`action.yml`/`action.yaml`/`Dockerfile`/workflow). Trusted-org `404` degrades to `unverified`.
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
- **Cache:** negative (`404`/`410`) and failed lookups are in-memory single-run only (never written to disk); `--cache-dir` stores HTTP `200` positives only with TTL + ETag.
- **PyPI downloads:** `not_applicable` in POC (PyPI JSON API lacks download counts).
- **Blocklist license:** `data/blocklist.json` is MIT-clean (synthetic markers + publicly noted `react-codeshift`); zero Spracklen et al. (2025) redistribution.

## `0xToxSec/slopcheck` Build-vs-Extend Evaluation

Verified `2026-12-26` ([`market-research.md`](../../ideas/slopguard/market-research.md)): `0xToxSec/slopcheck` (MIT, `4`★, last pushed `2026-04-02`) supports 7 ecosystems, not 1 as earlier triage claimed. However, per its README it lacks PR lockfile-diff scoping (`package-lock.json`, `Cargo.lock`), cross-registry collisions, Actions `uses:` ref/definition checks, HalluSquatting URL checks, SARIF v2.1.0, blocklists, and YAML policy thresholds, and its example Action uses `@main` with `pull-requests: write`. A compact greenfield stdlib-first POC satisfies `FR-1`–`FR-14` cleanly.
