---
artifact: brief
status: graduated
graduated_repo: combsmith/cloudalbumsync
graduated_at: 2026-12-24
---

# Decision Brief — PhotoSpool (icloud-nas-bridge)

- **Slug:** `photo-spool-icloud-nas-bridge`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/227
- **Package artifacts:** [`brainstorm.md`](brainstorm.md) · [`market-research.md`](market-research.md) · [`ost.md`](ost.md) · [`prd.md`](prd.md)
- **Author / owner:** don-petry (idea) · Mary (research & brief) · John (PRD)
- **Status:** `ready-for-decision`
- **Last updated:** 2026-12-12

## 1. Problem
Mac households that treat Apple Photos / iCloud as the daily camera roll increasingly want both a real NAS copy (one extra copy on home storage; full 3-2-1 replication is out of scope for v1) (`YYYY/MM` originals + `.xmp` sidecars) and self-hosted Immich search, tagging, and albums. Today's alternatives each break on real laptops:

- **Headless iCloud web scrapers** (`icloudpd`, `12,600★`) break repeatedly on Apple web auth, 2FA, and Advanced Data Protection changes (`178` auth issues, `122` 2FA issues `[ASSUMPTION]` pending verification, Dec 2026 breakages `#1499`/`#1557`/`#1487`, plus maintainer recruitment `#1305`). They also miss local-only Apple Photos metadata.
- **Direct Mac-to-SMB exports (`osxphotos` DIY)** stall or time out (~20h crawls) when laptops run `Optimize Mac Storage`, sleep overnight, leave the home LAN while traveling, or hit SMB reconnect glitches *(evidenced on the author's 93k-asset production setup in Discussion #227; broader prevalence unmeasured)*.
- **No reviewed Mac bridge or commercial Mac App Store backup tool** writes Immich tags and albums safely back to Apple Photos alongside sleep-resilient local spooling:
  - `ImmiBridge` (`448★`) and `mirror-immich` (`40★`) are one-way only.
  - `Parachute Backup` (`$19.99` US MAS) explicitly excludes Photos-only albums/keywords and requires the Mac awake during scheduled runs.
  - `Photos Takeout` (`Free` base / IAP US MAS) explicitly refuses to modify Photos (`"only exports"`).
  - `PhotoSync Companion` requires iOS Wi-Fi transfers rather than an unattended Mac Photos + Immich loop.
  - Immich's `[Feature] Two-way Sync` request ([Discussion #4341](https://github.com/immich-app/immich/discussions/4341)) has `165` upvotes across *any* source, showing demand without a Mac Photos solution.

**Evidenced vs. asserted:**
- *Evidenced:* `icloudpd` maintainer strain (`#1305`) and repeated auth/2FA breakages (`#1499`/`#1557`/`#1487`; the `178`/`122` issue-search counts are `[ASSUMPTION]`, see §5), commercial Mac App Store feature omissions (`Parachute`, `Photos Takeout`, `PhotoSync`), one-way limitation of `ImmiBridge`/`mirror-immich`, Immich `#4341` demand (`165` upvotes), Immich XMP sidecar write behavior (`docs.immich.app`), and Apple's `PhotoKit` keyword-read omission ([WWDC26 Session 8018](https://developer.apple.com/videos/play/wwdc2026/8018/)).
- *Asserted (`n=1` production proof):* laptop-spool stability (`0` stalls across ~93k assets) and bidirectional JXA/provenance reliability originate from one library on one Mac and NAS setup until external users validate them.

## 2. Target user & JTBD
- **Primary persona (Wedge B — Mac + Immich Homelabber):** Mac household running `Optimize Mac Storage` on an Apple Silicon laptop with a NAS + self-hosted Immich instance (`YYYY/MM` External Library or ingest), who wants zero-touch nightly backups *and* edits made in Immich (AI tags, shared curation albums) reflected back into Apple Photos without breaking iCloud. `[ASSUMPTION]` Wedge B is prioritized over consumer-only NAS backup (Wedge A) because write-back + decoupled NAS layout is the clearest unserved wedge.
- **Secondary persona (Wedge A — Non-CLI Mac NAS Household, gated):** Consumer Mac user deterred by `launchd`, Full Disk Access (TCC), SSH keys, and terminal logs who wants a notarized menu-bar `.app` (only built if CLI waitlist demand clears `A3`).
- **Job to be done:** *When my MacBook holds only thumbnails of a multi-year iCloud library and sleeps or leaves the house daily, automatically stage full originals locally, sync a canonical `YYYY/MM` + `.xmp` archive to my NAS/Immich, and safely write Immich albums and tags back into Apple Photos — without babysitting terminal scripts or corrupting either library.*

## 3. Market & competitive context
Free CLI (`osxphotos`, `4,077★`) and free one-way GUI (`ImmiBridge`, `448★`) tools already handle basic Apple Photos → folder/Immich export, while `$19.99` MAS tools (`Parachute Backup`) cover consumer one-way copy without Immich or Photos album/keyword retention. Competing on "yet another exporter UI" is losing ground.

**PhotoSpool's defensible wedge** sits at the intersection of two hard engineering problems detailed in [`market-research.md`](market-research.md) and [`brainstorm.md`](brainstorm.md):
1. **Sleep-, SSD-, and travel-resilient Mac spooling** (`osxphotos` local staging → APFS-aware budget caps + bounded skip-list → atomic SSH/`rsync` + NAS destination → automated post-travel catchup flush).
2. **Idempotent, loop-free bidirectional write-back** combining an authoritative provenance ledger (`mac_bridge_writes.jsonl`) with strict XMP/API ownership rules (separating Mac origin `.xmp` files from Immich API `tags`/`albums` reads so `:ro` Immich External Library mounts avoid metadata ping-pong; `:rw` sidecar-write support is unvalidated until the provenance-filtering test passes).

Because [WWDC26 Session 8018](https://developer.apple.com/videos/play/wwdc2026/8018/) left `PhotoKit` without public keyword fetch/query APIs and MAS sandboxing blocks direct `Photos.sqlite` + JXA writes, Developer-ID notarized distribution outside the App Store is the only viable path if a full native GUI is warranted.

## 4. Opportunity → solution
- **Desired outcome metric:** Mac + Immich households running PhotoSpool nightly with zero manual recovery, retained at `30` days.
- **Leading indicators (`A1`–`A3`):** `>= 75` GitHub stars (`>= 150` strong) + `>= 15` native Mac app waitlist sign-ups (`>= 30` strong) within `14` days of public CLI launch, paired with `>= 3/5` unprompted write-back interview preference and `>= 10` clean external beta installs (`>= 3` running write-back) retaining clean nightly operation for `30` days before Phase 3 graduation. `[ASSUMPTION]`
- **Phased solution:**
  1. **Phase 0 (Internal Hardening & Proof):** Second-Mac validation (`>= 7` clean nights), config externalization (YAML + templated `launchd` plists — zero hardcoded paths/hosts), and pytest/bats test suite.
  2. **Phase 1 (Public CLI/Daemon + Conversational Setup + SwiftBar v1 + Waitlist):** Open-source MIT engine (`PhotoSpool`) shipped with a read/setup `SKILL.md` wizard (handles TCC/FDA, SSH, `Photos.sqlite` canary, 4-layer healthcheck), optional lightweight SwiftBar status-bar plugin (`0` notarization cost), and a README native-app waitlist form.
  3. **Phase 2 (External Beta + Interviews + PhotoKit Write-Back Spike):** Validate generalization across external Macs/NASes with cohort retaining clean nightly operation for `30` days, run `5` `#4341`/`r/immich` problem interviews, and run a 1-day `PhotoKit` vs. JXA POC.
  4. **Phase 3 (Gated Native SwiftUI `.app` + Paid DMG/Sponsorware):** Only green-lit if `A1` + `A2` + `A3` + `A4` all pass; otherwise follow the stop/pivot rules in §7 (**Option D** only when `A1 < 30` stars) (contribute spooling & write-back modules upstream to `ImmiBridge` / `mirror-immich`).

## 5. Value & feasibility (rough)
- **Impact:** Medium. Solves genuine pain indicated by `178` auth / `122` 2FA `icloudpd` issue search counts (`[ASSUMPTION]`, pending verification) and `165` upvotes on Immich `#4341`, capped by the Mac + Immich homelab overlap and free one-way incumbents.
- **Effort:**
  - **Phase 0 + Phase 1 (generic MIT CLI/daemon, `SKILL.md`, SwiftBar v1, tests):** small (~1 week, engine already proven in production).
  - **Phase 3 (notarized SwiftUI `MenuBarExtra` `.app` + Sparkle/DMG + paid/sponsor flow):** ~2–3 weeks of native macOS work, withheld behind `A1`–`A4`.
- **Prioritization score:** ICE = `3 × 2 × 3 = 18 / 125`
  - **Impact `3/5`:** Compelling write-back + resilience wedge, bounded niche, free exporters already exist.
  - **Confidence `2/5`:** Strong `n=1` technical validation and verified market gaps (`ImmiBridge 448★`, `#4341`, MAS audit), zero external user telemetry so far.
  - **Ease `3/5`:** Core engine exists; TCC permissions, multi-version `Photos.sqlite`/JXA fragility, and XMP anti-loop correctness drive engineering risk.

## 6. Riskiest assumptions & cheapest test

| ID | Assumption | If wrong… | Cheapest test & pass gate | Result |
|----|-----------|-----------|---------------------------|--------|
| `A1` | Mac + Immich users want laptop-resilient spooling + bidirectional write-back beyond `osxphotos` + `ImmiBridge` | Niche is too small or satisfied by one-way tools | Publish anonymized MIT CLI + README demo + `SKILL.md` + SwiftBar recipe to `r/immich` & `r/selfhosted`. **Pass (`14` days):** `>= 75` GitHub stars (`>= 150` strong; `< 30` triggers Option D upstream PR pivot) `[ASSUMPTION]` | — |
| `A2` | Immich → Apple Photos write-back is the decisive differentiator *and* generalizes beyond one machine | Product collapses into redundant one-way backup or collapses under support bugs | `5` problem interviews recruited from Immich `#4341` / `r/immich` **+** external beta (14–30 day cohort onboarding window followed by >= 30 days of clean nightly operation once the >= 10-install cohort is active). **Pass:** `>= 3/5` rank write-back top-3 unprompted **AND** `>= 10` external installs complete clean nightly runs (`>= 3` with write-back) with `0` metadata loops/corruption **AND** that cohort retains clean nightly operation for `30` days before Phase 3 graduation | — |
| `A3` | Non-CLI users or convenience seekers actually want a native macOS `MenuBarExtra` app enough to waitlist | Spending `2–3` weeks on SwiftUI + Developer ID notarization is wasted effort | Fake-door `"Mac app waitlist"` link in the Phase 1 README (backed by Sparkle/SwiftUI preview). **Pass (`14` days):** `>= 15` waitlist sign-ups (`>= 30` strong) `[ASSUMPTION]` | — |
| `A4` | `Photos.sqlite` canary + JXA write-back + XMP boundary hold across macOS versions without silent corruption | macOS `26`/`27` changes or Immich XMP Sidecar writes cause silent data loss or loops | Run read-only schema canary on `macOS 15` / `26` / `27` GA + enforce Immich `:ro` NAS policy test + 1-day `PhotoKit` vs. JXA write-back spike. **Pass:** canary passes read-only on `macOS 15` and `26` (`macOS 27` GA best-effort until a `macOS 27` runner/host is available; next-release developer betas best-effort, non-blocking) and aborts fail-closed on a mutated-schema fixture; anti-loop integration test shows `0` re-applied writes over `>= 3` consecutive sync cycles with an Immich `:ro` mount; `:rw` mounts stay unsupported until the provenance-filter test passes | — |
| `A5` | Users will sponsor or pay (`~$19` DMG) for the notarized native app | Phase 3 must stay MIT Sponsorware / free community release only | Optional `"Sponsor / early $19 DMG"` preference click on the waitlist form; measure conversion intent once `A3` passes | — |

## 7. Recommendation
**Conditional go — authorize Phase 0 + Phase 1 + Phase 2 evidence-gathering only (`gate Phase 3 native GUI on A1–A4`).**

Unlike an unbuilt idea, the core engine already runs in production across `93k+` assets. Blocking the low-cost OSS launch would waste nearly free evidence generation, while approving the `2–3`-week native macOS app up front without external signal (`Confidence 2/5`, `ImmiBridge` ceiling at `448★`) would over-invest before validating demand.

**What approving & merging this PR authorizes:**
1. Execute **Phase 0** (second-Mac 7-night clean run, externalize config/plists, build automated test suite including XMP loop prevention & `Photos.sqlite` canary).
2. Ship **Phase 1** (clean public MIT repo with CLI/daemon, conversational `SKILL.md` setup wizard, optional SwiftBar status view, and native-app waitlist) to collect **`A1` and `A3`** (plus optional **`A5`**) evidence (`14` days) and seed external installs for Phase 2.
3. Run **Phase 2** evidence-gathering (5 problem interviews, external beta with 30-day cohort retention, 1-day `PhotoKit` vs. JXA spike, multi-version canary runs) to produce **`A2`/`A4`** evidence. Phase 2 builds nothing gated; the notarized `.app` (Phase 3) still requires a separate go decision after all gates pass.

**Stop / pivot triggers (no Phase 3 GUI build, no graduation of the public MIT CLI repo into a commercial/Developer-ID-notarized native macOS `.app` release):**
- `A1 < 30` GitHub stars after `14` days → archive standalone product push and execute **Option D** (upstream PRs to `ImmiBridge` / `mirror-immich` / `osxphotos` ecosystem).
- `A1` `30–74★` or `< 3/5` interviewees care about write-back → refine positioning or keep as a small MIT utility without building a notarized app.
- `A1 >= 75` stars but `A2`, `A3`, or `A4` fails → no Phase 3 build; keep CLI + `SKILL.md` + SwiftBar. Fix or re-test a failed `A2`/`A4` gate; an `A3` miss is final (next bullet), so it is never re-tested. Option D applies only when `A1 < 30`.
- `A3 < 15` waitlist sign-ups → keep CLI + `SKILL.md` + SwiftBar permanently; skip SwiftUI `MenuBarExtra` app.
- Immich ships first-party two-way Apple Photos sync or macOS breaks unrecoverable JXA/schema invariants without workaround.

**Full native GUI (graduating the public MIT CLI repo into a commercial/Developer-ID-notarized native macOS `.app` release) requires ALL four green after Phase 1/2:**
1. `A1`: `>= 75` GitHub stars in `14` days.
2. `A2`: `>= 3/5` interviewees value write-back unprompted **and** `>= 10` outside installs complete clean nightly runs (`>= 3` on write-back, `0` corruption/loops) **and** that cohort retains clean nightly operation for `30` days before Phase 3 graduation.
3. `A3`: `>= 15` Mac app waitlist sign-ups in `14` days.
4. `A4`: schema canary and anti-loop tests pass (criteria in §6).

## 8. Open questions
- **External Mac diversity (`A2`/`A4`):** How reliably do the 20h `caffeinate` window, `osxphotos` snapshot timing, APFS purgeable space telemetry, and JXA album/keyword writes behave on external `macOS 15` / `macOS 26` / `macOS 27` libraries with non-default naming/locales?
- **PhotoKit vs. JXA write-back boundary (`FR-13`):** Can album creation/membership and favorites use `PhotoKit` (cleaner TCC/sandbox profile) while keeping keywords on JXA/AppleScript — avoiding MAS assumptions — per a 1-day feasibility spike?
- **Immich Sidecar Write co-existence:** For users who *must* mount External Libraries `:rw` for Immich XMP writes, can timestamp/provenance filtering in `mac_bridge_writes.jsonl` deterministically ignore exporter-written sidecars, or must `:ro` External Library mounts be enforced as a hard prerequisite?
- **Pricing model for Phase 3 (`A5`):** If `A3` passes, does a `$19` one-time notarized DMG + MIT core convert better than GitHub Sponsors-gated builds?
