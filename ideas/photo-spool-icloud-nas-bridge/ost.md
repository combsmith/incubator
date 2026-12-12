---
artifact: ost
status: final
---

# Opportunity–Solution Tree — PhotoSpool (icloud-nas-bridge)

- **Slug:** `photo-spool-icloud-nas-bridge`
- **Last updated:** 2026-12-12

```mermaid
flowchart TD
    O["🎯 Outcome: Mac households running PhotoSpool nightly with zero-touch NAS backup (active installs, 30-day retention)"]

    O --> OPP1["Opportunity: iCloud→NAS backups break on laptops (sleep, off-LAN, Optimize Storage SSD exhaustion)"]
    O --> OPP2["Opportunity: Immich tags/albums never flow back to Apple Photos"]
    O --> OPP3["Opportunity: CLI setup (TCC/FDA, launchd, SSH) too hard for non-scripters"]

    OPP1 --> S1["Solution: open-source spool daemon (osxphotos → local spool → rsync/SSH)"]
    OPP2 --> S2["Solution: provenance-ledgered Immich ↔ Photos metadata bridge"]
    OPP3 --> S3["Solution: notarized SwiftUI MenuBarExtra app (or SwiftBar + HTML dashboard v1)"]

    S1 --> A1["Assumption test: publish anonymized repo to r/immich + r/selfhosted; ≥150 stars in 14 days [ASSUMPTION: thread gate, star arm]"]
    S2 --> A2["Assumption test: 5 problem interviews with Mac+Immich users recruited from #4341; count how many name write-back unprompted"]
    S3 --> A3["Assumption test: fake-door 'Mac app waitlist' link in README; ≥30 waitlist sign-ups in 14 days before any SwiftUI work [ASSUMPTION: thread gate, sign-up arm]"]
```

## Notes
- **Outcome** is a metric, not a feature. The thread names no outcome metric, so "active nightly
  installs retained at 30 days" is chosen here [ASSUMPTION]. The thread's 14-day stars/waitlist gate
  is the leading indicator for it.
- The tree matches brief §4 and §6. A1 and A3 are the two arms of the thread's own demand gate (≥150 stars **or** ≥30 waitlist
  sign-ups in 14 days; brief §6 test #1), split into an engine test and a GUI test. A2 tests the write-back wedge, which is the clearest gap
  (see `market-research.md`).
- The PhotoKit spike the thread proposes is a feasibility test for S3. It should run only after A3
  passes.
