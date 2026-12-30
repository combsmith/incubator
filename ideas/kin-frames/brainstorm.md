---
artifact: brainstorm
status: final
---

# Brainstorm — KinFrames

- **Slug:** `kin-frames`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/282
- **Last updated:** 2026-12-29

This records the exploration in Discussion #282: a source review of Immich, a scan of one library, a review of existing tools, and the idea owner's answers to three design questions.

## Problem space

Immich looks for faces in one preview frame per video. People who appear only elsewhere in a clip are missed. That matters most for people who exist only in old home video, such as a relative who has died. The session asked: how can a stock Immich library learn about the people inside its videos, in a way other families can use and someone will maintain?

A read-only scan of 50 random videos where Immich had found no face turned up a face in 12, and a proposed match to a named person in 6. No person has confirmed those matches yet.

## Ideas explored

| Idea | Promise | Why kept / dropped |
|------|---------|--------------------|
| A. Clearest stills uploaded as ordinary photos, stacked under their video | Immich does all detection, grouping and matching. One pipeline serves unknown and named people | **Selected.** Needs only the public API. Stacking behavior is untested |
| B. Manual faces through `POST /api/faces` | Simple, and the video shows on the person's page | **Kept for linking only.** Manual faces never start a new person in recognition |
| C. Upload frames as archived photos | No timeline clutter | **Dropped as the default.** Archived faces can join an existing person but can't start one |
| D. Write face embeddings into Immich's database | Exact control | **Dropped.** Depends on internal tables that changed in 2026 and broke an existing tool's schema check |
| E. Switch to the open-noodle/gallery fork | The feature already exists | **Dropped for this idea.** Users must replace their server. It is the fallback if A fails |
| F. Build it into Immich | Reaches the most users | **Kept as a possible outcome.** Immich asks for no LLM-generated PRs, so a person must write it |
| G. Immich workflow plugin | Runs inside Immich | **Dropped.** The v4.0.1 plugin functions cover albums, tags and web requests, not faces or uploads |
| H. Separate review screen for unknown faces | Keeps strangers out | **Dropped by the owner.** Immich's own settings decide when to suggest a person |
| I. Paid product | Revenue | **Dropped.** Not a goal, and InsightFace's pretrained models are for non-commercial research only |

## Selected direction

Idea A, shaped by three owner decisions:

1. **Both jobs count equally:** find relatives who appear only in video, and complete the video history of people already named.
2. **Any delivery route is a success:** an existing tool, our own open-source tool, or Immich itself.
3. **Unknown people go straight into Immich.** Immich's configuration decides when there are enough examples to suggest a person.

Decision 3 differs from the analyst's suggestion in the Discussion to upload stills as archived and review unknown people first. The owner's decision stands. Stills therefore go to the timeline, stacked under their video.

Delivery order: prove the still-photo step on a throwaway server, offer it to immich-moments, release a small standalone tool if that is declined, then share the results on Immich #5936 in a post written by a person.

## Open questions

- Do stacked stills stay off the timeline and still start new people?
- Immich's default is three similar faces. Is a third still for unrecognized people enough to suggest someone seen in a single video?
- Can people be told apart within one video without a face-recognition model? Position alone may fail with camera movement and cuts.
- Would immich-moments want the feature, and on what license terms?
- Does linking a manual face to the source video make it show on the person's page?
