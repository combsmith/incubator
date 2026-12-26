---
artifact: brainstorm
status: final
---

# Brainstorm — SlopGuard: Hallucinated Dependency & Resource Gate for AI-Authored PRs

- **Slug:** `slopguard`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/96 (primary) & https://github.com/combsmith/incubator/discussions/156 (merged DepPhantom)
- **Last updated:** 2026-12-26

## Problem space

`combsmith` already runs autonomous coding agents (such as `dev-lead`) that author pull requests and introduce or bump dependencies, alongside established supply-chain hygiene: `.github/workflows/dependency-audit.yml` (org-wide CVE/advisory audit), SHA-pinned third-party GitHub Actions (`.github/workflows/ci.yml`), SonarCloud, and Dependabot. None of those controls answer a prior, simpler question: **does the newly added package, Go module, GitHub Action ref, repository URL, or skill install target actually exist as a trustworthy resource — or did an LLM fabricate a name an attacker can squat?**

Two converging failure modes motivate combining Discussion #96 (`SlopGuard`) and Discussion #156 (`DepPhantom`):

1. **Slopsquatting & phantom packages:** Peer-reviewed USENIX Security 2025 research by Spracklen et al. (`https://www.usenix.org/conference/usenixsecurity25/presentation/spracklen`) tested `16` LLMs across `576,000` Python/JavaScript samples and found `205,474` unique hallucinated package names (averaging `5.2%` on commercial models and `21.7%` on open-source models). Attackers can pre-register recurring hallucinated names so `pip install` or `npm install` silently fetches attacker code with zero prior CVE history.
2. **HalluSquatting & cross-registry confusion:** Verified in [`docs/ideas-triage-2026-10.md`](../../docs/ideas-triage-2026-10.md) (`2026-10-19`), July 2026 HalluSquatting research (Tel Aviv University, Technion, Intuit) demonstrated that autonomous agents execute end-to-end attacks when fetching hallucinated repo URLs (`85%` repo hallucination rate) or skill-install sources (`100%` skill installation hallucination rate), and the hallucinated npm name `react-codeshift` propagated into `237` GitHub repositories per the Cloud Security Alliance note. Discussion #156 adds cross-registry confusion (e.g., an LLM hallucinating a Python package name that happens to be registered on npm).

Framing the problem broadly before narrowing: we need a **low-friction, read-only PR gate** that complements `dependency-audit.yml` by catching non-existent, freshly squatted, cross-registry-colliding, or HalluSquatting-prone additions *before* merge — without drowning reviewers in false positives from legitimate shared names or breaking CI when a public registry hiccups.

## Ideas explored

| Idea | Promise | Why kept / dropped |
|---|---|---|
| **Two separate tools (`SlopGuard` #96 + `DepPhantom` #156)** | Keep typosquat/age checks separate from phantom/cross-registry checks | **Merged (dropped split):** Both parse the same PR manifest/lockfile diffs and hit the same public registry APIs (`PyPI`, `npm`, `crates.io`, `Go`). Splitting doubles CI latency, config files, and maintenance for one unified threat model. |
| **Adopt `0xToxSec/slopcheck` as-is** | Already MIT-licensed, supports 7 ecosystems (`PyPI`, `npm`, `crates.io`, `Go`, `RubyGems`, `Maven`, `Packagist`), exit codes `0/1/2/3`, `.slopcheck` allowlist | **Defer build-vs-extend decision to Week 1 spike:** Closer inspection on `2026-12-26` corrected Discussion #96's claim that `slopcheck` is single-ecosystem. However, its README omits PR lockfile diffing (`package-lock.json`, `Cargo.lock`), cross-registry collision checks, GitHub Actions `uses:` existence checks, HalluSquatting URL/skill-install scanning, SARIF output, and YAML org policy, and it has low adoption (`4` stars, last pushed `2026-04-02`). Keep an explicit spike gate evaluating fork/PR vs greenfield. |
| **Adopt `AikidoSec/safe-chain` as the PR gate** | Strong runtime package-manager wrapper (`2,000` stars) blocking malware and packages `< 48h` old on `npm`/`pip`/`uv`/`poetry` | **Complementary, not a replacement:** Intercepts *install time* on dev laptops and builds, not PR-time manifest diffs, cross-registry collisions, GitHub Actions `uses:` refs, or HalluSquatting repo/skill references; Go/Rust/Skills.sh require commercial Device Protection. Recommend alongside SlopGuard if runtime defense is desired later. |
| **Full domain-hallucination scanner (`~250k` domains)** | Flag every unregistered domain mentioned anywhere in repo code/docs | **Dropped from v1:** High noise (placeholder URLs, example domains, RFC 2606 hosts, internal endpoints), WHOIS/DNS rate limits, and weaker precision than dependency + Actions + skill-install targets. Note that the `~250k` figure is `[bot-cited in #96 weekly update; verify primary source]`. Revisit only if v1 misses real incidents. |
| **Binary fail-all on any suspicious signal** | Maximum strictness (fail CI on `< 30` days, low downloads, or any cross-registry name hit) | **Dropped:** Legitimate packages routinely share names across ecosystems (e.g., `requests`, `click`, `yaml`) and brand-new releases of valid tools happen daily. Uncalibrated blocking would train developers and agents to disable the check. |
| **Hosted SaaS / centralized hallucination-DB service** | Crowd-sourced live phantom feed + dashboard | **Dropped:** Adds operational cost, secret management, privacy friction, and single-point-of-failure latency. A static, versioned seed list (citing Spracklen et al. / CSA datasets) plus direct public registry queries keeps SlopGuard zero-secret and self-contained. |
| **Package-manager proxy / runtime install interceptor** | Block `pip install` / `npm install` on laptops and agent sandboxes | **Out of v1 scope:** Overlaps directly with `AikidoSec/safe-chain` and belongs in runtime agent sandboxing (see Cluster 8 / AgentFirewall), not a PR-diff gate. |
| **SlopGuard v1 — Multi-ecosystem PR-diff CLI + composite GitHub Action with tiered severity** | Single read-only tool scanning PR diffs across `pip`, `npm`, `cargo`, `go`, and GitHub Actions `uses:`, plus warning-tier cross-registry collisions and HalluSquatting repo/skill-install URL checks, `.slopguard.yml` policy, and SARIF/JSON/Markdown output | **Selected:** Highest leverage per line of code, zero required secrets, directly closes the blind spot left by `dependency-audit.yml` in `combsmith` agent PRs. |

## Selected direction

Build **SlopGuard** first as an **internal dogfood POC** (disposable spike in `pocs/slopguard/` within `combsmith/incubator`, evaluating whether extending `0xToxSec/slopcheck` is cheaper than a minimal greenfield core) before graduating to a standalone `combsmith/slopguard` repo.

Core v1 design:

- **PR-diff first (not full-repo noisy scans by default):** Inspect newly added or changed entries in `pip` (`requirements*.txt`, `pyproject.toml`), `npm` (`package.json`, `package-lock.json`), `cargo` (`Cargo.toml`, `Cargo.lock`), `go` (`go.mod`), and GitHub Actions workflows (`uses:` owner/repo + ref/SHA existence). Full-repo mode remains available as an explicit CLI flag for initial audits.
- **Tiered severity model:**
  - **Hard block (exit `2`):** Package/module does not exist on its target registry; referenced GitHub Actions repo, tag, branch, or commit SHA does not exist; or entry matches the curated hallucination blocklist (and is not allowlisted).
  - **Warning (exit `0` + PR annotation / report entry):** Package registered `< 30 days` ago; suspiciously low downloads (per-ecosystem threshold, default `< 100` where registry stats exist); cross-registry name collision (added package name exists on another tracked registry and is not in the allowlist); or unverified HalluSquatting-class repository URL / skill-install command introduced in changed docs, agent instructions, or scripts.
  - **Error / degraded registry (explicit, never silent-clean):** Retries with exponential backoff and ETag/disk caching; reports `unverified` clearly in SARIF/JSON/Markdown with configurable fail behavior (default soft-warn vs `--fail-on-registry-error` exit `3`).
- **Org policy & zero-secret operation:** Optional `.slopguard.yml` for allowlists (private package prefixes, legitimate shared cross-registry names, trusted GitHub orgs), per-ecosystem age/download thresholds, and check toggles. Runs with `permissions: contents: read` and zero required secrets (using only the default `GITHUB_TOKEN` when checking Actions/repo URLs if provided).
- **Composable outputs:** Emit SARIF (for GitHub Code Scanning), JSON (for programmatic/agent consumption), and Markdown (for `$GITHUB_STEP_SUMMARY` and optional PR comments).
- **Dogfood integration:** Run alongside — never replacing — `.github/workflows/dependency-audit.yml` across `combsmith` repos that receive `dev-lead` or coding-agent PRs.

## Open questions

1. **Extend vs greenfield:** During Week 1 of the spike, is it lower effort to contribute/fork `0xToxSec/slopcheck` (MIT) or write a clean diff-focused Python/Go CLI tailored to lockfile diffs, Actions `uses:`, SARIF, and `.slopguard.yml`?
2. **Download-count API reliability:** Which public APIs give stable download counts for `PyPI` (e.g., `pypistats.org` vs BigQuery-free alternatives), `crates.io` (native API), and `Go` (proxy has no download count — should Go omit download heuristics cleanly)?
3. **GitHub Actions `uses:` rate limits:** Unauthenticated GitHub API requests are tightly rate-limited (`60/hr` per IP); `GITHUB_TOKEN` (`contents: read`) lifts this for Actions runners, so confirm how unauthenticated local CLI usage handles `uses:` checks (`git ls-remote` vs API).
4. **Curated hallucination blocklist governance:** Which public dataset license allows redistribution of known-phantom seed names (Spracklen et al. USENIX Security 2025 artifact, CSA note), and how often should the seed list refresh without becoming a maintenance burden?
5. **Skill-install URL parsing scope:** Which concrete patterns should trigger warning-tier HalluSquatting checks in v1 (e.g., `git clone`, `curl ... | sh`, `npx`, `uvx`, `gh repo clone`, `skills` CLI commands in `*.md` / `.github/` / `AGENTS.md`) without flooding normal docs PRs?
