---
artifact: market-research
status: final
---

# Market Research — KinFrames

- **Slug:** `kin-frames`
- **Last updated:** 2026-12-30

Inputs: the idea Discussion (GitHub data gathered 2026-12-29), the feature-ideation analyst enhancement (checked against the Immich v4.0.1 source), the owner's brainstorm-outcome comment, and spot checks I re-ran on 2026-12-30 (linked inline). The brainstorm is now written up in [`brainstorm.md`](brainstorm.md).

## How it's solved today

| Alternative | What it does well | Where it falls short | Pricing / model |
|-------------|-------------------|----------------------|-----------------|
| Stock Immich (v3.4.3 / v4.0.1) | Mature face detection and clustering; people shared across a cluster group since v3.3.0 (https://github.com/immich-app/immich/releases/tag/v3.3.0) | Checks one preview frame per video, so anyone seen only elsewhere in the clip is missed (thread, `handleDetectFaces`); manual faces never seed a cluster (https://github.com/immich-app/immich/blob/v4.0.1/server/src/services/person.service.ts) | Free, AGPL-3.0 |
| open-noodle/gallery (Immich fork, "Noodle Gallery") | Whole-video faces: samples frames every 2 s plus scene cuts, tracks each person, keeps the clearest frame, shows every moment a person appears (https://docs.opennoodle.de/features/video-faces) | You have to replace your Immich server with the fork; the feature is off by default (https://docs.opennoodle.de/features/video-faces) | Free, AGPL-3.0; 998 stars on 2026-12-30 (https://github.com/open-noodle/gallery) |
| immich-moments | Scene, face and speech search over existing videos, public API only, no fork or DB access (https://github.com/Booyaka101/immich-moments) | Matches only people already named; "never creates or renames anyone" (https://github.com/Booyaka101/immich-moments) | AGPL-3.0-or-later **plus a commercial license** (older releases MIT); 1 star (https://github.com/Booyaka101/immich-moments) |
| flaviopace/immich-video-faces | Closest in technique: uploads frames for Immich to detect (https://github.com/flaviopace/immich-video-faces) | Uploads frames as archived photos and deletes them later, and never creates new people (thread, per its README) | Free; 0 stars (thread, 2026-12-29) |
| ustacrak/immich-video-faces | Finds faces across the video (https://github.com/ustacrak/immich-video-faces) | Adds manual faces; skips unnamed people by default; reads the internal DB (thread) | Free; 0 stars (thread, 2026-12-29) |
| ImmichVideoFace (CarlitoGrey) | Keyframe + fps sampling, HTML report for manual approval before writing to Immich (https://github.com/immich-app/immich/discussions/5936) | Creates people as manual faces, which can't seed recognition; reads the internal DB; its schema check doesn't match v3.4.3 (thread) | Free; 1 star (thread, 2026-12-29) |
| Apple Photos / Google Photos | People includes videos as well as photos (https://apple.co/38vvOUK, https://support.google.com/photos/answer/6128838) | Not self-hosted; not an option for this user | Bundled with the platform |

Manual workaround: name the person by hand on whatever still Immich happened to pick, or screenshot frames and upload them. I found no source describing how common this is: unknown — needs discovery.

## The gap / wedge

Among the add-ons reviewed, none leaves a lasting, machine-detected reference photo that stock Immich can learn from. The fork does the job, but only if you replace your server. The wedge is narrow and technical: **timeline-visible stills, stacked under their video, carrying the video's capture date.** Per the v4.0.1 source those stills can start a new person (`isCore` requires Timeline visibility; `searchFaces` doesn't filter by stack), and Immich still does all the recognition (https://github.com/immich-app/immich/blob/v4.0.1/server/src/repositories/search.repository.ts). Whether stacking hides them in the UI has not been tested. Two consequences make the wedge cheap to own:

- No recognition model has to ship. Frame picking can use a detector such as YuNet, which is MIT-licensed (https://huggingface.co/opencv/face_detection_yunet). That avoids the InsightFace "non-commercial research purposes only" terms on pretrained models (https://github.com/deepinsight/insightface).
- Shared people across a cluster group (v3.3.0) means one family member's digitized tapes improve matching for the whole family's libraries [ASSUMPTION: the enhancement reads this from source and it has not been tested end to end].

## Market signal

- **Demand inside Immich:** discussion #5936 "Enhancing face id Correlation for Video", opened 2023-12-22, has 101 votes and 13 comments (https://github.com/immich-app/immich/discussions/5936). Recent comments point users to ImmichVideoFace and Noodle Gallery, so add-ons do get found through it (https://github.com/immich-app/immich/discussions/5936).
- **Relative priority:** it is not a top request. The OCR request #3168 has 319 upvotes, per the thread (https://github.com/immich-app/immich/discussions/3168).
- **Adjacent platform:** PhotoPrism has an open request with 8 reactions, per the thread (https://github.com/photoprism/photoprism/issues/3483).
- **Fork traction:** the fork made whole-video faces the headline of its v5.11.0 release, per the thread (https://docs.opennoodle.de/features/video-faces), and has 998 stars (https://github.com/open-noodle/gallery).
- **Against:** the standalone add-ons have 0–1 stars each (thread, 2026-12-29; immich-moments re-checked at https://github.com/Booyaka101/immich-moments). People want this inside Immich, and there is no sign yet that they'll install a separate tool.
- **Consumer expectation:** Apple and Google both include videos in People (https://apple.co/38vvOUK, https://support.google.com/photos/answer/6128838).
- **Digitized-tape supply:** tape-transfer services such as iMemories operate at scale (https://www.imemories.com/about, https://legacybox.com/blogs/analog/imemories-cost-vs-legacybox). How many self-hosted libraries hold digitized family video: unknown — needs discovery.
- **Own evidence (one library, not market data):** in a read-only scan of 50 random videos where Immich had found no face, there was a face in 12 and a proposed match to a named person in 6. None of the matches has been confirmed by a person (thread).
- **Willingness to pay:** unknown — needs discovery. It is also moot, because the owner has dropped the paid product.

## Risks & unknowns

- **Platform dependency.** Immich's face internals moved fast in 2026: shared people (v3.3), asset face v3 (https://github.com/immich-app/immich/pull/31591), and a person-group sync fix (https://github.com/immich-app/immich/pull/34402). Mitigation: public API only, and re-check placement on every major release.
- **Incumbency or obsolescence.** Immich may ship this itself. Groundwork PR #30139 has been open and unchanged since 2026-08-16 (https://github.com/immich-app/immich/pull/30139). Immich asks for no LLM-generated PRs, so any upstream contribution needs a human author (https://github.com/immich-app/immich/blob/main/CONTRIBUTING.md). The owner counts an upstream landing as success.
- **Host-project licensing.** immich-moments is now dual-licensed AGPL plus commercial (https://github.com/Booyaka101/immich-moments). Contributing there may need a CLA or a relicensing grant. Unknown — needs discovery.
- **Biometric privacy.** Face data is biometric: local-only processing, no telemetry, tag every still, support full removal (thread).
- **Clutter and false merges.** Stills from the same scene may show up in Duplicates, smart search and Memories. Look-alike relatives may be merged across a cluster group (enhancement R2/R4). Background strangers get stills too (owner comment). Optional size and time-on-screen filters could reduce this, but a time filter could also drop a relative's only appearance.
- **SD video quality.** Faces in 480i footage are often under 60 px and Immich's detection `minScore` is 0.7 (https://docs.immich.app/install/config-file/). How many faces survive the upload: unknown — needs discovery.

## Sources

- https://github.com/immich-app/immich/discussions/5936
- https://github.com/immich-app/immich/discussions/3168
- https://github.com/photoprism/photoprism/issues/3483
- https://github.com/immich-app/immich/releases/tag/v3.3.0
- https://github.com/immich-app/immich/blob/v4.0.1/server/src/services/person.service.ts
- https://github.com/immich-app/immich/blob/v4.0.1/server/src/repositories/search.repository.ts
- https://github.com/immich-app/immich/pull/31591
- https://github.com/immich-app/immich/pull/34402
- https://github.com/immich-app/immich/pull/30139
- https://github.com/immich-app/immich/blob/main/CONTRIBUTING.md
- https://docs.immich.app/install/config-file/
- https://github.com/open-noodle/gallery
- https://docs.opennoodle.de/features/video-faces
- https://github.com/Booyaka101/immich-moments
- https://github.com/ustacrak/immich-video-faces
- https://github.com/flaviopace/immich-video-faces
- https://github.com/deepinsight/insightface
- https://huggingface.co/opencv/face_detection_yunet
- https://apple.co/38vvOUK
- https://support.google.com/photos/answer/6128838
- https://www.imemories.com/about
- https://legacybox.com/blogs/analog/imemories-cost-vs-legacybox
