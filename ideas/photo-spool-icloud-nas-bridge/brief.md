---
artifact: brief
status: final
---

# Decision Brief — PhotoSpool (icloud-nas-bridge)

- **Slug:** `photo-spool-icloud-nas-bridge`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/227
- **Author / owner:** don-petry (idea) · Mary 📊 (brief)
- **Status:** `ready-for-decision`
- **Last updated:** 2026-12-12

## 1. Problem
Mac households that keep Apple Photos as the family front end want a real 3-2-1 copy on a home NAS
and, increasingly, in self-hosted Immich. Today's options each break somewhere:

- **Headless iCloud scrapers** like icloudpd break on Apple auth changes. Open failures in Nov–Dec
  2026 include https://github.com/icloud-photos-downloader/icloud_photos_downloader/issues/1557 and
  #1499. They also cannot see local albums or keywords.
- **Exporting straight to an SMB share** is slow and fragile on laptops that use Optimize Mac
  Storage (*evidenced only by the author's own library*, https://github.com/combsmith/incubator/discussions/227).
- **No reviewed Mac bridge** writes Immich albums and keywords back to Apple Photos. Photos Takeout
  and PhotoSync are not yet researched. Immich's two-way sync request
  (https://github.com/immich-app/immich/discussions/4341) covers sync with any source, not Apple Photos specifically.

**Evidenced vs. asserted:**
- *Evidenced:* the auth breakage (issue tracker) and the open two-way request (165 upvotes, same URL).
- *Asserted, n=1:* the SMB/laptop pain and the claim that PhotoSpool fixes it. This rests on the
  author's single production spike, with 93k assets (https://github.com/combsmith/incubator/discussions/227).

## 2. Target user & JTBD
- **Who:** Mac owners with small SSDs and Optimize Mac Storage who also run a home NAS, and
  especially homelab households running Immich alongside Apple Photos (Wedge B). [ASSUMPTION]
  Wedge B is chosen as the primary segment because it is where the cited gap is.
- **Job to be done:** When my MacBook only holds thumbnails of my iCloud library and is often
  asleep or away, I want new photos and their Apple metadata to land on my NAS and in Immich, with
  Immich's tags flowing back, so I own a complete, browsable archive without babysitting scripts.

## 3. Market & competitive context
Free incumbents cover most of the engine:

- **icloudpd:** 12,600 stars, https://github.com/icloud-photos-downloader/icloud_photos_downloader
- **osxphotos:** 4,077 stars, https://github.com/RhetTbull/osxphotos. Pairing it with an Immich
  External Library is a documented DIY recipe.
- **ImmiBridge:** already ships a free Mac GUI for one-way Photos → folder/Immich export
  (448 stars, https://github.com/emerysilb/immibridge).
- **Parachute Backup:** the paid consumer comparable, $19.99 one-time (https://apps.apple.com/app/parachute-backup/id6748614170).
  Its sales volume is unknown — needs discovery.

**The gap** is laptop-resilient spooling together with **Immich → Apple Photos write-back** (among the tools
reviewed; Photos Takeout and PhotoSync are not yet researched). The GUI alone is not a gap. Market size is unknown — needs discovery. Detail is in
[`market-research.md`](market-research.md); the tree is in [`ost.md`](ost.md).

## 4. Opportunity → solution
- **Desired outcome (metric):** households running PhotoSpool nightly, retained at 30 days.
  Leading indicator: the thread's 14-day gate of ≥150 stars or ≥30 waitlist sign-ups. [ASSUMPTION]
- **Opportunity addressed:** backups break on laptops, and Immich metadata never returns to
  Apple Photos.
- **Proposed solution(s):**
  - an MIT headless daemon/CLI (spool → rsync/SSH, plus the provenance-ledgered metadata bridge)
  - *later*, a notarized SwiftUI `MenuBarExtra` control app, or SwiftBar + HTML for v1.

## 5. Value & feasibility (rough)
- **Impact:** Medium. The pain is real for a niche (the auth issues and #4341 are evidence), but
  the free incumbents cap the upside, and no revenue evidence exists.
- **Effort:**
  - open-sourcing the generic CLI/daemon: small–medium (thread)
  - the native app with a notarization pipeline: ~2–3 weeks (thread estimate)
- **Prioritization score:** ICE = 3 × 2 × 3 = 18 (of a possible 125)
  - **Impact 3/5:** a real niche pain and a clear write-back gap, but a free GUI competitor already exists.
  - **Confidence 2/5:** rung 2. The thread plus cited market context (issue trackers, star counts,
    #4341 upvotes) is the evidence. There is no user signal beyond the author's own use: no
    interviews, waitlist or third-party installs. RICE is not used because Reach is unmeasured.
  - **Ease 3/5:** the engine already runs in production, so the CLI is cheap to ship. The native
    app, TCC onboarding and the fragility of `Photos.sqlite` and JXA pull Ease down.

## 6. Riskiest assumptions & cheapest test
| # | Assumption | If wrong… | Cheapest test | Result |
|---|-----------|-----------|---------------|--------|
| 1 | Enough Mac + Immich users want resilient spooling and write-back beyond what osxphotos + ImmiBridge already give them | There is no audience for a third bridge, and the idea dies | Publish the anonymized CLI repo with a README demo, post it to r/immich and r/selfhosted, and add a "Mac app waitlist" fake door. Pass means ≥150 stars **or** ≥30 waitlist sign-ups in 14 days (the thread's gate, [ASSUMPTION] thresholds) | — |
| 2 | Immich → Apple Photos write-back is the feature users value most | The wedge collapses into "yet another one-way exporter" | 5 problem interviews with Mac + Immich users recruited from #4341 commenters; count how many name write-back unprompted | — |
| 3 | The hardened engine generalizes beyond one library and machine | Support load and data-safety incidents sink adoption | A 1-week beta with 3–5 outside testers on different macOS, NAS and library sizes; track failed runs and metadata errors | — |
| 4 | Someone will pay for a notarized app (as opposed to sponsorware) | The native app never repays its 2–3 weeks | A "pay $X / sponsor for the signed app" button on the waitlist; count conversions | — |

## 7. Recommendation (go / no-go)
**park**: buy evidence first. The engine is largely built and the write-back gap is real and
cited, but the only user evidence is the author's own (Confidence 2/5). Free incumbents also already
cover one-way export with a GUI.

Test #1 costs almost nothing because the code exists. Run it, together with the #2 interviews,
before approving any native-app work.

**A POC would need to prove three things to graduate:**
1. The 14-day demand gate passes.
2. At least 3 of 5 interviewees value write-back.
3. At least 3 outside testers complete a clean nightly run with zero metadata errors.

**What would make the decider say no:**
- the demand gate is missed by a wide margin, e.g. fewer than 50 stars and fewer than 10 sign-ups [ASSUMPTION]
- interviewees are satisfied with osxphotos or ImmiBridge
- Immich ships two-way sync upstream

The decision is the human's, made by applying `idea:approved`.

## 8. Open questions
- No `brainstorm.md` exists for this idea. This brief falls back on the Discussion alone.
- No enhancement comment or idea-triage verdict was available. The score is uncalibrated against the queue.
- Wedge A (consumer NAS backup) was not assessed: there are no paid-volume or review data for
  Parachute, Photos Takeout or PhotoSync. Unknown — needs discovery.
- Mac + Immich household count and ImmiBridge's star-growth curve: unknown — needs discovery.
- Licence and monetization: MIT + paid DMG, or sponsorware? Willingness to pay is untested.
- How exposed is the engine to macOS 27 changes in `Photos.sqlite` and JXA?
