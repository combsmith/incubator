---
artifact: prd
status: final
---

# PRD — SlopGuard: Hallucinated Dependency & Resource Gate for AI-Authored PRs

- **Slug:** `slopguard`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/96 (merges #156 DepPhantom)
- **Seeded from:** `brief.md`
- **Target Home:** Internal POC `pocs/slopguard/` first → `combsmith/slopguard` upon graduation triggers
- **Last updated:** 2026-12-26

## Vision

Supply-chain vulnerability scanners check whether *real* packages carry *known* CVEs, leaving AI-authored pull requests exposed to fabricated packages, brand-new slopsquatting traps, cross-registry naming collisions, bogus GitHub Actions `uses:` refs, and HalluSquatting repo/skill-install URLs. **SlopGuard** provides a single, zero-secret, least-privilege CLI and composite GitHub Action that inspects PR diffs before merge, hard-blocking provably non-existent or blocklisted dependencies and Actions refs while surfacing calibrated warnings for newly registered, low-download, cross-registry-colliding, or unverified HalluSquatting references — running cleanly beside `dependency-audit.yml` without noisy false blocks.

## Target User & JTBD

Referenced from [`brief.md`](./brief.md):

- **P1 — `combsmith` Maintainer / Autonomous-Agent Operator (Primary Dogfood):** Runs `dev-lead` and coding agents opening PRs across org repos; needs pre-merge verification that newly added packages, GitHub Actions refs, and install URLs are real and established, with zero secrets to manage.
- **P2 — OSS / Engineering Team Running AI Coding Agents (Post-Graduation):** Adopts a SHA-pinned composite Action and `.slopguard.yml` policy on GitHub (public or private repos). The PR gate, exit codes, annotations, `$GITHUB_STEP_SUMMARY`, and JSON/SARIF artifacts work without GHAS; uploading SARIF to GitHub Code Scanning on private/internal repos additionally requires GHAS / GitHub Code Security and caller `security-events: write`.
- **P3 — Local Developer / Pre-Commit User:** Runs the CLI against staged diffs or local manifests before pushing or opening a PR.

**Core JTBD:**
> When **an AI coding agent or contributor opens a pull request touching dependencies, workflows, or install docs**, I want **a read-only, policy-aware PR gate that verifies existence, freshness, cross-registry collisions, and HalluSquatting URLs**, so I can **block hallucinated supply-chain targets pre-merge without drowning in false positives or adding secret management**.

## Functional Requirements

| ID | Capability | Requirement (Testable) | Priority |
|---|---|---|---|
| **FR-1** | PR-Diff Extraction (Multi-Ecosystem) | Parse newly added or changed dependency entries from git/PR diffs (`--base <ref> --head <ref>` or unified diff) across: `pip` (`requirements*.txt`, `pyproject.toml`), `npm` (`package.json`, `package-lock.json`), `cargo` (`Cargo.toml`, `Cargo.lock`), and `go` (`go.mod`). Support an explicit `--full` flag for scanning entire manifests on demand. Skip removed/unchanged entries in diff mode. | `must` |
| **FR-2** | GitHub Actions `uses:` Diff Check | Parse newly added or changed `uses:` entries in `.github/workflows/*.yml\|*.yaml` and composite `action.yml\|action.yaml` (skipping local `./` and `docker://` refs unless configured). Verify the referenced repository and ref (tag, branch, or 40-char commit SHA) exist, and that the action/workflow definition exists at that ref: for root `uses: owner/repo@ref`, root `action.yml`, `action.yaml`, or `Dockerfile`; for `uses: owner/repo/path@ref`, `<path>/action.yml`, `action.yaml`, or `Dockerfile`; for reusable workflows, `.github/workflows/<file>.yml\|.yaml`. Flag missing repos, refs, subpaths, or action/workflow definitions as hard-block findings. | `must` |
| **FR-3** | Registry Existence Verification (Hard Block) | Query authoritative public registry endpoints (`PyPI` JSON API, `npm` registry API, `crates.io` API with compliant `User-Agent`, `proxy.golang.org` via `/<escaped-module>/@v/<escaped-version>.info`, falling back to `/@latest` — there is no bare `/<module>` endpoint, and `/@v/list` returns `200` with an empty body for untagged/pseudo-version-only modules so it cannot signal existence; module paths MUST be case-encoded per the Go proxy protocol — each uppercase letter becomes `!` + lowercase, e.g. `github.com/Azure` → `github.com/!azure` — to avoid false-positive `404`s) to confirm every added dependency exists on its target registry. Missing entries (`404`, or `404` **or** `410 Gone` for `proxy.golang.org`, which returns `410` for cached negative VCS lookups) trigger **Hard Block (exit `2`)** unless allowlisted. | `must` |
| **FR-4** | Curated Hallucination Blocklist (Hard Block) | Support checking added package/module names against a versioned, license-verified local blocklist file (plus optional user-configured blocklist path in `.slopguard.yml`). Matches trigger **Hard Block (exit `2`)** unless allowlisted, even if someone has subsequently squatted the name on the registry. | `must` |
| **FR-5** | Package Age Heuristic (Warning) | For registries exposing creation/first-publish timestamps (`PyPI`, `npm`, `crates.io`, `go` earliest tagged version `.info` `Time` from `/@v/list` where non-empty — not the pinned version's own timestamp, which would false-warn on routine bumps of established modules), compute package age and emit **Warning (exit `0` + annotation)** when age `< 30` days (configurable per ecosystem in `.slopguard.yml`). Treat unknown timestamps (including untagged pseudo-version-only Go modules) cleanly as `unverified_age`, not silent pass or crash. | `must` |
| **FR-6** | Download Volume Heuristic (Warning) | Where a public, key-free API exposes download counts (`npm`, `crates.io`, and `PyPI` if a reliable endpoint is confirmed during the spike), emit **Warning** when downloads fall below the configured per-ecosystem threshold (default `< 100` weekly/recent period as exposed). Cleanly mark ecosystems without public download APIs (`go`) as `not_applicable` rather than failing. | `should` |
| **FR-7** | Cross-Registry Name Collision (Warning) | For each newly added package name, normalize casing/separators (`_` vs `-`) and check existence across the other supported registries (e.g., Python package checked on `npm`, `npm` package checked on `PyPI`); when querying `npm`, check both the `-` and `_` variants since `npm` does not normalize them. Scoped `npm` names (`@scope/pkg`) are excluded from flat cross-registry checks in v1. Emit **Warning** when a collision exists and the package is not listed in `.slopguard.yml` `allow_cross_registry` (or already an established high-age/high-download package **on its target registry** per policy threshold). Go modules are identified by full repository paths and are excluded from cross-registry collision checks in v1 (neither queried as flat names on other registries nor used as a flat-name source), to avoid unresolvable queries and false positives. Never hard-block on cross-registry collision alone. | `must` |
| **FR-8** | HalluSquatting Repo & Skill-Install URL Check (Warning) | On changed lines of Markdown, agent-instruction files (`AGENTS.md`, `CLAUDE.md`, `SKILL.md`, `.github/`), and scripts, extract explicit install/clone references (`git clone`, `gh repo clone`, `npx <pkg>`, `uvx <pkg>`, skill-install URLs referencing GitHub repos). Verify public repo/package existence while skipping RFC 2606 example domains (`example.com`), template placeholders, and configured trusted/private prefixes. Emit **Warning** for non-existent/unresolvable targets; never hard-block docs PRs by default in v1. | `must` |
| **FR-9** | Tiered Exit Codes & Degraded-Registry Handling | Implement deterministic exit codes: `0` = clean or warnings only; `2` = one or more non-allowlisted hard-block findings; `1` = invalid CLI invocation or malformed `.slopguard.yml`; `3` = unverified registry failure *only* when `--fail-on-registry-error` is enabled; when a run has both hard-block findings and unverified lookups, `2` takes precedence over `3` (the unverified status is still recorded in all outputs). On HTTP `429`/`5xx`/timeouts (and GitHub REST API `403` rate-limit responses with `X-RateLimit-Remaining: 0` or `Retry-After`), apply bounded retry with jittered exponential backoff + response caching; never silently report failed lookups as `clean` — record status `unverified` in all outputs. | `must` |
| **FR-10** | `.slopguard.yml` Org Policy Config | Support optional repo-root `.slopguard.yml` (strict schema validation) configuring: per-ecosystem allowlists and internal/private prefixes (e.g., `@myorg/*`), `allow_cross_registry` shared names, trusted GitHub orgs for `uses:`/URL checks, per-ecosystem `min_age_days` and `min_downloads`, rule severity overrides (`block` / `warn` / `off`), and custom blocklist paths. Zero config required to run with safe defaults. | `must` |
| **FR-11** | Multi-Format Outputs (`SARIF`, `JSON`, `Markdown`) | Emit machine- and human-readable outputs simultaneously or via `--format`: **JSON** (schema-versioned findings with rule ID, severity, ecosystem, file/line, registry URL, status `clean\|warn\|block\|unverified`), **SARIF v2.1.0** (valid for GitHub Code Scanning upload), and **Markdown** (compact table suitable for `$GITHUB_STEP_SUMMARY` and PR comments with disposition guidance). | `must` |
| **FR-12** | Composite GitHub Action (Least Privilege) | Ship `action.yml` running the CLI on PR diffs using **zero required secrets**, `permissions: contents: read` (optional caller-supplied `GITHUB_TOKEN` solely for higher GitHub API rate limits on Actions `uses:` and repo checks), SHA-pinned internal actions, GitHub workflow annotations (`::warning`/`::error`) for findings, and `$GITHUB_STEP_SUMMARY` Markdown output. No automatic `pull-requests: write` inside the core action. | `must` |
| **FR-13** | HTTP Caching & Rate-Limit Budget | Cache registry metadata responses (TTL configurable, e.g., `1h` for found entries, plus ETag/If-None-Match) across lookups within a run and optional GitHub Actions cache path for positive results only. `404`/`410`/negative results are cached in-memory within a single run only and MUST NOT persist across CI runs, so a newly registered package clears a hard block on re-run; duplicate dependencies across lockfiles/manifests trigger at most one network query per run. Enforce bounded concurrency and per-host timeouts. | `must` |
| **FR-14** | Seeded Phantom & Regression Test Corpus | Include a self-contained offline test suite (mocked registry fixtures) plus an opt-in live smoke corpus covering `>= 50` synthetic/known-phantom names across `pip`, `npm`, `cargo`, `go`, and Actions `uses:`, cross-registry collisions, legitimate shared names (`requests`, `yaml`), newly registered packages, HalluSquatting URL fixtures, curated blocklist-hit fixtures, and HTTP `429`/`503`/timeout/GitHub rate-limit `403` scenarios. | `must` |

## Non-Functional Requirements

- **Security & Least Privilege:** Zero required secrets; read-only default permissions (`contents: read`); never execute `pip install`, `npm install`, `cargo fetch`, `go get`, or any untrusted code/setup hooks from scanned repos; validate all URLs and prevent SSRF against internal/private IP ranges if arbitrary URLs are ever checked.
- **Latency:** `p95 < 15s` on PRs adding `<= 20` dependencies/Actions refs (warm or cold cache with parallel bounded HTTP), and `< 45s` cold-cache on `<= 100` entries.
- **Reliability:** Zero unhandled exceptions on malformed manifests, non-UTF-8 files, missing network, or registry `429`/`5xx`; deterministic output ordering across runs.
- **Maintainability & Supply Chain:** Keep runtime dependencies minimal (stdlib-first where practical, hash-pinned lockfile in CI); SHA-pin all workflow actions; license `MIT` (confirm compatibility of any external blocklist data before bundling).
- **Compatibility:** Linux/macOS CLI (Python `>= 3.11` or single static binary — finalized in Week 1 spike after `slopcheck` evaluation); GitHub-hosted `ubuntu-latest` runners for the composite Action.

## Success Metrics

| Metric | Baseline | POC Graduation Target (`combsmith/slopguard`) |
|---|---|---|
| Phantom recall (seeded corpus, `>= 50` entries across `pip`, `npm`, `cargo`, `go`, Actions `uses:`) | `0%` (`dependency-audit.yml` checks CVEs only) | `100%` hard-block detection |
| Cross-registry & HalluSquatting fixture flag rate | `0%` | `100%` warning-tier detection on seeded fixtures |
| Hard-block false-positive rate (replay of `>= 50` real historical `combsmith` PRs) | N/A | `< 2%` out of the box (`0%` after org internal/private prefix policy) |
| Warning false-positive rate (same `>= 50` PR replay) | N/A | `< 10%` after default shared-name allowlist |
| PR check latency (`<= 20` added entries) | N/A | `p95 < 15s` (`< 45s` cold-cache `<= 100` entries) |
| Registry outage handling (`429`/`503`/timeout fault injection) | N/A | `100%` graceful degradation with explicit `unverified` status (`0` silent-clean passes) |
| CI quality bar (graduated repo) | N/A | `>= 85%` coverage, lint/format/typecheck clean, `gitleaks` clean, valid SARIF v2.1.0 |

## Scope & Non-Goals

**In Scope (v1 POC → Graduation):**
- PR-diff scanning (`pip`, `npm`, `cargo`, `go`, GitHub Actions `uses:`) + `--full` CLI mode.
- Hard-block tier (target missing, Actions repo/ref missing, blocklist hit) and warning tier (age `< 30d`, low downloads, cross-registry collision, HalluSquatting repo/skill-install URLs).
- Optional `.slopguard.yml`, zero-secret read-only composite Action, SARIF/JSON/Markdown output, retry/backoff/caching.
- Dogfooding alongside `.github/workflows/dependency-audit.yml` on `combsmith` repos (shadow warning mode first, then branch-protection required check once FP budget is proven).

**Explicit Non-Goals (v1):**
- Replacing CVE/license scanners (`dependency-audit.yml`, `dependency-review-action`, `osv-scanner`, `pip-audit`).
- Installing or proxying packages at runtime on laptops/sandboxes (covered by `AikidoSec/safe-chain` or agent-sandbox controls).
- Scanning arbitrary domain names across the whole repo (`~250k` domain-hallucination scope dropped due to noise and WHOIS limits).
- Auto-editing PR branches (`--fix` commits) or posting unrequested PR review threads from the core Action (`pull-requests: write` stays optional/caller-side).
- Supporting RubyGems, Maven, NuGet, or Packagist in v1 (defer until dogfood demand warrants them).
- Running a hosted SaaS API or live centralized telemetry database.

## Open Questions

1. **Extend `0xToxSec/slopcheck` vs greenfield CLI?** Decide after half-day Week 1 evaluation recorded in `pocs/slopguard/`.
2. **PyPI download-volume endpoint:** Which free, key-free API stays within rate limits without flaking CI (or should PyPI rely on age + existence + cross-registry if download stats prove unreliable)?
3. **Seed blocklist licensing:** Confirm exact license/terms before redistributing any subset of Spracklen et al.'s `205,474`-name corpus or CSA dataset; otherwise start with an empty/curated MIT seed file plus live API checks.
4. **Private GitHub repos in `uses:` / URL checks:** With default `GITHUB_TOKEN`, cross-repo private references return `404` (indistinguishable from non-existent repos) — define whether `trusted_orgs` skips existence blocking or converts `404` to `unverified` for org-internal URLs.
5. **External open-source launch timing:** Wait for `>= 2` weeks of clean dogfood operation across `combsmith` repos and confirm no free GHAS-independent GitHub native equivalent has shipped.

## Assumptions

1. Public registry APIs (`PyPI`, `npm`, `crates.io`, `proxy.golang.org`) remain unauthenticated and free for reasonable CI query volumes with caching and polite `User-Agent` headers.
2. Most `combsmith` PRs add `<= 20` new dependencies or workflow refs, keeping network fan-out well inside the `15s` p95 budget.
3. Org maintainers can enumerate internal/private package prefixes and legitimate shared cross-registry names in a compact `.slopguard.yml` without ongoing weekly maintenance.
4. Running SlopGuard strictly read-only beside `dependency-audit.yml` provides clean separation of concerns (existence/freshness/HalluSquatting vs known CVEs).
5. `combsmith` shadow-mode PR history contains enough real dependency and workflow diffs (`>= 50` PRs across org repos) to measure empirical FP rates before enforcing exit `2` in branch protection.
