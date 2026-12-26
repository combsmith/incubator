---
artifact: market-research
status: final
---

# Market Research — SlopGuard: Hallucinated Dependency & Resource Gate for AI-Authored PRs

- **Slug:** `slopguard`
- **Last updated:** 2026-12-26

Scope: Open-source and adjacent developer-security tools addressing AI-hallucinated dependencies (slopsquatting), cross-registry confusion, non-existent GitHub Actions references, and HalluSquatting (repo/skill-install URL hallucinations). Repository metadata and READMEs were checked directly via the GitHub API on `2026-12-26`; academic claims are separated into externally verified primary findings vs unverified bot citations from Discussions #96 and #156.

## How it's solved today

| Alternative | What it does well | Where it falls short | Pricing / model |
|---|---|---|---|
| **`0xToxSec/slopcheck`** (`https://github.com/0xToxSec/slopcheck`) | Checked `2026-12-26`: `4`★, Python, last pushed `2026-04-02`. Supports **7 ecosystems** (`PyPI`, `npm`, `crates.io`, `Go`, `RubyGems`, `Maven`, `Packagist`); detects non-existent packages, age `< 7` days, `< 100` downloads, LLM naming patterns, Levenshtein typosquats, missing repo links; `.slopcheck` allowlist, `--json`, `--fix`, `slopcheck install` wrapper, git hook, exit codes `0/1/2/3`, GitHub Action (`0xToxSec/slopcheck@main`). | Per README (`2026-12-26`): scans full manifest files rather than PR diffs (no `package-lock.json` or `Cargo.lock` listed); no cross-registry collision check; no GitHub Actions `uses:` ref verification; no HalluSquatting repo/skill-install URL checks; no curated hallucination blocklist, SARIF output, or YAML policy thresholds; example Action uses floating `@main` and `pull-requests: write`. Internal source not audited (`unknown — needs discovery` for undocumented flags). | MIT OSS (free) |
| **`erayaha/slop-scan`** (`https://github.com/erayaha/slop-scan`) | Checked `2026-12-26`: `1`★, JavaScript, zero runtime deps, last pushed `2026-08-29`. Parses `.js`/`.ts`/`.md` for `npm install`, `npx`, `require()`, `import`; checks npm existence + weekly download threshold (default `500`); ships GitHub Action (`erayaha/slop-scan@v1`). | Per README (`2026-12-26`): single-ecosystem (`npm` only); no `pip`, `cargo`, `go`, or GitHub Actions `uses:` checks; no cross-registry collision, age check, allowlist/policy YAML, or SARIF output noted in README (`unknown — needs discovery` for undocumented features). | MIT OSS (free) |
| **`AikidoSec/safe-chain`** (`https://github.com/AikidoSec/safe-chain`) | Checked `2026-12-26`: `2,000`★, JavaScript, last pushed `2026-12-24`. Free, tokenless **runtime CLI wrapper** around `npm`/`npx`/`yarn`/`pnpm`/`bun`/`pip`/`uv`/`poetry`/`uvx`/`pipx`/`pdm`; blocks known malware and packages newer than **48 hours** before installation. | Protects *install time* on developer machines/CI, not PR-diff review or GitHub Actions `uses:` refs, cross-registry collisions, or HalluSquatting repo/skill URLs. Broader ecosystems (`Go`, `Rust`, `Skills.sh`, centralized org policy) live in commercial **Aikido Device Protection** (pricing `unknown — needs discovery`). License field returned `NOASSERTION` via GitHub API (custom/non-SPDX; inspect before redistribution). | Free CLI wrapper; paid Device Protection |
| **`actions/dependency-review-action`** (`https://github.com/actions/dependency-review-action`) | Checked `2026-12-26`: `942`★, TypeScript, last pushed `2026-12-24`. Official GitHub PR-diff action checking **known CVEs** and **SPDX license allow/deny lists** across lockfiles/manifests; blocks merges via branch protection. | Structural blind spot: evaluates *known vulnerabilities and licenses* in indexed packages, not whether a newly introduced package exists, was freshly registered to squat an AI hallucination, collides across registries, or references a fake GitHub Action / repo URL. | MIT OSS; free on public repos, requires GHAS / GitHub Code Security on private repos |
| **`google/osv-scanner`** (`https://github.com/google/osv-scanner`) | Checked `2026-12-26`: `11,877`★, Go, last pushed `2026-12-23`. Fast multi-ecosystem lockfile/SBOM scanner backed by OSV advisories (including indexed malicious-package feeds once published). | Reactive against newly minted slopsquats: a phantom or brand-new package with no advisory yet passes cleanly. Does not check package existence, age, cross-registry collisions, Actions `uses:` refs, or HalluSquatting URLs. | Apache-2.0 OSS (free) |
| **`pypa/pip-audit`** (`https://github.com/pypa/pip-audit`) / **`npm audit`** | Checked `2026-12-26`: `pip-audit` `1,435`★, Python, Apache-2.0, last pushed `2026-12-23`. Standard CVE/advisory scanners for Python and npm (baseline class used alongside `combsmith`'s `.github/workflows/dependency-audit.yml`). | Single-ecosystem CVE scanners. Do not catch phantom names, newly registered zero-CVE squat packages, cross-registry confusion, or non-existent workflow/skill URLs; `pip-audit` resolution can fail or execute build steps if unisolated (`unknown — needs discovery` for latest `--no-deps`/lockfile modes). | Apache-2.0 (`pip-audit`) / bundled with `npm` |
| **Manual code review & SHA-pinning** | Experienced reviewers recognize popular packages; `combsmith` already SHA-pins third-party Actions in `.github/workflows/ci.yml`. | Does not scale to high-volume autonomous agent PRs (`dev-lead`), subtle conflation names (e.g., `react-codeshift`), or transitive lockfile additions. | Free (high human labor) |

> **Correction to Discussion #96:** Discussion #96 characterized `0xToxSec/slopcheck` as "single-ecosystem". Direct inspection of `0xToxSec/slopcheck` README on `2026-12-26` confirms it covers `7` ecosystems (`PyPI`, `npm`, `crates.io`, `Go`, `RubyGems`, `Maven`, `Packagist`). The real gap is not raw ecosystem count — it is PR-diff precision, cross-registry checks, Actions `uses:` + HalluSquatting URL coverage, SARIF/policy integration, least-privilege CI defaults, and maintenance momentum.

## The gap / wedge

Existing tools leave four combined gaps unaddressed in a single, zero-secret, least-privilege PR gate:

1. **PR-diff verification across manifests, lockfiles, and GitHub Actions `uses:`:** Vulnerability scanners (`dependency-review-action`, `osv-scanner`, `pip-audit`, `npm audit`) assume added packages are real and check *advisory history*. Existing slopsquatting CLIs (`slopcheck`, `slop-scan`) lack lockfile-diff scoping plus GitHub Actions `uses:` repo/ref/SHA existence verification in the same pass.
2. **Tiered policy separating hard phantoms from noisy heuristics:** Binary pass/fail triggers fatigue. Separating **hard block** (non-existent target package, non-existent Actions repo/ref, curated hallucination blocklist) from **warning** (age `< 30d`, low downloads, cross-registry name collision, HalluSquatting repo/skill-install URL) keeps merge blocks crisp while surfacing real risk signals.
3. **Cross-registry confusion + HalluSquatting resource coverage:** Neither `slopcheck` nor `slop-scan` checks whether a newly added dependency collides across ecosystems (e.g., Python hallucination existing on npm) or flags hallucinated repository / skill-install URLs introduced in agent instructions and docs.
4. **Least-privilege CI & org-standard outputs:** Zero required secrets, `permissions: contents: read`, SHA-pinned composite usage, `.slopguard.yml` org policy (shared-name allowlists, internal prefixes, per-ecosystem thresholds), and native **SARIF + JSON + Markdown** output fit orgs already running `dependency-audit.yml` without requiring commercial endpoint agents; the PR gate, annotations, step summary, and JSON/SARIF artifacts need no GHAS, though uploading SARIF to Code Scanning on private/internal repos requires GHAS / GitHub Code Security.

## Market signal

### Verified primary evidence

- **USENIX Security 2025 Distinguished Paper (Spracklen et al.):** *"We Have a Package for You! A Comprehensive Analysis of Package Hallucinations by Code Generating LLMs"* (`https://www.usenix.org/conference/usenixsecurity25/presentation/spracklen`) evaluated `16` commercial and open-source LLMs across `576,000` Python and JavaScript code samples and identified **`205,474` unique hallucinated package names** (`5.2%` average hallucination rate for commercial models; `21.7%` for open-source models).
- **HalluSquatting research (July 2026) & `react-codeshift` incident:** Externally verified in [`docs/ideas-triage-2026-10.md`](../../docs/ideas-triage-2026-10.md) (`2026-10-19`). Researchers at Tel Aviv University, the Technion, and Intuit documented end-to-end agent exploitation via predictable hallucinated resources (`85%` repo hallucination rate, `100%` skill-installation hallucination rate), and the Cloud Security Alliance note reported the hallucinated npm name `react-codeshift` spreading to `237` GitHub repositories.
- **Commercial supply-chain firewall traction:** `AikidoSec/safe-chain` reached `2,000` GitHub stars (checked `2026-12-26`) offering free 48-hour cooling-off protection for `npm`/`pip`, demonstrating real developer demand for pre-CVE supply-chain controls.
- **Direct org dogfood signal:** `combsmith` runs autonomous PR-authoring agents (`dev-lead`) and maintains `.github/workflows/dependency-audit.yml` (`dependency-audit/v2-stable`) for CVE checks on existing packages, leaving newly hallucinated packages and unverified Actions refs uncovered.

### Unverified bot-cited claims (do NOT treat as settled facts)

The following figures appeared in Discussions #96 and #156 without primary verification during triage; they require primary-source confirmation before any external marketing or sizing claim:

- Phoenix Security `"4.5x"` H1 2026 vs 2025 package compromise volume `[bot-cited in #96; verify primary source]`.
- `"127"` hallucinated names shared across Claude, GPT, Gemini, and DeepSeek `[bot-cited in #96; verify primary source]`.
- `"CSA April 2026"` analyzing `"2.23M"` code samples with `"19.7%"` hallucinated names `[bot-cited in #156; verify primary source — note #156 conflates the 205,474 unique-name count from the USENIX Security 2025 Spracklen et al. paper]`.
- `"43%"` deterministic repeat rate and `"51% fabrications / 38% conflations / 13% typos"` breakdown `[bot-cited in #96/#156; verify primary source]`.
- `"8.7%"` of Python hallucinations existing as valid npm packages `[bot-cited in #96/#156; verify primary source]`.
- Malicious npm package `unused-imports` (`~233` weekly downloads, Feb 2026) and fake `huggingface-cli` (`30,000+` downloads in 3 months) `[bot-cited in #96/#156; verify primary source]`.
- Palo Alto Networks `"~250,000"` unregistered hallucinated domains `[bot-cited in #96 weekly update; verify primary source]`.
- Veracode `"45%"` of AI-generated code introducing OWASP Top 10 flaws `[bot-cited in #156; verify primary source]`.
- npm publish-time malware scanning launch date (`July 28, 2026`) and two arXiv papers (`June 2026`, `August 2026`) `[bot-cited in #96/#156; verify primary source]`.
- Self-reported claim in `erayaha/slop-scan` README of `"128 unclaimed npm package names"` found by Aikido (Jan 2026) — cited as vendor/tool-README statement, not independently verified.

**Market sizing:** Total addressable market dollar figures are `unknown — needs discovery`; no paid revenue target is assumed for v1 (open-source org-internal dogfood tool first).

## Risks & unknowns

- **Registry API rate limits & ephemerality:** Public `PyPI`, `npm`, `crates.io`, `Go` proxy, and GitHub REST APIs enforce rate limits (`HTTP 429`, and `HTTP 403` with `X-RateLimit-Remaining: 0`/`Retry-After` for the GitHub REST API) and transient `5xx` errors; `proxy.golang.org` does not expose download counts (`unknown — needs discovery` whether an alternative reliable Go telemetry API exists).
- **Legitimate shared names & private registries:** Internal/scoped packages (`@myorg/*`, private PyPI indexes) and legitimate cross-registry packages (`requests`, `yaml`) will trigger false positives unless `.slopguard.yml` prefix/allowlist rules are effortless.
- **HalluSquatting URL extraction precision:** Extracting arbitrary repo/skill-install URLs from Markdown risks noisy warnings on example snippets (`https://github.com/org/repo`), placeholder docs, or private repos inaccessible to `GITHUB_TOKEN`.
- **Incumbent response risk:** `AikidoSec` or GitHub (`dependency-review-action`) could add package-existence and minimum-age PR checks natively at any time — which reinforces keeping v1 lean and dogfood-driven (if an incumbent ships it free and MIT/GHAS-free, adopt rather than maintain).
- **Blocklist freshness & licensing:** Redistribution terms for Spracklen et al.'s `205,474`-name list and other public hallucination datasets are `unknown — needs discovery` until inspected.
- **Build-vs-extend ambiguity:** `0xToxSec/slopcheck` is MIT-licensed and already parses 7 ecosystems; verify whether extending it is cheaper than maintaining a fresh parser stack.
