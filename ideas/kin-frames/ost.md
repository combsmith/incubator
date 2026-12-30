---
artifact: ost
status: final
---

# Opportunity–Solution Tree — KinFrames

- **Slug:** `kin-frames`
- **Last updated:** 2026-12-30

```mermaid
flowchart TD
    O["🎯 Outcome: share of face-bearing videos with at least 1 person linkable in stock Immich (baseline 0/12, target 6/12 or more)"]

    O --> OPP1["Opportunity: relatives who appear only in video never reach People"]
    O --> OPP2["Opportunity: named people's video history is incomplete"]
    O --> OPP3["Opportunity: users won't replace their Immich server to get this"]

    OPP1 --> S1["Solution: timeline stills stacked under the video, with the video's capture date, up to 3 per unknown person"]
    OPP2 --> S2["Solution: once Immich assigns a still, add that person to the source video via the public API"]
    OPP3 --> S3["Solution: ship as a feature of immich-moments, or else a small open-source tool"]
    OPP3 --> S4["Solution: contribute to the fork, or a human-written upstream PR"]

    S1 --> A1["Assumption test: 1-evening Phase 0 on stock v4.0.1 with 10 videos: stacked stills are hidden from the timeline, seed People, and remove cleanly by tag"]
    S1 --> A5["Assumption test: compare 1, 2 and 3 stills per unknown face; count what Immich suggests"]
    S2 --> A2["Assumption test: 10-minute check that a manual face on the video makes it show on the person's page"]
    S3 --> A3["Assumption test: send Phase 0 numbers to the immich-moments author; count testers using real family video"]
    S4 --> A4["Assumption test: fallback if A1 fails; ask fork maintainers about the gap"]
```

## Notes
- **Outcome** is the enhancement's recall metric. The guard-rails are precision (target 95% or more of matches to named people and newly created people confirmed correct by a person), 0 stills visible in the timeline, and 100% clean removal, including people linked to source videos. Picking recall as the headline outcome is my choice [ASSUMPTION]. The owner said that success can come by any delivery route.
- Opportunities 1 and 2 are the owner's two jobs, given equal weight. Opportunity 3 is the adoption problem behind the 0–1 star add-ons.
- A1 is the riskiest-assumption test from brief §6 row 1. If stacked stills can't stay hidden and still start a person, the stock-Immich path loses its advantage and S4 becomes the route.
- The review step for unknown faces was dropped by the owner, since Immich's People page does that job. It is not in the tree.
