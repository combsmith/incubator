---
artifact: market-research
status: final
---

# Market Research — PhotoSpool (icloud-nas-bridge)

- **Slug:** `photo-spool-icloud-nas-bridge`
- **Last updated:** 2026-12-12

Method: bmad-market-research, run headless (how it's solved today → gap → signal → risks). The
GitHub figures were pulled from the GitHub API on 2026-12-12; the App Store figures come from the
listing page fetched the same day. Statements marked *(thread)* come from
[Discussion #227](https://github.com/combsmith/incubator/discussions/227) and were not verified
independently.

## How it's solved today

| Alternative | What it does well | Where it falls short | Pricing / model |
|-------------|-------------------|----------------------|-----------------|
| `icloudpd` (icloud_photos_downloader) | Headless and cross-platform, so it runs on the NAS itself. 12,600 stars, pushed 2026-12-12 ([repo](https://github.com/icloud-photos-downloader/icloud_photos_downloader)) | It depends on Apple's web auth. Open auth failures in Nov–Dec 2026 include [#1499 KeyError 'salt'](https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1499), [#1557 503 on signin](https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1557) and [#1487 ADP decrypt failure](https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1487). It cannot see local Photos metadata such as albums and keywords *(thread)* | Free, MIT |
| `osxphotos` export (DIY) | Rich local metadata, incremental export, `.xmp` sidecars. 4,077 stars, active ([repo](https://github.com/RhetTbull/osxphotos)). It is the export path homelab write-ups use most often, e.g. [Kaplan-Moss TIL](https://jacobian.org/til/immich-setup/) and [Immich discussion #21251](https://github.com/immich-app/immich/discussions/21251) | It is a CLI with no GUI, scheduling or laptop resilience. The author of the thread reports ~20 h crawls when exporting straight to SMB *(thread; one library)* | Free, MIT |
| ImmiBridge | A macOS GUI that exports Photos to a dated folder or straight to Immich, with album sync to Immich. 448 stars, last release v1.1.1 on 2026-08-22 ([repo](https://github.com/emerysilb/immibridge)) | Sync is one-way only. Optimize-Storage handling and NAS-mount behaviour are not documented ([README](https://raw.githubusercontent.com/emerysilb/immibridge/main/README.md)) | Free, MIT. Notarized status unclear |
| `mirror-immich`, `iCloudImmichCleanSync`, `immichsync` | Mac → Immich bridges | Small projects: 40 stars ([repo](https://github.com/flowlogix/mirror-immich)), 26 stars ([repo](https://github.com/miltos211/iCloudImmichCleanSync)), and 1 star with the repo archived ([repo](https://github.com/bees-roadhouse/immichsync)). One-way only *(thread)* | Free / OSS |
| Parachute Backup | A consumer Mac app that backs up iCloud Photos and Drive, including shared albums, and works with local-only libraries ([App Store](https://apps.apple.com/app/parachute-backup/id6748614170)) | Too few ratings for the App Store to show a score. One reviewer asks for auto-mounting of network drives ([App Store](https://apps.apple.com/app/parachute-backup/id6748614170)). No Immich integration | $19.99 one-time on the US listing fetched 2026-12-12 ([App Store](https://apps.apple.com/app/parachute-backup/id6748614170)). Another source gives $14.99 as of May 2026 ([MacSources](https://macsources.com/parachute-backup-review/)), so the price has moved |
| Immich iOS app (direct phone backup) | Official and free | Pulls iCloud assets into a temporary on-device cache, which can use significant storage and data ([Immich docs](https://docs.immich.app/features/mobile-backup)). Does not carry Apple albums or keywords back to Apple Photos | Free, AGPL |
| Photos Takeout, PhotoSync | Named in the thread as mounted-share GUI tools | Not researched in this run: unknown — needs discovery | unknown — needs discovery |

## The gap / wedge

No tool found here combines all three of the following:

1. Exports that survive laptop sleep and Optimize Mac Storage, with spooling locally first.
2. A standalone `YYYY/MM` + `.xmp` archive on the NAS that is independent of Immich.
3. **Write-back from Immich to Apple Photos** (albums and keywords).

Point 3 is the clearest gap. Immich's own "[Feature] Two-way Sync" request has been open since
2023-10-04 with 165 upvotes and 28 comments
([discussion #4341](https://github.com/immich-app/immich/discussions/4341)), and none of the Mac
bridges reviewed claim to do it. Points 1–2 face more competition, because osxphotos already covers
most of the engine and ImmiBridge covers the GUI.

The defensible part is what the thread already built: the hardening for operational resilience and
the write-back with a provenance ledger. A GUI on its own is not defensible.

## Market signal

- **Immich adoption is large and active:** 121,267 stars, pushed 2026-12-12 ([repo](https://github.com/immich-app/immich)). This shows the size of the self-hosted
  photo audience. It does not measure Mac + Apple Photos households within it, which is
  unknown — needs discovery.
- **icloudpd pain is real and recurring:** 178 issues match "authentication" and 122 match "2FA"
  ([GitHub search, 2026-12-12](https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues?q=is%3Aissue+authentication)).
  New auth breakages continue into Dec 2026
  ([#1557](https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1557)).
  Users with Advanced Data Protection on report moving to osxphotos instead
  ([#1487](https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1487)).
- **Mac GUI bridge demand: modest but proven.** ImmiBridge reached 448 stars ([repo](https://github.com/emerysilb/immibridge)). That is the best available proxy for the
  thread's "≥150 stars in 14 days" gate. Its growth curve is unknown — needs discovery.
- **Two-way sync demand:** 165 upvotes on Immich #4341
  ([discussion](https://github.com/immich-app/immich/discussions/4341)). That discussion is about
  Immich ↔ any source, not specifically Apple Photos, so it is an upper-bound proxy.
- **Willingness to pay:** paid consumer apps exist at ~$20 one-time ([Parachute](https://apps.apple.com/app/parachute-backup/id6748614170)). Their sales volume is
  unknown — needs discovery. No data was found on whether self-hosters pay for a notarized bridge
  app: unknown — needs discovery.
- **Market size (TAM/SAM):** unknown — needs discovery. No figure is offered.

## Risks & unknowns

- **Platform dependency:** the solution relies on private `Photos.sqlite` schema and JXA automation
  of Photos.app, both of which macOS releases can break. osxphotos absorbs part of that risk.
  Apple's MAS sandbox rules out App Store distribution *(thread)*.
- **Incumbency:** osxphotos plus an Immich External Library is a documented free recipe
  ([Kaplan-Moss](https://jacobian.org/til/immich-setup/)), and ImmiBridge already ships a GUI.
  A new entrant has to win on resilience and write-back, not on "export to Immich".
- **Immich upstream:** if Immich ships two-way sync (#4341), the write-back wedge shrinks.
- **Generalization:** the hardening is proven on one library on one machine *(thread)*. Other
  macOS versions, library sizes and NAS setups are untested.
- **Support burden:** a data-safety tool that writes into users' Photos libraries carries
  reputational risk if it corrupts metadata.

## Sources

https://github.com/combsmith/incubator/discussions/227
https://github.com/icloud-photos-downloader/icloud_photos_downloader
https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1499
https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1557
https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1487
https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues?q=is%3Aissue+authentication
https://github.com/RhetTbull/osxphotos
https://jacobian.org/til/immich-setup/
https://github.com/immich-app/immich/discussions/21251
https://github.com/emerysilb/immibridge
https://raw.githubusercontent.com/emerysilb/immibridge/main/README.md
https://github.com/flowlogix/mirror-immich
https://github.com/miltos211/iCloudImmichCleanSync
https://github.com/bees-roadhouse/immichsync
https://apps.apple.com/app/parachute-backup/id6748614170
https://macsources.com/parachute-backup-review/
https://docs.immich.app/features/mobile-backup
https://github.com/immich-app/immich
https://github.com/immich-app/immich/discussions/4341
