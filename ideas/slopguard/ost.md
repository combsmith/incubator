---
artifact: ost
status: final
---

# Opportunity–Solution Tree — SlopGuard

- **Slug:** `slopguard`
- **Last updated:** 2026-12-26

```mermaid
flowchart TD
    O["Outcome: Zero hallucinated packages or broken Actions refs merged in AI-authored PRs (FP rate under 2% hard-block, p95 under 15s)"]

    O --> OPP1["Opportunity 1: CVE audits miss non-existent and freshly squatted zero-CVE packages"]
    O --> OPP2["Opportunity 2: Cross-registry confusion lets wrong-ecosystem hallucinations resolve silently"]
    O --> OPP3["Opportunity 3: HalluSquatting chains fake repo URLs and skill-install refs in agent PRs"]
    O --> OPP4["Opportunity 4: Binary CI blockers cause alert fatigue and wedge merges on registry 429s"]

    OPP1 --> S1["Solution: PR-diff checker for pip, npm, cargo, go, and Actions uses refs (hard-block 404 or blocklist)"]
    OPP2 --> S2["Solution: Normalized cross-registry collision check (warning tier with allowlist)"]
    OPP3 --> S3["Solution: Changed-line URL and skill-install reference verifier (warning tier, skips example domains)"]
    OPP4 --> S4["Solution: Tiered exit codes (0/2/1/opt-in 3), .slopguard.yml policy, retry/cache, SARIF/JSON/MD"]

    S1 --> A1["Assumption Test: Replay 50+ historical PRs and 50+ phantom fixtures (100% recall, under 2% hard-block FP)"]
    S2 --> A2["Assumption Test: Measure collision warnings on historical PRs with default shared-name allowlist"]
    S3 --> A3["Assumption Test: Run extractor on 20 recent Markdown/workflow PRs plus seeded fake-repo/skill fixtures"]
    S4 --> A4["Assumption Test: Inject HTTP 429/503/timeout faults verifying explicit unverified output and p95 under 15s"]
```

## Notes

- **Outcome** targets measurable pre-merge supply-chain defense alongside `.github/workflows/dependency-audit.yml` without adding required secrets or replacing CVE auditing.
- **Assumption Tests** map directly to the `pocs/slopguard/` Week 1–2 spike and graduation triggers defined in `brief.md` and `prd.md`.
- **Week 1 side check:** Compare greenfield diff-first core against extending MIT-licensed `0xToxSec/slopcheck` before committing to long-term maintenance.
