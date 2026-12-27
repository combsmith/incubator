---
artifact: brief
status: final
---

# Decision Brief — AgentFirewall

- **Slug:** `agent-firewall`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/115
- **Triage reference:** [`docs/ideas-triage-2026-10.md`](../../docs/ideas-triage-2026-10.md) (Cluster 8 — *ADVANCE to brief, scoped as org-internal hardening first*; `#131 AgentPassport` parked separately)
- **Author / owner:** don-petry
- **Status:** `ready-for-decision`
- **Last updated:** 2026-12-27

> **Provenance.** Grounded directly in `combsmith/incubator` (`origin/main` @ `11ee870`)
> workflows, `docs/ideas-triage-2026-10.md`, and corroborated 2025–2026 research cited in
> [`market-research.md`](./market-research.md). Unverified bot assertions from Discussion
> #115 are explicitly tagged `[bot-cited in #115; verify primary source]`. No speculative
> market-size claims are made.

## 1. Problem

`combsmith/incubator` already runs **seven** AI-agent workflows against externally
influenceable GitHub events and scraped text: mention/review routers (`persona-mention.yml`,
`pr-review-mention.yml`, and `pr-auto-review.yml` on `workflow_run`/`check_suite` with org
PAT `GH_PAT_WORKFLOWS`), Discussion-triggered workflows (`feature-ideation.yml`,
`decision-brief.yml`), a broad-permission PR coding agent (`dev-lead.yml` cascading
`contents: write`, `pull-requests: write`, `issues: write`), and a weekly `analyst` reading
App Store review excerpts (`demand-radar-signal.yml`). (`initiative-driver.yml` is a
pure-bash central dispatcher using org PATs with no LLM in the stub and sits outside the
7-workflow agent count.) Today, runtime prompt-injection
defense and split-trust job boundaries are **enforced by hand, one workflow at a time**:
`demand-radar-signal.yml` (lines 292–410) separates read-only model execution from a
clean-checkout `post-signals` job gated by `analyst_check.py`, and `feature-ideation.yml`
(lines 127–137) verifies collaborator permissions via the REST API — but nothing checks
that new or updated workflows preserve those invariants, nothing normalizes or
nonce-wraps untrusted event payloads before they reach prompts, and nothing enforces a
strict bot allowlist across callers. Static checks (`agent-shield.yml`) and external
linters (`zizmor`, `harness-eval`) do not cover runtime payload handling or split-trust
artifact gates, leaving silent drift open as agent workflows multiply.

## 2. Target user & JTBD

- **Who:** `combsmith` repository maintainers and agent-workflow owners (currently one
  human maintainer operating shared reusable workflows across org repos). **External
  open-source teams are explicitly out of scope for this approval** — they are a possible
  later audience only if the internal-to-product graduation trigger in §7 is met.
- **Job to be done:** When _I wire or update a GitHub Actions workflow that passes issue,
  PR, review, Discussion, or scraped-data text into an AI agent_, I want _an automated,
  zero-secret contract validator and runtime pre-step that isolates model privileges,
  gates untrusted actors, and sanitizes/envelopes payloads_, so I can _keep CI agents
  running autonomously without a single malicious issue or review turning into leaked
  tokens or unauthorized repository writes_.

## 3. Market & competitive context

Full comparison and verification tiers in [`market-research.md`](./market-research.md).
Key takeaways:

- **Static scanners cover adjacent ground, not the whole chain.** `zizmor` catches GitHub
  Actions template injection and overscoped tokens; Red Hat's `harness-eval`
  ([arXiv:2609.07360](https://arxiv.org/abs/2609.07360), citation ID to re-verify at Phase 0 kickoff) audits agent config files offline;
  the org's `agent-shield.yml` handles static structural checks. None inspects runtime
  event payloads or verifies multi-job split-trust LLM-to-write artifact gates.
- **Runtime ML guardrail libraries are poorly matched to GHA pre-steps.**
  `protectai/llm-guard` is reported archived read-only on 2026-07-09 *(date to re-verify at Phase 0 kickoff)*; Meta's Llama Prompt Guard 2
  and managed APIs require model hosting or external API secrets and still do not enforce
  CI permissions or actor gating.
- **Real-world 2026 incident classes reinforce defense-in-depth.** Corroborated reports
  document bot-actor suffix bypasses + OIDC exposure in `claude-code-action` (fixed in
  `v1.0.94+`, *version to re-verify at Phase 0 kickoff*), issue-title indirect injection → shared cache poisoning in Clinejection,
  and multi-vendor PromptPwnd patterns (exact #115 figures like `4 days`, `8 hours`,
  `5 Fortune 500` remain `[bot-cited in #115; verify primary source]`). All point to
  **architectural containment (CaMeL, [arXiv:2503.18813](https://arxiv.org/abs/2503.18813))
  plus deterministic pre-processing**, not regexes alone.
- **External demand is unproven.** Discussion #115 has zero human comments; this brief
  justifies the work strictly on internal risk reduction.

## 4. Opportunity → solution

Mapped onto [`ost.md`](./ost.md):

- **Desired outcome (metric):** `%` of org AI-agent workflows passing the split-trust &
  payload-hygiene contract (`0` unreviewed exceptions) while keeping legitimate-event
  false-positive blocks `< 2%` in `mode: enforce` [ASSUMPTION — initial internal target;
  baseline = not yet measured because no contract check exists].
- **Opportunity addressed:** "I cannot verify across workflows that untrusted text stays
  isolated from write credentials, unsafe actors, and shell/delimiter injection — without
  crippling normal agent runs or adding mandatory LLM costs."
- **Proposed solution (4-layer org-internal hardening harness):**
  1. **Layer 1 — Privilege-Separation Contract Validator:** audits workflow YAML graphs
     for read-only model jobs, clean-checkout write jobs behind deterministic gates
     (codifying `demand-radar-signal.yml`), `env:`/file passing (no `${{ }}` shell
     interpolation), `persist-credentials: false`, `pull_request_target` /
     `allowed_non_write_users: "*"` flags, and shared cache-key risks.
  2. **Layer 2 — Deterministic Payload Normalizer & Scanner:** stdlib Python + `PyYAML`
     runtime pre-step (zero API secrets) doing NFKC normalization, invisible Unicode /
     HTML comment stripping-or-flagging, delimiter-breakout neutralization, cryptographic
     nonce-tagged boundary wrapping, and weighted high-confidence injection rules. Fails
     closed by default (`mode: enforce`); `mode: audit` for shadow rollout.
  3. **Layer 3 — Author & Trust-Tier Policy Gate:** collaborator permission REST check
     (echoing `feature-ideation.yml` lines 127–137) + explicit bot allowlist (never
     trusting `[bot]`/`[beta]` suffixes or `author_association`).
  4. **Layer 4 — Optional LLM Classifier (default OFF):** strictly opt-in for ambiguous
     Layer-2 scores only.

## 5. Value & feasibility (rough)

- **Impact: high (internal security posture); unmeasured (external product).** Directly
  hardens active mention, Discussion, PR, and scraper agent workflows across `combsmith`
  against the highest-impact 2026 CI/CD agent failure modes.
- **Effort: small-to-medium (~2–3 person-weeks for POC + internal audit rollout)**
  [ASSUMPTION — solo maintainer assisted by coding agents, stdlib Python + YAML tests,
  no external SaaS or ML infra].
- **Prioritization score — ICE (shown, with reasoning):**
  - **Impact = 4/5.** Prevents credential/OIDC/write-token blast radius across live org
    agents, even though no org compromise has occurred yet.
  - **Confidence = 3/5.** Moderate-to-high confidence in Layer 1 & Layer 3 (job handoff proven in `demand-radar-signal.yml`, though its analyst tool allowlist does not yet meet FR-2; collaborator lookup proven in `feature-ideation.yml`); moderate confidence in Layer 2's
    benign false-positive rate until tested on real org event logs.
  - **Ease = 4/5.** Layers 1–3 need only Python stdlib + `PyYAML`, zero new secrets, and
    no hosted backend.
  - **ICE = 4 × 3 × 4 = 48 / 125 (≈ 0.38 normalised).** (RICE is omitted because Reach is
    one internal org, degenerating to Impact × Confidence / Effort.)

## 6. Riskiest assumptions & cheapest test

| # | Assumption | If wrong… | Cheapest test | Result |
|---|-----------|-----------|---------------|--------|
| 1 | Layer 2 achieves low false positives (`< 2%` [ASSUMPTION]) on real PR/issue/discussion/review text without missing known injection classes | Maintainers disable `enforce` mode from alert fatigue, reverting to zero protection | Build the zero-PII adversarial + benign evaluation corpus and replay 200+ historical `combsmith/incubator` issues/PRs/reviews/App Store excerpts in `mode: audit` | **PARTLY PROVEN** — `1,675` real items replayed in `mode: audit` (`636` `combsmith/incubator` GitHub items + `1,039` App Store review gripes): regular non-security (`n=1,532`) hit `0.00%` `block` (`1,039/1,039` App Store `allow`), but benign org/bot HTML marker comments & stray `U+200B` drove `13.64%` `ambiguous` (`209/1,532`; `42.39%` of regular GitHub items), which `policy.default.yml` quarantines for non-maintainers; security/AF-quoting (`n=143`) hit `3` `block` (`2.10%`). Tune marker/ZWSP scoring before `enforce` (see `pocs/agent-firewall/README.md`) |
| 2 | Central reusable workflows (`combsmith/.github`, `.github-private`) do not already fully cover Layers 1–3 | We duplicate existing checks instead of composing with `agent-shield` and reusables | Phase 0 read-only audit of `agent-shield-reusable.yml`, `dev-lead-reusable.yml`, `feature-ideation-reusable.yml`, `persona-mention-reusable.yml`, `pr-review-mention-reusable.yml`, `pr-auto-review-reusable.yml`, `decision-brief-reusable.yml` | **PROVEN (Phase 0 complete)** — read-only audit of all 7 central reusables confirmed zero Layer 2 normalization/nonce/scanning, zero Layer 4 classifier, and zero Layer 1 split-trust workflow-graph checks (`agent-shield-reusable.yml` runs `ecc-agentshield` static config checks + markdown validation only). Partial Layer 3 exists in `pr-review-mention-reusable.yml` & `decision-brief-reusable.yml` (collaborator API + `author_association`), `persona-mention-reusable.yml` (`author_association` only), and `feature-ideation-reusable.yml` (single `allowed_bots`). Full matrix in `pocs/agent-firewall/README.md` |
| 3 | Split-trust job separation (Layer 1) is enforceable without breaking `dev-lead.yml` or mention workflows | Workflows cannot adopt the contract because editing/posting requires inline write access | Map each of the 7 agent workflows (excl. pure-bash dispatcher `initiative-driver.yml`) against the Layer 1 contract; define explicit documented exceptions via external `.github/agent-firewall-waivers.yml` (e.g., trusted-maintainer-only coding job) where full split isn't viable | **PARTLY PROVEN** — `combsmith/incubator` `7/7` agent workflows pass Layer 1 with expiring scope-pinned waivers; Phase 0 confirmed `feature-ideation-reusable.yml` already splits `gather-signals`/`analyze`/`publish` via `needs:` + artifacts (needing `Bash`/`WebFetch` restriction and a pre-publish validator), while `dev-lead-reusable.yml` still combines write scopes and privileged secrets pending split-trust decision or waiver |
| 4 | Nonce-tagged boundary envelopes + normalization reduce indirect injection success even without Layer 4 | Payload wrapping gives negligible benefit vs Layer 1 containment alone | Run automated prompt-injection test harness against a read-only sandbox model with vs without Layer 2 normalization & nonce envelope | **OPEN** |
| 5 | Fail-closed defaults won't cause unacceptable CI outages from scanner bugs or rate-limited GitHub APIs | Maintainers switch to `audit` permanently after one flaky runner outage | Fault-injection test suite (malformed JSON, crash, API 502/timeout) + 2–4 week `mode: audit` soak before enabling `mode: enforce` | **PARTLY PROVEN** — unit/fault-injection suite passes `100%` (malformed JSON, crash, invalid/missing schema, API 404/502, timeouts, omitted `permissions:`, `quarantine`/`skip`, Layer 4 `block`, inline `missing-decision-gate`); 2–4 week `mode: audit` shadow soak still pending |
| 6 | Collaborator REST API check + bot allowlist accurately identifies trusted actors in private org repos | Legitimate org bots or private members get silently blocked | Replay `feature-ideation.yml`'s pattern against real recent webhook payloads (including Renovate/Dependabot/`github-actions`) | **PARTLY PROVEN** — Phase 0 confirmed `pr-review-mention-reusable.yml` and `decision-brief-reusable.yml` use `collaborators/{login}/permission` (while `persona-mention-reusable.yml` still uses `author_association` only); historical replay surfaced 10 real bot logins in `combsmith/incubator` (incl. `coderabbitai[bot]`, `codeant-ai[bot]`, `chatgpt-codex-connector[bot]`, `gemini-code-assist[bot]`, `sonarqubecloud[bot]`, `github-advanced-security[bot]`, `cubic-dev-ai[bot]`, `qodo-code-review[bot]`, `graphite-app[bot]`, and `Copilot` with `type: Bot` without `[bot]`) beyond `policy.default.yml`'s 3 allowlisted bots |
| 7 | GitHub/Anthropic won't obsolete Layers 1–3 within 6 months | Internal maintenance cost exceeds value if native equivalents arrive | Re-check native controls at each quarterly review; Layers 1–3 are small stdlib scripts, cheap to retire | **OPEN** |
| 8 | External demand exists for a standalone public `AgentFirewall` repo | Building public packaging/docs/marketing wastes effort | Do **not** build it now; defer until graduation trigger in §7 is met | **OPEN (deferred)** |

## 7. Recommendation (go / no-go)

**Go — as an org-internal hardening harness (scoped POC in `pocs/agent-firewall/` + shadow
audit on `combsmith/incubator`). No-go — on graduating AgentFirewall to an external
product repo now.**

Why go: `combsmith/incubator` actively runs agent workflows against untrusted GitHub and
external review text, and real 2026 CI/CD exploit classes prove the stakes. The org already
proved the core split-trust and collaborator-API building blocks manually; packaging them
into a zero-secret 4-layer harness stops drift across repos with minimal operational cost.

Why not a product repo now: Discussion #115 has zero external engagement, no empirical
precision/recall corpus exists yet at production scale, and the completed Phase 0 overlap
audit (§6 #2) covers only the org's central reusables and partial Layer 3 checks; it did
not survey external tools, so an external gap has been neither demonstrated nor ruled out.
Following October triage, prove internal value first.

**What "approved" authorises** (scoped strictly by [`prd.md`](./prd.md), nothing more):
1. **Phase 0 audit:** inspect `combsmith/.github` and `combsmith/.github-private` reusables
   (`agent-shield-reusable.yml`, `dev-lead-reusable.yml`, `feature-ideation-reusable.yml`,
   `persona-mention-reusable.yml`, `pr-review-mention-reusable.yml`,
   `pr-auto-review-reusable.yml`, `decision-brief-reusable.yml`) to record exact overlap
   with Layers 1–3 and avoid duplicating existing controls.
2. **POC build (`pocs/agent-firewall/`):** stdlib Python + `PyYAML` implementation of
   Layer 1 (contract validator), Layer 2 (normalizer, nonce wrapper, scanner, fail-closed
   quarantine), Layer 3 (collaborator API + bot allowlist policy gate), and the versioned
   adversarial + benign evaluation corpus. Layer 4 stays behind an opt-in interface, default
   OFF, with zero required secrets for Layers 1–3.
3. **Shadow rollout (`mode: audit`):** wire CI/audit mode in a standalone shadow workflow
   plus `demand-radar-signal.yml` on `combsmith/incubator` (and optionally 1–2 sibling
   repos) without blocking runs until false positives and misses are measured and tuned;
   moving thin-caller agents to `mode: enforce` requires follow-on wiring inside the
   central reusables (`combsmith/.github` and `.github-private`).

**Graduation trigger** (re-open this brief for public product-repo graduation only when
**all** hold — note that the first criterion depends on follow-on `mode: enforce` rollout
work across central reusables and sibling repos that is **not** authorized by this
audit-mode approval in items 1–3 above):
- Layers 1–3 run in `mode: enforce` across `combsmith/incubator` and `>= 2` sibling
  `combsmith` repos for `>= 90` days with `0` missed seeded critical bypasses, `< 2%`
  benign false-positive rate across `>= 500` real events, and `0` broken agent workflows
  attributed to scanner regressions; **and**
- Clear **external** demand signal appears (e.g., external maintainer requests or
  reusable adoption asks from outside `combsmith`); **and**
- A confirmed gap vs `zizmor` / `harness-eval` / native GitHub controls exists. A gap
  alone never satisfies the demand requirement.

**Lifecycle note:** This brief recommends approval as an **internal tooling / hardening
harness**, not as a path to product-repo graduation. Per [`ideas/PACKAGE.md`](../PACKAGE.md)'s
internal-tooling exception, approval here authorises the scoped Phase 0 audit, POC build
in `pocs/agent-firewall/`, and shadow-mode dogfooding defined in `prd.md`, and explicitly
defers both follow-on `mode: enforce` wiring in `combsmith/.github`/`.github-private` and
standalone product-repo graduation to separate future decisions (graduation trigger above).

**Approval gate (per [`ideas/PACKAGE.md`](../PACKAGE.md) "The flow", step 4):** a green
incubation gate plus code-owner approval under the `pr-quality` ruleset authorizes the
scoped internal-tooling work above; merge records the decision.

## 8. Open questions

- **Composing with `agent-shield` & `zizmor`:** should Layer 1 run as a standalone check,
  as an `agent-shield` sub-check in `combsmith/.github`, or emit SARIF alongside `zizmor`?
- **Allowed-exception model for `dev-lead.yml`:** can `dev-lead` split read-only analysis
  from privileged commit/PR mutation, or must it rely on strict Layer 3 write-access gating
  plus explicit signed waiver in the contract validator?
- **Security-repo false positives:** how should quoted attack payloads inside issues, PRs,
  or markdown specs (like `ideas/agent-firewall/`) be handled without creating an easy
  fenced-code-block bypass?
- **Artifact retention & access:** how long should quarantined raw payloads stay stored in
  Actions artifacts, and who can read them (avoid creating a searchable collection of
  malicious payloads or sensitive private repo text)?
- **Bot allowlist source of truth:** single org YAML in `combsmith/.github` vs per-repo
  overrides for tools like Dependabot, Renovate, and `github-actions[bot]`.
