# KinFrames spike

A throwaway spike for the riskiest assumption in the [decision brief](../../ideas/kin-frames/brief.md):
**can stills taken from a video make stock Immich recognize the people in it, without cluttering the library?**

## Result

**Yes, with two caveats.** Tested on a throwaway Immich v4.0.1 server with 12 real home videos (19 minutes) and 1,265
photos of 58 named people. Stacked stills stay off the timeline and can start new people. The caveats are Memories
and duplicate people, both below.

| Metric from the PRD | Target | Result |
|---|---|---|
| Stills visible in the main timeline | 0 | 0 |
| Videos with at least 1 person linkable | at least 6 of 12 | 6 of 12 |
| Matches confirmed correct by a person | at least 95% | 100%: the owner confirmed all 6 named matches, across 5 videos. Unnamed people were not reviewed |
| Extra items in Duplicates | at most 1 per video | 0 |
| State after removal equals the starting state | 100% | 100% in every full run on the main account, apart from one change made by Immich's nightly job (below) |

Of the 6 videos that gained nobody, Immich's own detector accepted no still in 3 (hands, foliage, partly hidden
faces). In the other 3 it found faces but matched nobody.

### Old home movies

A second test used 41 videos the owner dates to about 1980, 3.5 hours in all. 40 are scanned film reels, 640 × 480 at 17 frames
a second. None had a named person in Immich before. The test server also had 1,200 photos from before 1995 with named people.

| Measure | Result |
|---|---|
| Videos that gained at least 1 person | 34 of 41 |
| Videos matched to someone already named | 11 of 41, 3 people. The owner confirmed all 16 matches |
| Unnamed people found in 2 or more videos | 23. One appears in 23 videos. The owner recognized the 14 most frequent as family |
| Stills on the timeline | 0 |
| Stills kept after `tidy` | 631, about 15 per video |
| Removal | Exact |
| Time to scan | about 6 minutes, on the CPU |

No settings were changed for this test. An earlier run, before tracks were split at cuts, gave 33 and 12. Results shift a
little between runs. **The cost is volume:** about 60 new unnamed people joined the People page, many of them seen
in only one video.

### First use on a real library

The same 41 videos were then added to the owner's own library: Immich v3.4.3, about 173,000 photos and videos.

| Measure | Result |
|---|---|
| Videos that gained at least 1 person | 34 of 41 |
| Matches to someone already named | 25 across 15 videos. **2 were wrong:** toddlers in the film matched to a boy born decades later. The owner has not reviewed the other 23 yet |
| Unnamed people found | 88, but the library gained only 3 new people. Nearly all the others were already there, unnamed, from old photos |
| Timeline and Duplicates | Unchanged |
| Stills kept | 630 |
| Time | About 8 minutes, most of it waiting for Immich |

In a library that already has old photos, the volume problem seen on the test server mostly goes away. Naming one person then
labels both their photos and their videos. `link` now skips anyone whose birth date in Immich is after the video's date and reports the
still to check, but it can only do that for people who have a birth date set.

### How many stills per person?

| Stills per person | Stills uploaded | Videos with a person, empty library | Videos with a person, library with named people |
|---|---|---|---|
| 1 | 30 | 1 | 3 |
| 2 | 50 | 2 | 5 |
| 3 | 68 | 5 | 6 |
| **2, then a third only for the unmatched** | 59, of which 39 kept | not tested | **6** |

**Use two passes.** Three similar stills are enough for Immich to start a new person. Uploaded together, they split a
known person into a duplicate in 2 of 3 runs of one test. Two stills matched the right person in both runs.

### Telling people apart within a video

| Method | Stills it would upload for the 12 videos, at 2 per person |
|---|---|
| Position only | 724 |
| Position and clothing color | 178 |
| Position and SFace recognition | **80** |

Counted before the confidence filter was added. Position alone isn't usable.

### What else we learned

- **Memories shows stacked photos.** Three stills appeared in an "on this day" memory next to their video. `tidy` archives
  a still once everyone in it is named, which takes it out of Memories and keeps the match. Archived stills do appear in
  Archive, and stills of unnamed people stay in Memories.
- **Search shows stills too**, at least through the metadata search API.
- **Detector confidence predicts what Immich accepts** better than face size or sharpness. Immich accepted about 87% of
  faces YuNet scored 0.85 or higher, and about 15% of those below 0.80.
- **Hard to recognize:** one child in a helmet was usually split into unnamed people and
  once matched to a named one. Which happens can change from run to run, because it depends on the order Immich works in.
- **Two accounts:** matching works across accounts in the same Immich v4 cluster group. The second account sees the name
  only after the first shares that person.
- **Speed:** about 25 times real time on an Apple M6, without a GPU.
- **Immich v4.0.1 bug:** deleting a tag while its photos are being deleted returns a 500, although the tag is deleted.
  KinFrames untags first.
- **Immich's nightly job matches waiting faces by itself.** During one run it named a face it had already found on a video.
  KinFrames didn't make that change, so `remove` doesn't undo it.
- After removal, Immich keeps empty person records until its nightly cleanup. It doesn't show them.

### Not tested

- **Interlaced tape.** None of the 53 videos is interlaced, so deinterlacing has never run on real tape. The old home movies are film scans.
- HDR phone video is not tone-mapped, so those stills look washed out.
- The confidence threshold was tuned on the same 12 videos it was measured on. The old home movies are a
  separate check, but both sets come from one family.
- Large libraries, and Immich versions other than v4.0.1 and v3.4.3. The v3.4.3 test was smaller: 4 of the old home movies, all steps from
  `add` to `remove`, with the timeline unchanged and an exact removal.

## Try it

**Use a test server, not your real library.** You need Python 3.12 or newer, `ffmpeg`, and an Immich v3 or v4 API key with these permissions:
`asset.read`, `asset.download`, `asset.upload`, `asset.update`, `asset.delete`, `stack.create`, `stack.read`, `stack.delete`,
`tag.create`, `tag.read`, `tag.asset`, `tag.delete`, `face.create`, `face.read`, `face.delete`, `person.read`, `queue.read`.
`queue.read` lets KinFrames wait until Immich has finished looking for faces, and Immich allows it only for an admin. Without
it, wait yourself and add `--no-wait` to `second-pass`, `link` and `tidy`. **`tidy` deletes stills with no detected face, so
running it too early deletes good ones.**

Put these two files from [OpenCV Zoo](https://github.com/opencv/opencv_zoo) in `models/`:
`face_detection_yunet_2023mar.onnx` (MIT) and `face_recognition_sface_2021dec.onnx` (Apache-2.0). SFace's license covers
the model file; check the terms of its training data before any release.

```bash
pip install -r requirements.txt
export IMMICH_URL=http://localhost:2283 IMMICH_API_KEY=...
python3 kinframes.py add --dry-run   # report only
python3 kinframes.py add             # or: add --only ID ID ..., to start with a few videos
python3 kinframes.py second-pass     # a third still for people Immich didn't match
python3 kinframes.py link            # put recognized people on the source video
python3 kinframes.py tidy            # drop unusable stills, archive fully named ones
python3 kinframes.py remove          # undo everything
```

A video that can't be downloaded or read is reported and skipped, and the next run tries it again.

`kinframes-ledger.json` records everything that was added. **Keep it:** `remove` needs it.
Nothing leaves your computer except requests to your own Immich server.
