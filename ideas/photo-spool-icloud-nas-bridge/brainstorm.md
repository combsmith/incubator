---
artifact: brainstorm
status: final
---

# Brainstorm — PhotoSpool (icloud-nas-bridge)

- **Slug:** `photo-spool-icloud-nas-bridge`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/227
- **Last updated:** 2026-12-12

> *Provenance note:* This synthesis captures the problem framing, architectural trade-offs, and divergent-to-convergent option set evaluated across [Discussion #227](https://github.com/combsmith/incubator/discussions/227), the analyst enhancement thread, and the `2026-12-12` competitive audit (`GitHub` + `US Mac App Store` API). All market counts and validation thresholds are grounded or explicitly tagged `[ASSUMPTION]`.

## Problem space

Self-hosted Mac households want Apple Photos + iCloud as the effortless mobile capture UX **without** surrendering long-term custody or AI/family organization on their NAS and Immich server. Digging down with a Five-Whys chain exposes why "just mount the NAS and run a script" breaks:

1. **Why not pull straight from iCloud on the NAS (`icloudpd`)?** Reverse-engineered Apple web auth and 2FA/ADP break repeatedly (`178` auth / `122` 2FA issues on `icloudpd`, GitHub search counts `[ASSUMPTION]` pending verification), and headless web scrapers miss local Apple Photos metadata (albums, keywords).
2. **Why not point `osxphotos` at an SMB NAS mount?** With `Optimize Mac Storage`, laptops sleep on lid-close, disconnect when leaving the home LAN, and hit ~20h SMB stalls across ~93k assets *(author single-library deployment)*.
3. **Why not run `Photos` -> NAS export with existing Mac GUI apps (`ImmiBridge`, `Parachute Backup`, `Photos Takeout`)?** All reviewed GUI tools are one-way exporters: none offer off-LAN local spool recovery **and** bidirectional write-back of Immich albums and tags into Apple Photos.
4. **Why not ship a sandboxed Mac App Store SwiftUI app directly?** [WWDC26 Session 8018](https://developer.apple.com/videos/play/wwdc2026/8018/) left `PhotoKit` without public keyword fetch/query APIs, and the MAS sandbox blocks direct `Photos.sqlite` + JXA writes — requiring Developer-ID notarization outside MAS if a full GUI is justified.
5. **Why not ship bidirectional `.xmp` sync immediately to everyone?** [Immich XMP Sidecars](https://docs.immich.app/features/xmp-sidecars) merge `digiKam:TagsList` back to disk only on writable External Library mounts (and silently drop edits on `:ro` mounts, issue `#10538`) without syncing albums — creating a real XMP ping-pong risk unless provenance and ownership are engineered up front.

**Core framing question:** *What is the highest-leverage, lowest-risk path to package a production-proven local Mac spooler + bidirectional Immich metadata bridge for outside Mac households without over-building an unvalidated native GUI?*

## Ideas explored

| Option | Concept | Promise | Why kept / dropped |
|--------|---------|---------|--------------------|
| **1. Status quo DIY scripts (`icloudpd` / raw `osxphotos`)** | Publish blog post / dotfiles gist only | Zero maintenance burden; zero packaging effort | **Dropped as primary:** leaves laptop sleep/travel recovery, TCC pitfalls, and write-back provenance unsolved for normal users; still useful only as docs if everything fails |
| **2. Pure MAS consumer app (Wedge A)** | SwiftUI app targeting Mac -> NAS consumer backup (`$19.99` like Parachute Backup) | Broadest consumer framing | **Dropped for v1:** MAS sandbox blocks `Photos.sqlite` / JXA keyword write-back; Parachute Backup + Photos Takeout already exist in MAS without strong proven rating velocity |
| **3. Option A — Public MIT CLI/Daemon only** | Package hardened `osxphotos` spool + SSH travel flush + JXA write-back + provenance ledger (`mac_bridge_writes.jsonl`) with externalized YAML config | Low ~1-week effort (engine built in production); cleanly tests demand via stars & real installs | **Kept (Phase 1 core):** proves engine generalization (`A2`) and organic demand (`A1`) before investing in native UI |
| **4. Option B — Conversational `SKILL.md` + SwiftBar v1** | Pair CLI daemon with an agent-assisted setup skill (`FDA`, SSH keys, healthcheck) plus lightweight SwiftBar status bar + HTML dashboard | Addresses the "what is broken in TCC/launchd" pain (share of pain solved is an `[ASSUMPTION]`, unmeasured) at `~0` GUI/notarization cost | **Kept (bundled into Phase 1):** immediately bridges the UX gap for agent/CLI adopters while keeping notarization cost at zero |
| **5. Option C — Notarized SwiftUI `MenuBarExtra` `.app` + paid/sponsor DMG** | Full native macOS menu-bar app (TCC onboarding wizard, live sync status, Pause/Flush controls, Sparkle auto-update) outside MAS | Makes PhotoSpool accessible to non-CLI Mac + Immich users (`Wedge B` -> `Wedge A`) | **Kept as Gated Phase 3 only:** 2–3 weeks of native UI + Apple Developer ID notarization only unlocks if Phase 1–2 gates (`A1`–`A4`) pass |
| **6. Dual-mode CLI + XMP `:rw` two-way file sync** | Let both Mac exporter and Immich write `.xmp` sidecars on a writable NAS share | Avoids Immich API dependency for tags | **Dropped (dangerous default):** high risk of timestamp races / ping-pong overwrite loops (`docs.immich.app`); also drops album structure (Immich doesn't write albums to XMP). Kept Immich API + `:ro` External Library boundary instead |
| **7. Option D — Upstream contribution fallback** | Contribute spool queue or write-back module as PRs to `ImmiBridge` (`448★`) or `mirror-immich` (`40★`) | Meets users in an existing repo instead of competing | **Kept as pivot trigger:** executes automatically if Phase 1 gets `< 30` GitHub stars after `14` days |

## Selected direction

Converge on a **staged Option A + B launch leading to a gated Option C (with Option D fallback)**:

1. **Phase 0 — Harden & De-risk First:** Validate `>= 7` consecutive clean nights on a second test Mac, externalize every machine/user/path constant into YAML + templated `launchd` plists, add automated pytest/bats coverage for spool pauses, travel flushes, `Photos.sqlite` fail-closed schema canary, and anti-ping-pong ledger filtering.
2. **Phase 1 — Ship Public MIT CLI/Daemon + `SKILL.md` + SwiftBar v1 + Waitlist:** Release anonymized core + setup wizard + zero-notarization SwiftBar status view on `r/immich` and `r/selfhosted`, attaching a README `"Mac app waitlist (MenuBarExtra)"` fake-door to measure real native-GUI appetite.
3. **Phase 2 — Validate Write-Back Wedge & Generalization:** Recruit `5` problem interviewees from Immich `#4341` / `r/immich` (`>= 3/5` rank write-back top-3 unprompted), validate `>= 10` external installs completing clean nightly runs (`>= 3` exercising write-back cleanly with zero metadata loops) with that cohort retaining clean nightly operation for `30` days before Phase 3 graduation, and run a 1-day `PhotoKit` vs. JXA write-back spike.
4. **Phase 3 Gate (or Pivot):** Only build the Developer-ID-notarized SwiftUI `MenuBarExtra` `.app` (graduating the public MIT CLI repo into a commercial/Developer-ID-notarized native macOS `.app` release) if **`A1` (`>= 75★` in `14` days)**, **`A2` (write-back + clean external runs)**, **`A3` (`>= 15` waitlist sign-ups within `14` days)**, and **`A4` (schema canary + anti-loop tests)** all pass. Otherwise: `A1 < 30★` → pivot to upstream Option D PRs; `30–74★` → stay lean as CLI + `SKILL.md`; and if `A1 >= 75★` but `A2`, `A3`, or `A4` fails → no Phase 3 build; keep CLI + `SKILL.md` + SwiftBar (dropping the write-back promise if `A2` fails on write-back value, or restricting to read-only export if `A4` fails fatally) and re-test only a failed `A2` or `A4` gate. An `A3 < 15` waitlist miss is final and never re-tested: skip the SwiftUI app permanently.

## Open questions

- Does `PhotoKit` cover album creation/membership cleanly enough in a 1-day spike to minimize JXA surface area (`macOS 15`–`27`)?
- Can an external tester with an existing Immich `:rw` External Library opt into write-back safely via provenance/hash filtering, or must `:ro` mount isolation be mandatory?
- If `A3` clears `15+` sign-ups, do adopters prefer MIT + optional GitHub Sponsors, or MIT engine + `$19` notarized DMG?
