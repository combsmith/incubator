---
artifact: prd
status: final
---

# PRD — PhotoSpool (icloud-nas-bridge)

- **Slug:** `photo-spool-icloud-nas-bridge`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/227
- **Seeded from:** [`brief.md`](brief.md) · [`market-research.md`](market-research.md) · [`brainstorm.md`](brainstorm.md) · [`ost.md`](ost.md)
- **Last updated:** 2026-12-12

## Vision

Give Mac households running iCloud `Optimize Mac Storage` a reliable, set-and-forget bridge between Apple Photos, a canonical home NAS archive (`YYYY/MM` originals + `.xmp` sidecars), and self-hosted Immich — resilient to laptop sleep, SSD limits, and days away from the home LAN, with provenance-guarded bidirectional sync so curated Immich albums and tags return cleanly to Apple Photos without corrupting either library.

## Target User & JTBD

Referencing personas defined in [`brief.md`](brief.md) §2:

- **Primary (Wedge B — Mac + Immich Homelab Household):** Apple Silicon / Intel Mac laptop user with `Optimize Mac Storage` enabled, a NAS over SSH/`rsync`, and self-hosted Immich, tired of `icloudpd` auth failures and manual script babysitting, and wanting curated Immich albums/tags written back to Apple Photos.
- **Secondary (Wedge A — Non-CLI Mac User, Gated to Phase 3):** Household Mac owner who wants the same NAS backup copy (full 3-2-1 replication out of scope for v1) + Immich bridge through a guided, Developer-ID-notarized menu-bar app instead of `launchd` and YAML config — unlocked only after CLI/waitlist validation gates pass.
- **Core JTBD:** *"Keep every original photo/video and Apple Photos organization safely mirrored to my NAS while traveling or sleeping, and bring my family/Immich organization back into Apple Photos automatically without silent metadata loops or SSD exhaustion."*

## Functional Requirements

| ID | Requirement | Phase | Priority |
|----|-------------|-------|----------|
| `FR-1` | **Externalized Configuration & Templated Scheduling:** Read all paths, hostnames, SSH aliases, Immich endpoint/key references, album/tag filters, and schedules from user YAML/env config (`~/.config/photospool/config.yaml`) and generated `launchd` plist templates; contain zero hardcoded usernames, hosts, or secrets in code. | Phase 0 | must |
| `FR-2` | **Laptop-Resilient Local Spool & Bounded Skip-List:** Wrap `osxphotos` incremental export into a local APFS spool directory on Mac (`~/.cache/photospool/spool`), enforce configurable SSD headroom and per-run spool size budgets (pausing cleanly instead of filling the laptop SSD), and quarantine repeatedly failing assets in a bounded retry/skip-list. | Phase 0/1 | must |
| `FR-3` | **Atomic SSH/`rsync` Staging & Automated Travel Flush:** Transfer spooled `YYYY/MM` originals + `.xmp` sidecars to the NAS over SSH/`rsync` (`--partial-dir` / atomic rename); when the NAS is unreachable (off-LAN travel), retain spooled items locally up to cap and automatically drain the queue when home SSH reachability returns. | Phase 0/1 | must |
| `FR-4` | **`caffeinate`-Guarded Run Window:** Execute `osxphotos` 6-field incremental snapshots under `caffeinate` with configurable max runtime (default `20h`) and single-instance lockfile semantics so lid-close sleep transitions recover cleanly instead of wedging subsequent runs. | Phase 0/1 | must |
| `FR-5` | **Self-Healing `bootstrapper` Runner:** Wrap daemon invocations in a crash-safe launcher (`launchd` `KeepAlive: false`, calendar/interval triggers) that sweeps stale PID locks after unexpected power loss and surfaces clean structured exit telemetry. | Phase 0/1 | must |
| `FR-6` | **Bidirectional Immich → Apple Photos Metadata Bridge:** Poll configured Immich API tags and album memberships, map asset UUID/checksum/filename back to Apple Photos local identifiers, and apply non-destructive keyword and album additions inside `Photos.app` via JXA/AppleScript automation. **Tag source & read-only behavior:** tags are read from the Immich API (database state, e.g. `GET /api/tags` + asset tag membership), never from `.xmp` files, so a tag added in Immich on an asset in a `:ro` External Library is supported *as database state*; only Immich's `.xmp` sidecar write-out is dropped on `:ro` mounts (Immich issue `#10538`) and is not relied upon. The supported Immich version range is pinned in Phase 0 `[ASSUMPTION: to be recorded after verification against a live instance]`. Before applying a delta the bridge re-reads the asset's tags via the API; a tag that is absent on re-read (edit did not persist) is skipped, logged as `unpersisted`, and never counted as a successful write-back. | Phase 0/1 | must |
| `FR-7` | **Idempotent Provenance Ledger & Anti-Ping-Pong Policy:** Record every applied bridge write in an append-only JSONL ledger (`mac_bridge_writes.jsonl`) with asset ID, normalized tag/album delta, source authority, and hash/timestamp; enforce anti-loop checks and document/validate Immich External Library `:ro` mount isolation (preventing Immich `Sidecar Write` / exporter `.xmp` infinite edit loops). `:rw` mounts are unsupported (unvalidated) until the provenance-filter loop test passes. Validation (`FR-10`) must include a case where a tag edit on a `:ro` asset fails to persist and assert the ledger records no applied write and `photospool status` reports a warning. | Phase 0/1 | must |
| `FR-8` | **Fail-Closed `Photos.sqlite` Schema Canary:** Inspect required read/lookup tables and macOS Photos DB schema invariants on startup before touching any state; if an unexpected schema change is detected (e.g., macOS upgrade), abort write-back immediately in fail-closed read-only safety mode and emit an actionable alert. | Phase 0/1 | must |
| `FR-9` | **4-Layer Healthcheck & CLI Diagnostics (`photospool status`):** Report clear pass/warn/fail status across Layer 1 (`launchd` scheduler heartbeat), Layer 2 (local spool backlog age, skip-list count, APFS free space), Layer 3 (NAS SSH connectivity & `YYYY/MM`/`.xmp` drift check), and Layer 4 (Immich API reachability, provenance ledger freshness, schema canary). | Phase 0/1 | must |
| `FR-10` | **Automated Verification & Second-Mac Dry-Run Suite:** Ship deterministic unit/integration tests (mocked `osxphotos`/Immich/JXA fixtures validating pause-on-low-disk, travel queue drain, XMP ping-pong suppression, and canary abort) and verify `>= 7` consecutive clean nights on a second distinct Mac before tagging public `v0.1`. | Phase 0 | must |
| `FR-11` | **Conversational `SKILL.md` Onboarding & Diagnostic Agent:** Provide an agent-compatible setup skill walking installers step-by-step through macOS Full Disk Access + Photos Automation TCC grants, SSH key pairing, config generation, Immich `:ro` mount verification, and first dry-run check. | Phase 1 | should |
| `FR-12` | **SwiftBar Menu-Bar View (Zero-Notarization UI) & Waitlist:** Provide an optional SwiftBar plugin reading `photospool status --json` (sync state, last run, spool count, quick Pause/Flush trigger) plus a README fake-door `"Mac app waitlist"` form to quantify demand (`A3`) and paid/sponsor preference (`A5`). | Phase 1 | should |
| `FR-13` | **`PhotoKit` vs. JXA Write-Back Feasibility Spike:** Execute a time-boxed 1-day engineering POC testing whether album creation/membership can move to native `PhotoKit` while keeping only keyword mutation on JXA (per WWDC26 Session 8018 public API limits). | Phase 2 | should |
| `FR-14` | **Gated Native SwiftUI `MenuBarExtra` App & Developer-ID DMG:** Native menu-bar app wrapping the daemon with guided TCC permission onboarding, live status indicators, Pause/Resume/Travel-Flush controls, Sparkle auto-updates, and Apple Developer-ID notarized DMG distribution *(unlocked ONLY when Phase 1–2 validation gates `A1`–`A4` pass)*. | Phase 3 (Gated) | could |

## Non-Functional Requirements

- **Data Safety & Non-Destructive Guarantees:** Never delete originals in Apple Photos or overwrite NAS originals silently. All provenance writes (`FR-7`), spool moves (`FR-3`), and lock updates (`FR-5`) must use atomic write-and-rename semantics. Write-back fails closed (`FR-8`) if `Photos.sqlite` schema verification fails.
- **Privacy, Secrets & Security:** Keep all credentials (`IMMICH_API_KEY`, SSH keys) in macOS Keychain / restricted `0600` env files or SSH agent — never in YAML snapshots, logs, or XMP sidecars. Redact usernames/hostnames from shareable diagnostic bundles (`photospool doctor --redact`).
- **Resource & Battery Discipline:** Cap local spool disk usage cleanly (configurable GB ceiling + minimum free APFS GB floor) so `Optimize Mac Storage` Macs do not run out of disk. Do not wake a battery-powered sleeping Mac unnecessarily unless configured.
- **Portability & Licensing:** Clean MIT-licensed core supporting Apple Silicon across `macOS 15` (Sequoia), `macOS 26` (Tahoe), and `macOS 27` (Golden Gate)+ (and Intel on `macOS 15`–`26`), plus zero private infrastructure identifiers anywhere in repo history or defaults.
- **Code Quality & CI:** Automated lint, type check, unit test suite covering spool/ledger/canary edge cases, and reproducible release packaging.

## Success Metrics

Metrics follow the staged validation funnel tying back to [`brief.md`](brief.md) §4–§7 and [`ost.md`](ost.md):

| Stage | Metric / Gate | Target | Pivot / Stop Trigger |
|-------|---------------|--------|----------------------|
| **Phase 0 Exit** | Second-Mac dry-run stability & automated test pass | `>= 7` consecutive clean nightly runs on an independent Mac + `100%` test pass (`FR-10`) | Fix regressions before public release |
| **Phase 1 Demand (`A1`)** | Public GitHub stars within `14` days of launch (`r/immich` + `r/selfhosted`) | `>= 75` stars (`>= 150` = strong) `[ASSUMPTION]` | `< 30` stars → pivot to Option D upstream PRs (`ImmiBridge` / `mirror-immich`) |
| **Phase 1 GUI Waitlist (`A3`)** | README fake-door `"Mac app waitlist"` sign-ups within `14` days | `>= 15` sign-ups (`>= 30` = strong) `[ASSUMPTION]` | `< 15` sign-ups → keep CLI + `SKILL.md` + SwiftBar permanently; skip Phase 3 `.app` |
| **Phase 2 Wedge (`A2`)** | `#4341`/`r/immich` interviews + external beta (14–30 day onboarding window) | `>= 3/5` interviewees name write-back top-3 unprompted **AND** `>= 10` outside users finish clean nightly runs (`>= 3` running write-back, `0` loops/corruption) **AND** that cohort retains clean nightly operation for `30` days before Phase 3 graduation | `< 3/5` value write-back → drop bidirectional promise |
| **Phase 2 Compatibility (`A4`)** | Schema canary + anti-loop tests (criteria in [`brief.md`](brief.md) §6) | Canary passes on `macOS 15` and `26` (`macOS 27` GA best-effort until a `macOS 27` runner/host is available; next-release developer betas best-effort, non-blocking) and aborts fail-closed on a mutated-schema fixture; `0` re-applied writes over `>= 3` sync cycles on an Immich `:ro` mount | Fatal unrecoverable macOS breakage → restrict to read-only export |
| **Outcome (30-Day Retention)** | Retained active external households running nightly backups + sync | External users retaining clean nightly runs at `30` days (`>= 10` baseline cohort) | Reassess reliability bottlenecks & onboarding friction |

## Scope & Non-Goals

**In Scope (Phase 0–2 evidence-gathering authorized upon PR #228 approval; matches [`brief.md`](brief.md) §7):**
- macOS headless CLI + `launchd` daemon for `osxphotos` APFS spooling, SSH/`rsync` NAS transfer, travel queue flush, provenance-ledgered JXA write-back from Immich API (`FR-1`–`FR-10`).
- `SKILL.md` setup wizard (`FR-11`), SwiftBar plugin + waitlist capture (`FR-12`), and 1-day `PhotoKit` write-back spike (`FR-13`).

**Explicitly Gated (Requires Phase 1–2 Gate Sign-off):**
- Phase 3 Developer-ID-notarized SwiftUI `MenuBarExtra` app, Sparkle updater, paid/Sponsorware DMG billing (`FR-14`), and graduating the public MIT CLI repo into a commercial/Developer-ID-notarized native macOS `.app` release.

**Non-Goals (Out of Scope):**
- Cross-platform headless Linux/Docker iCloud web scraping (that is `icloudpd`'s domain and intentionally avoided).
- Mac App Store sandboxed app distribution (incompatible with full `Photos.sqlite` + JXA keyword automation per WWDC26 Session 8018).
- Bidirectional file *deletion* syncing (deleting in Immich never auto-deletes originals in Apple Photos or NAS archival copies).
- Acting as an Immich server installer or NAS RAID/ZFS provisioner.

## Open Questions

- Exact boundary between `PhotoKit` album mutations and JXA keyword mutations after running `FR-13`.
- Whether users sharing a single household NAS across *multiple* Apple Accounts / Macs need per-user spool prefixes (`YYYY/MM/<source>/`) out of the box in `v0.1` vs. `v0.2`.
- Best distribution & monetization model if Phase 3 unlocks (`$19` notarized DMG + MIT core vs. Sponsor-gated notarized binary).
- Upstream `Immich #4341` timeline: monitor Immich releases in case native External Library sync changes write-back API assumptions.

## Assumptions

| Assumption | Load-bearing risk | Earliest invalidation test |
|------------|-------------------|----------------------------|
| At least `>= 75` GitHub stars and `>= 15` waitlist sign-ups materialize within `14` days of a clean CLI launch `[ASSUMPTION]` | Building even an externalized CLI ecosystem has no audience | Phase 1 launch on `r/immich` + `r/selfhosted` (`A1`, `A3`) |
| `>= 3/5` target users rank Immich → Apple Photos write-back as a top-3 need rather than wanting one-way export `[ASSUMPTION]` | Core differentiator collapses into crowded `ImmiBridge`/`osxphotos` space | `5` problem interviews from `#4341` / `r/immich` (`A2`) |
| `osxphotos` 6-field snapshot + 20h `caffeinate` window + `mac_bridge_writes.jsonl` generalize beyond one 93k-asset Mac setup `[ASSUMPTION]` | Hidden machine-specific timing or APFS edge cases break outside users | Second-Mac 7-night run (`FR-10`) + `>= 10` external beta installs (`A2`) |
| Enforcing Immich External Library `:ro` (or provenance hash/timestamp filtering) prevents `.xmp` sidecar ping-pong loops `[ASSUMPTION]` | Silent tag thrashing or DB/sidecar divergence (`docs.immich.app` `#10538`) | Automated loop integration tests + Phase 2 write-back cohort (`FR-7`, `FR-10`) |
| `Photos.sqlite` schema canary cleanly catches macOS `26`/`27` changes before any JXA mutation runs `[ASSUMPTION]` | Silent library metadata corruption after OS updates | Multi-version schema verification & fail-closed tests (`FR-8`, `A4`) |
