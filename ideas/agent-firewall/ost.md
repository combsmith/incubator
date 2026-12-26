---
artifact: ost
status: final
---

# Opportunity–Solution Tree — AgentFirewall

- **Slug:** `agent-firewall`
- **Last updated:** 2026-12-26

Legend: ✅ proven manually in one workflow on `main` · ⚠️ partial / unverified in private reusables · ⬜ not built.

```mermaid
flowchart TD
    O["Outcome: All org agent workflows pass split-trust & payload-hygiene contract (under 2% benign FP in enforce mode; target)"]

    O --> OPP1["Opportunity: An injection bypassing text filters can abuse write tokens, OIDC, or shared caches"]
    O --> OPP2["Opportunity: Untrusted event & feed text hides invisible Unicode, HTML comments, or delimiter breakouts"]
    O --> OPP3["Opportunity: Arbitrary external users or spoofed [bot] apps can trigger privileged agent runs"]
    O --> OPP4["Opportunity: Noisy regexes or flaky scanners cause maintainers to bypass security permanently"]

    OPP1 --> S1["⚠️ Split-trust job handoff: read-only token model job -> artifact -> clean-checkout write job + deterministic gate (demand-radar-signal.yml; tool allowlist still needs FR-2 remediation/waiver)"]
    OPP1 --> S2["⬜ Layer 1 contract validator: audit all workflow YAML graphs for write scopes, env: passing, cache isolation, waivers"]
    OPP2 --> S3["⬜ Layer 2 deterministic normalizer & scanner: NFKC, strip/flag bidi & HTML comments, nonce envelope, linear-time rules"]
    OPP2 --> S4["⬜ Layer 4 optional LLM classifier: strictly opt-in for ambiguous scores only (default OFF)"]
    OPP3 --> S5["✅ Collaborator API check: reject author_association, require admin/write via REST (feature-ideation.yml)"]
    OPP3 --> S6["⬜ Layer 3 trust-tier policy gate + explicit bot allowlist (never trust [bot]/[beta] suffixes)"]
    OPP4 --> S7["⬜ Fail-closed quarantine (enforce default) + shadow mode (audit) + adversarial/benign eval corpus"]

    S1 --> A1["Test: Phase 0 audit of central reusables (incl. pr-review-mention & pr-auto-review) — do dev-lead/ideation/mention/auto-review already isolate writes? (OPEN)"]
    S2 --> A2["Test: Run Layer 1 across all 7 incubator agent workflows (excl. pure-bash initiative-driver.yml); verify zero unwaived write-scope gaps (OPEN)"]
    S3 --> A3["Test: Eval corpus recall on 8 injection families vs FP rate on 200+ historical org events (OPEN)"]
    S4 --> A4["Test: Measure whether ambiguous-band Layer 4 adds recall worth cost/latency/egress (DEFERRED)"]
    S5 --> A5["Test: Replay recent webhook payloads incl. private org members & org bots (PARTLY PROVEN)"]
    S6 --> A6["Test: Verify unknown custom [bot] actor is quarantined before LLM dispatch (OPEN)"]
    S7 --> A7["Test: Fault-injection suite (crash, bad JSON, API 502, timeout) + 2–4 wk audit soak before enforce (OPEN)"]
```

## Notes

- **Outcome is a measurable posture & friction metric, not a feature count.** Shipping a
  firewall that maintainers disable for false positives moves the real security outcome to
  zero.
- **Architectural containment (`OPP1`, `OPP3`) precedes probabilistic detection (`OPP2`,
  `OPP4`).** Both already have an in-repo precedent (`demand-radar-signal.yml` job handoff — tool allowlist still needs FR-2 remediation/waiver — and
  `feature-ideation.yml`); the missing piece is enforcing them uniformly across every
  workflow and hardening the payload boundary.
- **Every solution bottoms out in its cheapest invalidating test**, mirrored in
  `brief.md` §6 and specified as testable requirements (`FR-1`–`FR-14`) in `prd.md`.
