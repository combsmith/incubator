---
artifact: brief
status: final
---

# Decision Brief — KinFrames

- **Slug:** `kin-frames`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/282
- **Author / owner:** idea owner don-petry; brief by Mary (Analyst, automated)
- **Status:** `ready-for-decision`
- **Last updated:** 2026-12-30

## 1. Problem
Stock Immich looks for faces in one preview frame per video. Anyone who appears elsewhere in the clip is never detected, and faces added through `POST /api/faces` are manual, so they never seed recognition (thread, confirmed in source: https://github.com/immich-app/immich/blob/v4.0.1/server/src/services/person.service.ts). This hurts most for people who exist only in digitized home video, such as a relative who has died. Evidence from one library: of 50 videos where Immich found no face, 12 had a face and 6 had a proposed match to a named person (thread; the matches are not yet confirmed by a person). Why now: Immich v4.0.1 shipped on 2026-12-21, shared people across a cluster group has existed since v3.3.0, and the upstream groundwork has stalled (https://github.com/immich-app/immich/pull/30139).

## 2. Target user & JTBD
- **Who:** a self-hoster running stock Immich, whose library includes digitized family tapes. Often one family member digitizes for a shared cluster group. How many such libraries exist: unknown — needs discovery.
- **Job to be done:** When I've digitized old family tapes into Immich, I want the people in them to be found and matched like those in my photos, so I can find relatives who appear only on video and see every video of the people I've already named.

## 3. Market & competitive context
Detail is in [`market-research.md`](market-research.md). The takeaway: the only complete solution is the Noodle Gallery fork, which needs a server swap (https://docs.opennoodle.de/features/video-faces). Of the four add-ons, none leaves a lasting machine-detected reference photo. They match only named people, use manual faces, or delete their frames (thread; https://github.com/Booyaka101/immich-moments). Demand is real but modest: #5936 has 101 votes since 2023 (https://github.com/immich-app/immich/discussions/5936), against 319 for OCR, per the thread (https://github.com/immich-app/immich/discussions/3168). The add-ons have 0–1 stars each (thread, 2026-12-29). Willingness to install a separate tool is the weakest signal.

## 4. Opportunity → solution
Mapped in [`ost.md`](ost.md).
- **Desired outcome (metric):** share of face-bearing videos with at least one person linkable in stock Immich (baseline 0/12 in the scan, target 6/12 or more), with precision of 95% or more and 0 stills visible in the timeline. The targets come from the analyst enhancement [ASSUMPTION].
- **Opportunity addressed:** relatives seen only on video never reach People, and named people's video history is incomplete. Both jobs carry equal weight (owner).
- **Proposed solution(s):** one pipeline. Pick the 1–2 clearest frames per person, using a detector such as MIT-licensed YuNet plus a way to tell people apart within the video (§8). An optional second pass waits for Immich's recognition, then adds a third still for faces it left unassigned. Upload them as timeline photos with the video's capture date, stack them under the video, and tag them for full removal. Once Immich assigns a person, link that person to the source video. Delivery order: offer it to immich-moments, else release a small open-source tool, then share the results on #5936 in a human-written post.

## 5. Value & feasibility (rough)
- **Impact:** medium. It is high for the affected families (irreplaceable people) and is multiplied across a cluster group, but the segment is niche and the size is unknown.
- **Effort:** small. Phase 0 takes about 1 evening, Phases 1–2 take about 3 days, and an MVP add-on takes about 2–3 weeks [ASSUMPTION].
- **Prioritization score:** ICE = 3 × 3 × 3 = 27 / 125
  - **Impact 3/5:** medium, for the reasons above.
  - **Confidence 3/5:** rung 3, a cited demand signal (#5936 votes, the fork shipping the feature, consumer parity), plus the source-level enhancement and a one-library scan. It is not rung 4 because no user other than the owner has been asked, and the still-photo step is untested.
  - **Ease 3/5:** the core pipeline is ffmpeg plus a detector plus the public API, but it depends on untested stack and timeline behaviour and on an Immich API that changes quickly.

## 6. Riskiest assumptions & cheapest test
| # | Assumption | If wrong… | Cheapest test | Result |
|---|-----------|-----------|---------------|--------|
| 1 | Stills kept in Timeline visibility and stacked under their video stay out of the timeline and still start new people (F1/F2), with no unacceptable Duplicates or Memories noise | The stock-Immich path loses its advantage. Fall back to the fork or wait for upstream | 1-evening spike: stock Immich v4.0.1 in Docker, the 12 face-bearing videos from the scan, deinterlaced stills with the capture date, upload, tag, stack; check the timeline, People, Duplicates and removal by tag | **Mostly holds.** 0 stills on the timeline, 0 extra Duplicates, new people started, exact removal. Stills do appear in Memories until archived. Deinterlacing is untested: none of the 12 videos is interlaced. See [the spike](../../pocs/kin-frames/README.md) |
| 2 | 1–3 stills per person cross Immich's `minFaces = 3` and its detection threshold on SD footage | People seen in one video are never suggested, and the value shrinks to matching named people | Same server: 1, 2 and 3 stills per unknown person; count suggestions and faces Immich detects vs. YuNet | **Holds with 3 stills.** Empty library: 1, 2 and 3 stills gave people in 1, 2 and 5 of 12 videos. With named people in the library: 3, 5 and 6. Sending 2 first and a third only for the unmatched also gave 6, and avoids duplicates of known people. On 41 old home movies, mostly scanned film, 34 gained a person |
| 3 | People will run an add-on, or the immich-moments author will take the feature | A fifth small add-on that few people install | Send the Phase 0–1 numbers to the immich-moments author and recruit on #5936; pass with acceptance or 3 or more outside testers [ASSUMPTION: threshold from the enhancement] | — |
| 4 | Linking the source video to a person via a manual face makes the video show on that person's page | Job 2 (complete history) is only half-served | 10-minute API test on the same server | **Holds.** The link works through the public API and is removed cleanly |

## 7. Recommendation (go / no-go)
**go**, for a time-boxed POC (Phases 0–2, about 1 week), not for a product. The test of the riskiest assumption costs one evening. The owner accepts success by any route, including upstream, and has dropped the paid product, which removes the InsightFace licensing and willingness-to-pay questions. The wedge (stock Immich, no fork, nothing permanently manual) is confirmed in source but not tested in the UI. The POC is how to buy that evidence.

**A POC must prove** (thresholds from the enhancement [ASSUMPTION]): (a) stacked timeline stills are hidden and still seed People on stock v4.0.1; (b) at least 6 of the 12 face-bearing scan videos yield a linkable or matched person, with precision of 95% or more confirmed by a person; (c) removal returns the asset count, People count and the people linked to each source video exactly to baseline; (d) a second cluster-group user's named people match the stills without manual linking.

**What should make the decider say no:** row 1 fails (stacking hides nothing, or stacked stills can't start a person); the immich-moments author declines and no outside testers turn up, which would leave a fifth unused tool; or Immich lands #30139 first. That last one is a fine outcome, but it means stopping. The decision is the human's, made by applying `idea:approved`.

## 8. Open questions
- How many self-hosted libraries hold digitized family video: unknown — needs discovery.
- immich-moments is now dual-licensed AGPL plus commercial. Would a contribution need a CLA or grant?
- Does the nightly recognition job pick up stills flipped or added later, or is an admin "Missing" re-queue needed?
- The detector still has to tell people apart within one video. IoU tracking alone is likely to struggle with camera movement and cuts. The POC should compare it with position plus color, and with a permissively licensed embedding model.
- Should this stay separate from CloudAlbumSync? The enhancement says yes until Phase 2. The owner has not decided.
