---
artifact: prd
status: final
---

# PRD — KinFrames

- **Slug:** `kin-frames`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/282
- **Seeded from:** `brief.md`
- **Last updated:** 2026-12-29

This PRD covers the proof of concept (POC) and the smallest version worth sharing. Approval authorizes the POC only.

## Vision

Name a relative once, and Immich finds them in your photos and your home videos, including people who appear only on old tapes. KinFrames supplies the missing photos. Immich does the recognizing.

## Target User & JTBD

A self-hoster on stock Immich whose library includes home video, often digitized by one person for the whole family.

- **Find:** when old tapes are in my library, I want the people in them to turn up in People, so I can find relatives I have no photos of.
- **Complete:** when someone is already named, I want their videos on their page, so their history isn't limited to photos.

## Functional Requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-1 | Read videos through Immich's public API, skipping hidden, trashed and locked videos and any already processed | must |
| FR-2 | Sample frames across the full length of each video. If a limit applies, sample a long video less often instead of stopping early | must |
| FR-3 | Detect faces, tell people apart within a video, and pick the clearest 1–2 frames per person. Reuse one frame when it is the best view of several people | must |
| FR-4 | Offer a second pass: wait for Immich to finish recognizing the first stills, then add a third, from a different moment, for faces it left unassigned. Off or on by setting, with the default chosen from the POC results | should |
| FR-5 | Upload each still as a timeline photo dated to the video's capture time plus the frame's position | must |
| FR-6 | Stack stills under their source video, with the video as the stack's cover. Skip and report a video that is already in a stack, before uploading anything for it | must |
| FR-7 | Tag every still and record its source video and timestamp | must |
| FR-8 | Leave recognition to Immich: no separate review step and no change to its recognition settings | must |
| FR-9 | After Immich assigns a still to a person, link that person to the source video unless they are already on it | must |
| FR-10 | Offer a dry run that reports what would be uploaded and writes nothing | must |
| FR-11 | Record every still, stack, tag and person link KinFrames adds, and remove all of them, and nothing else, with one command | must |
| FR-12 | Resume after an interruption without uploading duplicates | must |
| FR-13 | Report stills whose source video has been deleted, and offer to remove them | should |
| FR-14 | Deinterlace digitized tape before detecting faces | should |
| FR-15 | Offer optional filters for minimum face size and time on screen, to reduce stills of background strangers. Time on screen is off by default, because a brief appearance may be the only one | could |

## Non-Functional Requirements

- **Privacy:** all processing is local. No telemetry. Network traffic goes only to the user's Immich server.
- **Compatibility:** public API only, with no database access. Tested against a named Immich v4 release. Stop with a clear message on an untested major version.
- **Access:** an API key limited to the permissions the tool needs.
- **Resources:** runs without a GPU, with limits on processor and memory use.
- **Licensing:** ship no model limited to non-commercial use. Check every model and dependency license before release.
- **Image integrity:** no generative face restoration. It could change who a face looks like.

## Success Metrics

| Metric | Target for the POC |
|---|---|
| Stills visible in the main timeline | 0 |
| Face-bearing scan videos with at least 1 person linkable in Immich | at least 6 of 12 |
| Matches and new people confirmed correct by a person | at least 95% |
| Extra items in Immich's Duplicates view | at most 1 per video |
| Asset count, People count and the people linked to each source video after removal | 100% equal to the starting state |

The targets are judgment calls, not benchmarks [ASSUMPTION]. With 12 videos the precision figure is only a rough check. After the POC, the demand test is acceptance by an existing tool, or at least 3 outside testers on real family video.

## Scope & Non-Goals

**In scope for the POC:** a throwaway stock Immich v4 server, copies of all 12 scan videos in which a face was found, the placement test, a comparison of 1, 2 and 3 stills, linking to the source video, removal, and a two-account sharing test.

**Order and stop rule:** run the placement test first. If stacked stills can't stay off the timeline and still start new people, stop and reconsider the fork or upstream work.

**Non-Goals:**

- Writing to any real library during the POC
- A separate people or review screen
- Changing or replacing the Immich server
- Scene search, transcription or pet detection
- Identifying strangers or looking anyone up online
- A paid or hosted product

## Open Questions

- What tells people apart within one video? Position tracking alone is likely to struggle with camera movement, cuts and people crossing. The POC should compare it with position plus color, and with a permissively licensed recognition model.
- Does Immich's scheduled recognition pick up the new stills, or must an administrator start it?
- Do stills appear in Memories, search results or Duplicates even when stacked?
- Would immich-moments accept the feature, and would it need a contributor agreement?
- Should this stay separate from CloudAlbumSync?

## Assumptions

1. A video can be the cover of a stack that contains photos, and the stacked photos still count toward new people. The v4.0.1 source suggests so, but it is untested.
2. Faces in tape-quality stills are clear enough for Immich to detect.
3. Three stills from one video can meet Immich's default of three similar faces.
4. People shared across accounts are matched to the new stills.
5. People will install an add-on, or an existing tool will take the feature.
