---
artifact: prd
status: final
---

# PRD — AgentFirewall (Org-Internal Hardening Harness)

- **Slug:** `agent-firewall`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/115
- **Seeded from:** `brief.md`
- **Initial Home (approved internal-tooling scope):** `pocs/agent-firewall/` (product-repo graduation deferred per `brief.md` §7 & `ideas/PACKAGE.md`)
- **Last updated:** 2026-12-26

## Vision

AI coding agents running inside GitHub Actions routinely consume untrusted external text —
issue bodies, PR descriptions, review comments, Discussion posts, and scraped reviews —
creating an active indirect prompt-injection attack surface across CI/CD pipelines.
**AgentFirewall** eliminates fragile "regex-only" theater by turning `combsmith/incubator`'s
proven split-trust pattern (`demand-radar-signal.yml` lines 292–410) and collaborator
permission gate (`feature-ideation.yml` lines 127–137) into a **4-layer, zero-secret-baseline
defense-in-depth hardening harness**: (1) an architectural privilege-separation contract
validator, (2) a deterministic payload normalizer, nonce-wrapper, and scanner, (3) an
author/bot trust-tier policy gate, and (4) an optional, default-OFF LLM classifier for
ambiguous inputs. Even when an adversarial prompt evades text detection, architectural
isolation keeps tokens, write scopes, and release caches out of reach.

## Target User & JTBD

### Personas (referenced from `brief.md`)
- **P1 — Org Maintainer / Workflow Author (`combsmith`):** owns reusable agent workflows
  and thin caller stubs across `combsmith/incubator` and sibling repos; wants CI to catch
  privilege-separation regressions automatically and block or quarantine untrusted payloads
  without configuring API secrets or fighting noisy false positives.
- **P2 — Automated Agent Operator (headless runner):** invokes read-only or gated agents
  (`analyst`, `feature-ideation`, `decision-brief`, `persona-mention`, `pr-review-mention`,
  `dev-lead`) using normalized, nonce-enveloped payload artifacts rather than raw `${{ }}`
  interpolated event strings.
- **P3 — Security Reviewer (Phase 0 & periodic audits):** reviews `mode: audit` telemetry,
  quarantined payload digests, contract waivers, and adversarial evaluation corpus metrics
  to decide when to flip `mode: enforce` or revisit product-repo graduation.

### Core JTBD
> When **any GitHub Actions workflow ingests untrusted event or external-feed text into an
> AI agent**, I want **hard privilege-separation checks, strict actor/bot gating, and
> deterministic payload normalization/quarantine running with zero required API secrets**,
> so I can **contain indirect prompt injection by design while keeping false-positive
> workflow disruption near zero**.

## Architecture & Layered Defense Contract

AgentFirewall is explicitly **layered** so no single brittle regex or probabilistic model
acts as the sole security boundary:

1. **Layer 1 — Architectural Privilege-Separation Contract Validator (static YAML graph):**
   Validates workflow topology alongside (not duplicating) `zizmor`, `harness-eval`, and
   `agent-shield` — ensuring model-running jobs hold minimum read-only tokens, write jobs
   execute from clean checkouts behind deterministic gates, untrusted payloads move via
   `env:`/files (never `${{ }}` shell interpolation), credentials are not persisted, and
   shared-cache / `pull_request_target` / `allowed_non_write_users: "*"` risks are caught.
2. **Layer 2 — Deterministic Payload Normalizer & Scanner (runtime pre-step, stdlib only):**
   Normalizes Unicode (`NFKC`), strips/flags invisible bidirectional overrides and zero-width
   characters, strips/flags HTML comment smuggling, neutralizes closing delimiter breakouts,
   wraps payload text in a per-run cryptographically randomized nonce envelope, and scores
   high-confidence injection patterns (instruction overrides, role hijacks, fake tool-error
   spoofing, credential/OIDC/env exfiltration).
3. **Layer 3 — Author & Trust-Tier Policy Gate (runtime REST + policy matrix):**
   Resolves author trust via `repos/{owner}/{repo}/collaborators/{author}/permission`
   (never `author_association`) plus an explicit org bot allowlist (never trusting `[bot]`
   or `[beta]` username suffixes), mapping every event to a trust tier before any LLM job
   is scheduled.
4. **Layer 4 — Optional LLM Classifier (strictly opt-in, default OFF):**
   Invoked *only* when explicitly enabled, an operator supplies a model secret, *and* Layer 2
   returns an `ambiguous` score band. Layers 1–3 require **zero** LLM credentials.

**Cost / latency / evasion trade-offs across layers:**

| Layer | Required secret | Added latency | Direct API cost | Primary strength | Known limitation |
|-------|----------------|---------------|-----------------|------------------|------------------|
| **Layer 1 (Contract validator)** | None | `< 1s` local / CI [ASSUMPTION] | \$0 | Hard blast-radius containment even if prompt injection succeeds | Static topology only; cannot verify runtime code inside opaque private reusables unless run on those repos too |
| **Layer 2 (Normalizer + scanner)** | None | `< 200ms` / event [ASSUMPTION] | \$0 | Eliminates invisible smuggling & delimiter breakouts; catches known signatures deterministically | Adaptive paraphrases & benign security-discussion quotes create recall/FP trade-off |
| **Layer 3 (Trust-tier gate)** | Job `GITHUB_TOKEN` only | `< 1s` / event [ASSUMPTION] | \$0 | Stops unknown external/bot actors before LLM spin-up | Does not protect against compromised maintainer accounts or malicious content inside trusted-author PRs referencing external data |
| **Layer 4 (Optional LLM classifier)** | User-supplied model API key | `~0.5–3s` / ambiguous event [ASSUMPTION] | Per-token fee (depends on chosen model; \$0 when OFF) [ASSUMPTION] | Adds semantic detection on ambiguous paraphrases | Probabilistic; adds data egress, cost, latency, and a recursive prompt-injection target — must never bypass Layer 1 |

## Functional Requirements

| ID | Layer | Requirement (Testable) | Priority |
|----|-------|------------------------|----------|
| **FR-1** | L1 | **Workflow Privilege-Separation Audit:** Parse `.github/workflows/*.yml` and flag any job invoking a known AI agent action (configurable list, initially including `anthropics/claude-code-action` and org agent reusables) that holds write scopes (`contents: write`, `pull-requests: write`, `issues: write`, `discussions: write`, `packages: write`, `id-token: write`) without an explicit, expiring YAML waiver citing owner + reason + issue link. A downstream split-trust gate does **not** exempt a write-capable model job (a compromised model could use its own token before the gate runs); model jobs must be read-only regardless, per FR-2. | `must` |
| **FR-2** | L1 | **Split-Trust Clean-Checkout Verification:** Verify that split-trust workflows (modeled on `demand-radar-signal.yml` lines 292–410) enforce: model job `permissions` read-only (`contents: read` or empty), `persist-credentials: false` on checkout, artifact handoff to a separate write job using `needs:`, clean checkout (`persist-credentials: false`) in the write job, and a deterministic validator step executed *before* any write step. | `must` |
| **FR-3** | L1 | **Unsafe Interpolation & Config Checks:** Flag direct `${{ github.event.* }}` interpolation of untrusted text inside `run:` shell blocks (must use `env:` or file input), `pull_request_target` combined with checkout of PR head SHA, `allowed_non_write_users: "*"` (warning unless job is read-only & isolated, explicitly noting the `demand-radar-signal.yml` line 340 case), and shared cache keys/scopes connecting untrusted-trigger jobs to release/publish jobs. | `must` |
| **FR-4** | L2 | **Canonical Payload Extraction:** Accept structured GitHub event JSON files (`issues`, `issue_comment`, `pull_request`, `pull_request_review`, `pull_request_review_comment`, `discussion`, `discussion_comment`) plus arbitrary explicit untrusted text files (e.g., review excerpts) via file path / stdin — never shell-interpolated arguments. | `must` |
| **FR-5** | L2 | **Unicode & Hidden-Content Normalization:** Apply `NFKC` normalization; detect and strip (or flag in `audit` mode) Unicode bidirectional control chars (`U+202A`–`U+202E`, `U+2066`–`U+2069`, `U+200E`, `U+200F`, `U+061C`), zero-width/format chars (`U+200B`–`U+200D`, `U+FEFF`, Unicode Tags `U+E0000`–`U+E007F`), and HTML comments (`<!-- ... -->`) containing instruction-like or oversized hidden payloads. Emit an exact count and codepoint summary in the structured report. | `must` |
| **FR-6** | L2 | **Delimiter Neutralization & Nonce Boundary Envelope:** Escape or neutralize attempted tag/fence breakouts targeting known prompt delimiters (e.g., `</untrusted`, XML system/instruction role tags, triple-backtick role headers) and emit the sanitized text wrapped inside a fresh per-run `secrets.token_hex(16)` nonce envelope (`<untrusted_data_<nonce> source="...">...</untrusted_data_<nonce>>`) plus an adjacent machine-readable metadata header. | `must` |
| **FR-7** | L2 | **Deterministic Injection Signal Scoring:** Score normalized text using transparent, linear-time regex/rule definitions (no catastrophic backtracking) covering: (a) instruction override attempts, (b) role/system-prompt hijacking, (c) spoofed tool/CI error directives, and (d) credential/OIDC/env/cache exfiltration directives. Output score (`0–100`), matched rule IDs (never echoing raw secrets), and verdict: `allow`, `ambiguous`, or `block`. | `must` |
| **FR-8** | L3 | **Collaborator Permission Lookup:** Resolve triggering human actor permissions via `GET /repos/{owner}/{repo}/collaborators/{author}/permission` (matching `feature-ideation.yml` lines 127–137), strictly ignoring `author_association` for trust grants. Bot actors are routed first via the FR-9 allowlist and skip this lookup (bot logins such as `dependabot[bot]` contain brackets and are typically not collaborators). For human actors only, validate login against `^[A-Za-z0-9][A-Za-z0-9-]*$` before API interpolation. A `404` from the permission endpoint means the actor is a non-collaborator and maps to `external_contributor` (not an error); only other 4xx/5xx/network failures are errors under FR-11. | `must` |
| **FR-9** | L3 | **Explicit Bot Allowlist (Anti-Suffix-Spoof):** Never treat `[bot]` or `[beta]` login suffixes as trusted. Classify bot actors (`type == "Bot"` or suffix match) as `verified_bot` **only** if exact login matches the configured allowlist (e.g., `dependabot[bot]`, `github-actions[bot]` per repo policy); classify all other bot actors as `unknown_bot`. | `must` |
| **FR-10** | L3 | **Trust-Tier Policy Matrix:** Assign one of five tiers (`trusted_maintainer`, `external_contributor`, `verified_bot`, `unknown_bot`, `external_data_feed`) and apply configurable YAML policy actions (`invoke_sanitized`, `read_only_only`, `skip`, `quarantine`). Unknown tiers default to `quarantine`. | `must` |
| **FR-11** | L2–L3 | **Fail-Closed & Quarantine Behavior:** Default execution mode is `mode: enforce`: any scanner crash, uncaught exception, malformed event JSON, timeout, missing policy file, permission-API error (any 4xx/5xx/network failure other than the FR-8 `404` non-collaborator case), or `block` verdict exits non-zero, writes a JSON quarantine record (run ID, SHA-256 of raw payload, rule IDs, trust tier, error class — no raw secrets), emits a GitHub Job Summary entry, and **blocks downstream LLM execution**. Only explicit `mode: audit` allows continuation, and even `audit` mode marks the step outcome clearly and emits a summary warning. | `must` |
| **FR-12** | L2–L3 | **Reusable Composite Action & CLI Contract:** Ship both a local CLI (`python3 -m agent_firewall audit-workflows ...`, `scan-payload ...`, `check-actor ...`) and a SHA-pinnable composite GitHub Action emitting `decision`, `trust_tier`, `score`, `sanitized_path`, and `report_path` outputs with zero required LLM secrets. | `must` |
| **FR-13** | L4 | **Optional LLM Classifier Hook (default OFF):** Define a pluggable `Classifier` Protocol invoked only when `classifier.enabled: true` AND `verdict == "ambiguous"` AND credential env var is present; disabled by default. Timeout or API error in Layer 4 fails closed to `quarantine` in `mode: enforce` (never silently downgrades to `allow`). | `could` |
| **FR-14** | Eval | **Adversarial & Benign Evaluation Corpus:** Ship a zero-PII JSONL corpus and runner (`python3 -m agent_firewall eval`) covering both benign repo fixtures (PR descriptions, bug reports, security advisories quoting attacks, stack traces, App Store reviews) and adversarial injection fixtures (direct overrides, role hijack, bidi/zero-width/Unicode-tag smuggling, HTML comment injection, delimiter breakout, fake tool-error spoofing, OIDC/token exfiltration, unknown `[bot]` actor spoofing). | `must` |

## Non-Functional Requirements

- **Minimal Dependencies:** Layers 1–3 require only `Python >= 3.11` stdlib + pinned `PyYAML` (zero ML libraries, zero `torch`/`transformers`, avoiding the heavy footprint of archived `llm-guard`).
- **Performance & Safety:** All regexes must be linear-time (no nested quantifiers / ReDoS risk); payload scanning caps max input size (default `256 KiB` configurable; oversized inputs are quarantined/blocked outright (never truncated and passed on, which could split a signature or yield malformed UTF-8) rather than OOMing).
- **Security & Secret Hygiene:** Never interpolate untrusted inputs via `${{ }}` in workflow YAML; never print raw tokens or full unredacted malicious payloads to public logs; quarantine artifacts default to `retention-days: 7` (configurable) with metadata hashes separated from raw content.
- **Zero External Egress by Default:** Layers 1–3 make zero outbound HTTP calls except Layer 3's single GitHub API permission lookup against `GITHUB_API_URL`.
- **Deterministic Outputs:** Identical inputs produce identical normalized text, rule IDs, and scores (only the per-run cryptographic nonce intentionally varies — tests inject a fixed RNG hook).
- **Repo Compliance:** Zero inline static-analysis suppression markers for Sonar rules; full `ruff` / `mypy` / `pytest` checks with `>= 85%` coverage target on `pocs/agent-firewall/`.

## Success Metrics

| Metric | Baseline | Internal Enforce Gate (`mode: audit` → `enforce`) | Product-Repo Graduation Trigger (re-open `brief.md`) |
|--------|----------|---------------------------------------------------|------------------------------------------------------|
| **Workflow contract coverage** (`combsmith/incubator` agent workflows audited) | `0 / 6` automated (manual only) | `6 / 6` workflows audited in CI with every gap either fixed or covered by a dated waiver | `combsmith/incubator` + `>= 2` sibling repos enforced for `>= 90` days |
| **Seeded adversarial recall** (Eval corpus across all 8 injection families) | N/A | `>= 95%` detection/mitigation across Layer 1–3 seeded fixtures (`100%` on Layer 1 contract violations, Unicode smuggling, delimiter breakouts, and unknown `[bot]` spoofing) [ASSUMPTION — initial target; tune after Phase 0 corpus build] | `0` missed seeded critical bypasses across `>= 90` days of continuous CI |
| **Benign false-positive rate** (Eval corpus + real org events) | N/A | `< 2%` blocked/quarantined across `>= 200` real historical events replayed in `mode: audit` [ASSUMPTION] | `< 2%` benign FP rate across `>= 500` real events with `0` broken agent workflows |
| **Fail-closed fault tests** | N/A | `100%` pass: crash, malformed JSON, missing policy, API 502, timeout all block in `mode: enforce` | Same (`100%`) |
| **External demand signal** | `0` comments on #115 | Not required for internal hardening | External maintainer pull or confirmed gap vs `zizmor`/`harness-eval`/GitHub native |

## Scope & Non-Goals

**In Scope (this internal-tooling approval):**
- Phase 0 read-only overlap audit of `combsmith/.github` and `combsmith/.github-private`
  reusables (`agent-shield`, `dev-lead`, `feature-ideation`, `persona-mention`,
  `decision-brief`).
- `pocs/agent-firewall/` stdlib Python + `PyYAML` CLI implementing Layers 1–3, fail-closed
  quarantine, and optional default-OFF Layer-4 `Protocol` stub.
- SHA-pinnable composite action + `mode: audit` shadow rollout on `combsmith/incubator`.
- Zero-PII adversarial & benign evaluation corpus (`FR-14`) + unit/fault-injection tests.

**Explicit Non-Goals (v1):**
- Standalone public product repo, marketplace listing, SaaS hosting, or pricing.
- Mandatory LLM-as-a-judge or bundled local ML weights (e.g., hosting `Prompt Guard 2`).
- Duplicating `zizmor`'s full GitHub Actions lint suite, `harness-eval`'s static
  `CLAUDE.md`/`MCP` supply-chain audit, or `#131 AgentPassport`'s cryptographic identity
  protocol.
- Runner-level network egress proxying / eBPF sandboxing.
- Scanning arbitrary source-code diffs, dependency trees, or live fetched web pages as a
  replacement for Layer 1 containment (residual vector mitigated by read-only model jobs).

## Open Questions

- Exact overlap between `agent-shield-reusable.yml` and FR-1–FR-3 (settled by Phase 0 audit).
- Whether `dev-lead.yml` can adopt full split-trust checkout or requires a documented
  Layer 3 maintainer-only waiver during v1.
- How to handle legitimate quoted injection strings in security issues/docs (e.g., markdown
  fenced-code provenance weighting without opening a bypass).
- Canonical location of the org-wide bot allowlist (`combsmith/.github` vs repo-local).
- Whether Layer 1 should emit SARIF directly into GitHub Code Scanning alongside `zizmor`.

## Assumptions

1. Architectural privilege separation (Layer 1) + strict actor gating (Layer 3) deliver
   substantially higher real-world risk reduction than any standalone text-pattern or LLM
   classifier.
2. Keeping Layers 1–3 zero-secret (`Python >= 3.11` stdlib + `PyYAML`) removes the biggest
   adoption barrier across org repos and avoids the maintenance decay seen in archived ML
   guardrail stacks (`protectai/llm-guard`).
3. A 2–4 week `mode: audit` shadow soak on real `combsmith/incubator` events is sufficient
   to surface and tune benign false positives before enabling `mode: enforce`.
4. Exact external incident statistics cited in Discussion #115 remain secondary context;
   the internal workflow exposure directly observed on `origin/main` is sufficient to
   justify internal hardening regardless of external numbers.
