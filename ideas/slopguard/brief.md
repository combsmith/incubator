---
artifact: brief
status: final
---

# Decision Brief — SlopGuard

- **Slug:** `slopguard`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/96 (merges #156 DepPhantom)
- **Author / owner:** don-petry
- **Status:** `ready-for-decision`
- **Last updated:** 2026-12-27

## 1. Problem

`combsmith` uses autonomous coding agents (such as `dev-lead`) to open pull requests that add and modify dependencies, yet its existing supply-chain checks — `.github/workflows/dependency-audit.yml` (CVE/advisory audit), SonarCloud, Dependabot, and SHA-pinned GitHub Actions — assume every added package or reference actually exists and already has advisory history. They cannot detect **phantom/non-existent packages**, **newly registered slopsquatting packages** with zero CVEs, **cross-registry naming collisions**, **non-existent GitHub Actions `uses:` refs**, or **HalluSquatting repo/skill-install URLs** introduced by LLMs. Peer-reviewed USENIX Security 2025 research (`https://www.usenix.org/conference/usenixsecurity25/presentation/spracklen`) documented `205,474` unique hallucinated package names across `576,000` samples (`5.2%` commercial / `21.7%` open-source averages), and July 2026 HalluSquatting findings (verified in [`docs/ideas-triage-2026-10.md`](../../docs/ideas-triage-2026-10.md)) showed `85%` repo and `100%` skill-installation hallucination rates plus `react-codeshift` propagating across `237` GitHub repositories.

## 2. Target user & JTBD

- **Who:** Primary user (dogfood): `combsmith` maintainers and autonomous-agent repo operators reviewing PRs from `dev-lead` and coding agents. Secondary user (if graduated externally): small-to-mid-size OSS and engineering teams running AI coding agents on GitHub without paying for GHAS or commercial endpoint proxies.
- **Job to be done:** When _an AI coding agent or contributor opens a pull request modifying dependency manifests, lockfiles, GitHub Actions workflows, or agent-install docs_, I want _a zero-secret, read-only CI gate that verifies newly introduced packages, Actions refs, and install URLs actually exist and flags young, low-download, or cross-registry-colliding additions without noisy false blocks_, so I can _block slopsquatting and HalluSquatting pre-merge alongside our existing CVE audit_.

## 3. Market & competitive context

Summary from [`market-research.md`](./market-research.md) (all repo facts verified `2026-12-26`):

- **CVE/advisory scanners** (`actions/dependency-review-action`, `google/osv-scanner`, `pypa/pip-audit`, `npm audit`) catch *known vulnerabilities* in real packages — blind to non-existent names, brand-new zero-CVE squat packages, cross-registry confusion, and Actions `uses:` existence.
- **Runtime wrapper** (`AikidoSec/safe-chain`, `2,000`★) blocks malware and `< 48h` packages at *install time* on `npm`/`pip`, not PR-diff review, `Go`/`cargo` (commercial tier), Actions `uses:`, or HalluSquatting URLs.
- **Existing slopsquatting CLIs** (`0xToxSec/slopcheck`, `4`★, MIT, **7 ecosystems** — correcting #96's "single-ecosystem" claim; `erayaha/slop-scan`, `1`★, MIT, `npm` only) prove feasibility, but per their READMEs lack PR lockfile-diff scoping, cross-registry collision checks, GitHub Actions `uses:` verification, HalluSquatting URL/skill-install scanning, SARIF output, `.slopguard.yml` org policy, and least-privilege defaults (`slopcheck`'s example Action uses `@main` and `pull-requests: write`).
- **The wedge:** One policy-aware, PR-diff-first CLI + composite GitHub Action covering `pip`, `npm`, `cargo`, `go`, GitHub Actions `uses:`, cross-registry collisions, and HalluSquatting repo/skill-install warnings — zero secrets, `contents: read`, SARIF/JSON/Markdown output.

## 4. Opportunity → solution

Mapped onto [`ost.md`](./ost.md):

- **Desired outcome (metric):** Zero hallucinated/non-existent packages or broken GitHub Actions `uses:` refs merged through PRs across dogfooded `combsmith` repos, with `< 2%` hard-block false-positive rate (target `0%` post-allowlist) and `p95 < 15s` PR check latency.
- **Opportunity addressed:** Pre-CVE existence, freshness, cross-registry, and HalluSquatting blind spot in automated PR pipelines receiving AI-authored diffs.
- **Proposed solution:** **SlopGuard** (merging #96 + #156) — multi-ecosystem CLI + composite GitHub Action scanning PR diffs with tiered severity:
  - **Hard block (exit `2`):** target package/module missing on registry; GitHub Actions `uses:` repo/ref/commit missing; curated hallucination blocklist match (not allowlisted).
  - **Warning (exit `0` / annotation):** age `< 30 days`; suspiciously low downloads (per-ecosystem configurable); cross-registry name collision not in allowlist; HalluSquatting repo URL or skill-install reference check.
  - **Policy & outputs:** optional `.slopguard.yml`, zero required secrets, `permissions: contents: read`, retry/backoff + caching for registry errors, SARIF / JSON / Markdown output.

## 5. Value & feasibility (rough)

- **Impact: High (for org supply-chain defense).** Closes a verified, active attack class that hits autonomous-agent workflows directly and complements `dependency-audit.yml` without duplicating CVE scanning.
- **Effort: Small (`1–2` weeks to internal dogfood spike).** Public registry HTTP APIs, lockfile diff parsing, and composite GitHub Action packaging require no backend, database, or paid API keys.
- **RICE Score (scoped conservatively to initial dogfood phase; internal reach):**
  - **Reach = `10`** (`combsmith` repos receiving agent PRs + workflow changes per quarter `[ASSUMPTION — internal org estimate; count exact active repos during spike]`).
  - **Impact = `2.0`** (High — prevents silent supply-chain compromise from hallucinated dependencies or Actions refs).
  - **Confidence = `0.8`** (`80%` — threat verified by USENIX Security 2025 + July 2026 HalluSquatting triage; false-positive rate on real PRs and build-vs-extend cost still need spike verification).
  - **Effort = `0.5`** person-months (~`2` weeks for focused internal POC).
  - **RICE = `(10 × 2.0 × 0.8) / 0.5 = 32.0`.** *(Re-score before any external product-repo launch once external user signal exists.)*

## 6. Riskiest assumptions & cheapest test

| # | Assumption | If wrong… | Cheapest test | Result |
|---|---|---|---|---|
| 1 | Tiered PR-diff checks keep false positives tolerable (`< 2%` hard-block, `< 10%` warning) without heavy manual allowlist churn | Maintainers/agents ignore or disable the gate | Replay `>= 50` historical dependency/workflow PRs across `combsmith` repos and measure hard-block + warning FP rates | **Offline wiring check passed (`2026-12-27`; real FP rate & multi-repo coverage pending live soak)** — `60` non-merge commits from one repo (`combsmith/incubator`, pinned at `c70e648`; `26` emitting `97` entries: `50` `github_actions`, `33` `pip`, `14` `install_url`; bundled blocklist active via `default_policy()`): using a hand-written offline transport that models listed public packages/repos as existing (fixed 2020 PyPI upload date), `0` hard blocks, `0` warnings, and `2` `unverified` (`combsmith/.github-private` degraded via `trusted_orgs`; pre-rename `petry-projects` refs in `9ba5de5` modeled as existing). This confirms extraction and rule wiring rather than real-world FP rate; the test covers one repo (`26` entry-bearing commits) rather than `>= 50` dependency/workflow PRs across multiple `combsmith` repos, so both multi-repo breadth and real FP rate remain pending the 2-week live CI shadow-mode soak. Seeded corpus: `60/60` (`100%`) phantom recall, `4/4` collisions + `4/4` HalluSquatting (`100%` warning flag rate), `5/5` controls clean (`0` `unverified`). |
| 2 | Public registry APIs (`PyPI`, `npm`, `crates.io`, `Go` proxy, GitHub) sustain CI burst traffic within `p95 < 15s` and fail safely on `429`/`5xx` | Flaky CI blocks merges or silently passes phantoms | Synthetic benchmark + simulated `429`/`503`/timeout harness with cache + backoff enabled | **Passed offline (`2026-12-27`)** — retry/backoff, positive-only TTL/ETag disk cache, and explicit `SG008` `unverified` reporting (never silent-clean) pass under simulated `429`/`503`/timeout/GitHub `403` rate-limit tests; offline replay compute `p95 = 30.59 ms` / `max = 119.82 ms` (`< 15s`). Live HTTP burst latency and rate-limit soak remain pending in the 2-week CI dogfood run. |
| 3 | Greenfield diff-first core is cleaner/cheaper than extending `0xToxSec/slopcheck` (MIT) | Wasted engineering reinventing 7 parsers | Half-day Week 1 evaluation cloning `slopcheck` and checking diff-mode, Actions `uses:`, SARIF, and YAML policy fit | **Passed (`2026-12-27`)** — verified `0xToxSec/slopcheck` (MIT, `4`★, Python, last pushed `2026-04-02T02:22:33Z`, `main`) via GitHub API + README: lacks `package-lock.json`/`Cargo.lock` PR-diff scoping, cross-registry collisions, Actions `uses:` ref/definition checks, HalluSquatting URL checks, SARIF v2.1.0, curated blocklists, YAML policy thresholds, and least-privilege defaults (`pull-requests: write`, `@main`, `actions/checkout@v4`). Greenfield POC justified; see [`pocs/slopguard/README.md`](../../pocs/slopguard/README.md). |
| 4 | HalluSquatting URL/skill-install regex extraction in changed Markdown/agent files catches real fake install targets without drowning normal docs PRs | High warning noise forces disabling URL checks | Run extractor over `20` recent Markdown/workflow PRs + seeded fake-repo/fake-skill fixtures | **Passed offline (`2026-12-27`)** — `4/4` (`100%`) seeded fake repo/skill/`npx`/`uvx` targets flagged (`SG007`). Across `23` Markdown-touching commits in the `60`-commit `combsmith/incubator` replay, `3` commits (`01eb733`, `2acb058`, `d4cb9e6`) emitted `14` `install_url` entries (all real public GitHub repos; `0` false warnings; noted: duplicate-line mentions repeat and rows mentioning `skill` tag as `ref_kind="skill"`). Live docs-PR noise check continues in the 2-week CI soak. |

## 7. Recommendation (go / no-go)

**Go — approve internal dogfood POC (`pocs/slopguard/`) first; defer standalone `combsmith/slopguard` repo graduation until POC gates pass.**

Per [`ideas/PACKAGE.md`](../PACKAGE.md), approval of this package authorizes an **internal dogfood spike inside `pocs/slopguard/`** (and running in **report-only/warning shadow mode** alongside `.github/workflows/dependency-audit.yml` on `combsmith` repos), **not** immediate public product-repo creation. As of `2026-12-27`, the offline POC validation gates (seeded corpus recall, `60`-commit `combsmith/incubator` replay, offline resilience/caching/hygiene checks, and `0xToxSec/slopcheck` adopt-vs-build evaluation) pass in [`pocs/slopguard/replay_eval.py`](../../pocs/slopguard/replay_eval.py) and [`pocs/slopguard/tests/test_graduation_gates.py`](../../pocs/slopguard/tests/test_graduation_gates.py) (see [`pocs/slopguard/README.md`](../../pocs/slopguard/README.md)); the **live 2-week CI dogfood soak** (live registry latency, rate-limit behavior, and shadow-mode PRs) remains the final pre-graduation gate.

**Graduation triggers to standalone `combsmith/slopguard` repo:**
1. **Recall on known phantom corpus:** `100%` hard-block detection across a seeded regression corpus of `>= 50` phantom/non-existent entries (`pip`, `npm`, `cargo`, `go`, and GitHub Actions `uses:` refs) plus `100%` warning-tier flag rate on seeded cross-registry collision and HalluSquatting URL fixtures.
2. **False-positive rate budget:** `< 2%` hard-block FPs (target `0%` once org internal/private prefix rules are configured) and `< 10%` warning FPs across a replay of `>= 50` real historical PRs in `combsmith` repos.
3. **Latency budget:** `p95 < 15s` per PR adding `<= 20` dependencies/Actions refs (and `< 45s` cold-cache on `<= 100`-entry manifests).
4. **Registry rate-limit & resilience handling:** Automated tests confirm retry/backoff, caching, and explicit `unverified` reporting (never silent-clean) under simulated HTTP `429`/`503`/timeout responses.
5. **Security & CI hygiene:** Zero required secrets, `permissions: contents: read`, SHA-pinned composite dependencies, valid SARIF/JSON/Markdown output, `>= 85%` test coverage, lint/typecheck/gitleaks clean, and a clear license check on any redistributed seed blocklist.
6. **Adopt-vs-build confirmation:** Recorded note confirming greenfield is justified over contributing PRs/forking `0xToxSec/slopcheck` (and verifying no free native GitHub check shipped in the meantime).

## 8. Open questions

- ~~Extend/fork `0xToxSec/slopcheck` (MIT) vs clean greenfield Python CLI~~ — **resolved `2026-12-27`:** greenfield stdlib-first Python POC justified (see [`pocs/slopguard/README.md`](../../pocs/slopguard/README.md)).
- Reliable, key-free download-count endpoint for `PyPI` (and omitting downloads cleanly for `Go` where `proxy.golang.org` lacks download counts).
- Redistribution license of Spracklen et al.'s `205,474`-name hallucination list before bundling any seed blocklist.
- Default behavior on transient registry outages during enforced runs: exit `0` with `unverified` warning annotation vs opt-in `--fail-on-registry-error` (exit `3`).
- External release timing: wait for `>= 2` weeks of clean internal `combsmith` dogfooding before deciding whether to open-source `combsmith/slopguard`.
