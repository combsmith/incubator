---
artifact: ost
status: final
---

# Opportunity–Solution Tree — PhotoSpool (icloud-nas-bridge)

- **Slug:** `photo-spool-icloud-nas-bridge`
- **Last updated:** 2026-12-12

```mermaid
flowchart TD
    O["Outcome: Mac + Immich households running PhotoSpool nightly with zero-touch NAS backup and write-back (30-day active retention)"]

    O --> OPP1["Opportunity: iCloud to NAS backups stall on laptops (sleep, off-LAN travel, Optimize Storage SSD limits)"]
    O --> OPP2["Opportunity: Immich curated albums and tags never flow back into Apple Photos"]
    O --> OPP3["Opportunity: CLI setup (TCC/FDA, launchd, SSH) blocks non-scripters from reliable self-hosting"]

    OPP1 --> S1["Solution: MIT spool daemon (osxphotos local APFS spool -> atomic SSH/rsync -> travel flush)"]
    OPP2 --> S2["Solution: Provenance-ledgered Immich to Photos bridge (mac_bridge_writes ledger + anti-loop XMP policy)"]
    OPP3 --> S3["Solution: Conversational SKILL setup + SwiftBar v1; gated notarized SwiftUI MenuBarExtra app in Phase 3"]

    S1 --> A1["Assumption A1: Public MIT CLI launch (r/immich + r/selfhosted) reaches >= 75 stars in 14d (>= 150 strong; < 30 triggers Option D upstream PR pivot)"]
    S2 --> A2["Assumption A2: >= 3 of 5 Immich #4341 interviewees rank write-back top-3 unprompted AND >= 10 external users complete clean nightly runs (>= 3 with write-back, 0 loops/corruption; 14-30 day onboarding window followed by cohort retains clean nightly runs for 30 days)"]
    S3 --> A3["Assumption A3: README fake-door Mac app waitlist reaches >= 15 sign-ups in 14d (>= 30 strong) before any SwiftUI MenuBarExtra work"]
    S2 --> A4["Assumption A4: Photos.sqlite schema canary passes on macOS 15 and 26 and aborts fail-closed on a mutated-schema fixture + anti-loop test shows 0 re-applied writes over >= 3 sync cycles on an Immich :ro mount (macOS 27 GA best-effort until a runner/host is available; next-release developer betas best-effort)"]
```

## Notes
- **Outcome** is active nightly retention at 30 days, with **`A1`** (`>= 75` GitHub stars in `14` days) and **`A3`** (`>= 15` waitlist sign-ups in `14` days) serving as the calibrated leading indicators against `ImmiBridge`'s `448` lifetime stars (`[ASSUMPTION]`).
- **`A1`**, **`A2`**, **`A3`**, and **`A4`** map 1-to-1 to [`brief.md`](brief.md) §6–§7 and [`prd.md`](prd.md) Success Metrics. Unlike an unbounded OR gate, **`A1`** gates CLI/engine traction (`< 30` stars triggers Option D upstream PR fallback to `ImmiBridge` / `mirror-immich`), **`A2`** verifies the bidirectional write-back wedge plus external generalization, and **`A2` + `A3` + `A4`** together with `A1` strictly gate any `2–3`-week investment in a Developer-ID-notarized SwiftUI `MenuBarExtra` `.app` (Phase 3).
- **`FR-13` (1-day `PhotoKit` write-back feasibility spike)** runs alongside Phase 2 external validation (`A2`/`A4`) and informs whether Phase 3 can reduce JXA automation scope without compromising keyword write-back.
