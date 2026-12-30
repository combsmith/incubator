"""KinFrames spike: give a stock Immich library clear stills of the people inside its videos."""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import tempfile
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from immich import Immich, ImmichError
from people import METHODS, Box, ScanError, Seen, choose, people

TAG = "KinFrames"
Scan = Callable[[Path], tuple[list[Seen], Mapping[float, bytes], float]]


class Ledger:
    """A local record of everything KinFrames added. Saved after every change, so a run can stop at any point."""

    def __init__(self, path: Path) -> None:
        path = path.resolve()
        if path.suffix != ".json":
            raise ValueError(f"ledger path must be a .json file: {path.name}")
        self.path = path
        # The ID goes into every still, so two ledgers never share one.
        new: dict[str, Any] = {"id": uuid.uuid4().hex, "tag": None, "videos": {}}
        self.data: dict[str, Any] = json.loads(path.read_text()) if path.exists() else new
        if "id" not in self.data:
            raise ValueError(
                f"{path.name} was made by the first KinFrames version. Use that version to remove its stills."
            )

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        tmp.replace(self.path)

    def mark(self, video: str) -> str:
        """An ID for this ledger's stills of one video."""
        return uuid.uuid5(uuid.UUID(self.data["id"]), video).hex

    @property
    def videos(self) -> dict[str, Any]:
        return self.data["videos"]


def still_time(video: dict[str, Any], seconds: float) -> datetime:
    """The moment of the frame, in the video's own time zone."""
    utc = datetime.fromisoformat(video["fileCreatedAt"].replace("Z", "+00:00"))
    local = datetime.fromisoformat(video["localDateTime"].replace("Z", "+00:00"))  # local clock time, labeled UTC
    return (utc + timedelta(seconds=seconds)).astimezone(timezone(local - utc))


def dated(jpeg: bytes, at: datetime, mark: str) -> bytes:
    """Add the capture time, time zone and `Ledger.mark` as EXIF.

    Immich ignores the zone of an upload's own date fields. The mark makes each still unique to its ledger and video, so
    when Immich answers "duplicate", that file is this ledger's still of this video and never someone else's photo.
    """
    zone = at.strftime("%z")
    values = [
        (0x9003, at.strftime("%Y:%m:%d %H:%M:%S")),  # DateTimeOriginal
        (0x9011, f"{zone[:3]}:{zone[3:5]}"),  # OffsetTimeOriginal
        (0x9291, f"{at.microsecond // 1000:03d}"),  # SubSecTimeOriginal
        (0xA420, mark),  # ImageUniqueID
    ]
    entries, extra = b"", b""
    start = 26 + 2 + 12 * len(values) + 4
    for tag, text in values:
        raw = text.encode() + b"\0"
        if len(raw) <= 4:
            entries += struct.pack(">HHI4s", tag, 2, len(raw), raw)
        else:
            entries += struct.pack(">HHII", tag, 2, len(raw), start + len(extra))
            extra += raw + b"\0" * (len(raw) % 2)
    tiff = b"MM\0*" + struct.pack(">IHHHIII", 8, 1, 0x8769, 4, 1, 26, 0)
    tiff += struct.pack(">H", len(values)) + entries + b"\0" * 4 + extra
    body = b"Exif\0\0" + tiff
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(body) + 2) + body + jpeg[2:]


def _forget_missing_tag(api: Immich, ledger: Ledger) -> None:
    """Drop a recorded tag that no longer exists, whether the user deleted it or a stopped run did."""
    if ledger.data["tag"] and all(t["id"] != ledger.data["tag"] for t in api.call("GET", "/tags")):
        ledger.data["tag"] = None
        ledger.save()


def _recover_uploads(api: Immich, ledger: Ledger, vid: str) -> None:
    """Record uploads that finished although their reply was lost. The rest stay listed, in case they turn up later."""
    entry = ledger.videos[vid]
    uploading = entry["uploading"]
    for t, name in list(uploading):
        if found := api.named(name):
            entry["stills"][t] = found[0]
            entry["stacked"] = False
            uploading.remove([t, name])
            ledger.save()


def _put(api: Immich, ledger: Ledger, video: dict[str, Any], times: list[float], jpegs: Mapping[float, bytes]) -> None:
    """Upload stills, stack them under the video and tag them. Safe to repeat."""
    vid = video["id"]
    entry = ledger.videos[vid]
    _recover_uploads(api, ledger, vid)
    fresh = [t for t in times if str(t) not in entry["stills"]]
    if fresh:
        entry["stacked"] = False  # stays false until these are stacked and tagged, so a retry finishes the job
        ledger.save()
    mark = ledger.mark(vid)
    for t in fresh:
        at = still_time(video, t)
        pending = [str(t), f"kinframes-{mark}-{t:09.3f}s.jpg"]
        if pending not in entry["uploading"]:
            entry["uploading"].append(pending)
            entry.pop("removed", None)
            ledger.save()
        # After an interruption Immich answers "duplicate" with the ID of the still it already has.
        asset, _ = api.upload(
            pending[1], dated(jpegs[t], at, mark), at.isoformat(timespec="milliseconds"), {"video": vid, "seconds": t}
        )
        entry["stills"][str(t)] = asset
        entry["uploading"].remove(pending)
        ledger.save()
    ids = live(entry)
    if not ids:
        return
    if not entry["stacked"]:
        # Stacking the cover of an existing stack again merges the two and keeps the video as the cover.
        entry["stack"] = api.call("POST", "/stacks", {"assetIds": [vid, *ids]})["id"]
        ledger.save()
    _forget_missing_tag(api, ledger)
    if not ledger.data["tag"]:
        if "tags_before" not in ledger.data:  # kept across a retry, so a tag made just before a crash is still ours
            ledger.data["tags_before"] = [t["id"] for t in api.call("GET", "/tags")]
            ledger.save()
        ledger.data["tag"] = api.call("PUT", "/tags", {"tags": [TAG]})[0]["id"]
        ledger.data["made_tag"] = ledger.data["tag"] not in ledger.data.pop("tags_before")
        ledger.save()
    api.call("PUT", f"/tags/{ledger.data['tag']}/assets", {"ids": ids})
    entry["stacked"] = True
    ledger.save()


def live(entry: dict[str, Any]) -> list[str]:
    """Stills that are still in Immich. A still that was dropped keeps its time in the ledger with no asset."""
    return [a for a in entry["stills"].values() if a]


def _scan(api: Immich, video: dict[str, Any], scan: Scan) -> tuple[list[Seen], Mapping[float, bytes], float]:
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / ("video" + Path(video["originalFileName"]).suffix)
        try:
            api.download(video["id"], local)
        except ImmichError as e:
            raise ScanError(str(e)) from e
        return scan(local)


def add(
    api: Immich,
    ledger: Ledger,
    scan: Scan,
    per_person: int,
    method: str,
    min_score: float,
    dry: bool,
    only: set[str] | None = None,
) -> list[str]:
    """First pass: a few stills of each person in each new video."""
    log: list[str] = []
    for video in api.videos():
        vid, name = video["id"], video["originalFileName"]
        entry = ledger.videos.get(vid)
        if only and vid not in only:
            continue
        if entry and entry["done"]:
            # An upload may have turned up since, or an earlier run may have stopped before stacking and tagging.
            if (entry["uploading"] or (live(entry) and not entry["stacked"])) and not dry:
                _put(api, ledger, video, [], {})
            continue
        full = api.asset(vid)  # search results leave the stack out
        if full is None:
            continue
        if full["stack"] and not (entry and (entry["stack"] or entry["stills"])):
            log.append(f"{name}: skipped, already in a stack")
            continue
        try:
            seen, jpegs, fps = _scan(api, video, scan)
        except ScanError as e:  # not marked done, so the next run tries it again
            log.append(f"{name}: skipped, could not be read: {e}")
            continue
        found = people(seen, method, fps)
        times = choose(found, per_person, min_score)
        log.append(f"{name}: {len(seen)} faces, {len(found)} people, {len(times)} stills, {fps:.2f} frames/s")
        if dry:
            continue
        entry = ledger.videos.setdefault(
            vid,
            {
                "name": name,
                "stills": {},
                "uploading": [],
                "stack": None,
                "links": [],
                "stacked": False,
                "done": False,
                "second": False,
            },
        )
        _put(api, ledger, video, times, jpegs)
        entry["done"] = True
        ledger.save()
    return log


def _matched(api: Immich, asset: str, box: Box) -> bool:
    """Did Immich give the face at this spot to a person?"""
    size = api.asset(asset)
    if size is None:
        return False
    x, y = (box[0] + box[2] / 2) / size["width"], (box[1] + box[3] / 2) / size["height"]
    return any(
        f["person"]
        and f["boundingBoxX1"] <= x * f["imageWidth"] <= f["boundingBoxX2"]
        and f["boundingBoxY1"] <= y * f["imageHeight"] <= f["boundingBoxY2"]
        for f in api.faces(asset)
    )


def second_pass(api: Immich, ledger: Ledger, scan: Scan, per_person: int, method: str, min_score: float) -> list[str]:
    """After Immich has matched the first stills, add one more for each person it could not match.

    Three similar stills are enough to start a new person, so sending them all at once can split a known person in two.
    """
    log: list[str] = []
    for video in api.videos():
        entry = ledger.videos.get(video["id"])
        if not entry or not entry["done"] or entry["second"]:
            continue
        times: list[float] = []
        jpegs: Mapping[float, bytes] = {}
        if not entry["stacked"] or entry["uploading"]:
            _put(api, ledger, video, [], {})
        if entry["stills"]:
            try:
                seen, jpegs, fps = _scan(api, video, scan)
            except ScanError as e:
                log.append(f"{entry['name']}: skipped, could not be read: {e}")
                continue
            for person in people(seen, method, fps):
                mine = [(entry["stills"][str(s.t)], s.box) for s in person.seen if str(s.t) in entry["stills"]]
                if mine and not any(a and _matched(api, a, b) for a, b in mine):  # a dropped still matched nobody
                    times += [t for t in choose([person], per_person + 1, min_score) if str(t) not in entry["stills"]][
                        :1
                    ]
        if times:
            _put(api, ledger, video, sorted(set(times)), jpegs)
            log.append(f"{entry['name']}: {len(set(times))} more")
        entry["second"] = True
        ledger.save()
    return log


def tidy(api: Immich, ledger: Ledger) -> list[str]:
    """Delete stills Immich found no face in, and archive those where everyone is named.

    Memories shows stacked photos too. Archived stills stay matched to their person but leave Memories.
    """
    dropped = archived = 0
    for entry in ledger.videos.values():
        for t, asset in list(entry["stills"].items()):
            if not asset or api.asset(asset) is None:
                continue
            faces = api.faces(asset)
            if not faces:
                api.call("DELETE", "/assets", {"ids": [asset], "force": True})
                entry["stills"][t] = None
                ledger.save()
                dropped += 1
            elif all(f["person"] and f["person"]["name"] for f in faces):
                api.archive(asset)
                archived += 1
    return [f"dropped {dropped} stills with no usable face, archived {archived} with everyone named"]


def _record_link(api: Immich, ledger: Ledger, vid: str) -> None:
    """Record the face made by the last link request, including one from a run that stopped before recording it."""
    entry = ledger.videos[vid]
    if entry.get("linking"):
        person, known = entry["linking"]
        entry["links"] += [
            f["id"] for f in api.faces(vid) if f["id"] not in known and f["person"] and f["person"]["id"] == person
        ]
        entry["linking"] = None
        ledger.save()


def link(api: Immich, ledger: Ledger) -> list[str]:
    """Put each person Immich recognized in a still on the source video too."""
    log: list[str] = []
    for vid, entry in ledger.videos.items():
        if not live(entry) or (source := api.asset(vid)) is None:
            continue
        _record_link(api, ledger, vid)
        filmed = (source.get("localDateTime") or "")[:10]
        on_video = {f["person"]["id"] for f in api.faces(vid) if f["person"]}
        for still in live(entry):
            for face in api.faces(still):
                who = face["person"]
                if not who or who["id"] in on_video:
                    continue
                birth_date = who.get("birthDate")
                if filmed and birth_date and birth_date > filmed:
                    born_name = who.get("name") or "an unnamed person"
                    log.append(
                        f"{entry['name']}: not linked to {born_name}, who was born later (still {still}). Check the still."
                    )
                    on_video.add(who["id"])
                    continue
                x, y = max(0, face["boundingBoxX1"]), max(0, face["boundingBoxY1"])
                x2, y2 = min(face["imageWidth"], face["boundingBoxX2"]), min(face["imageHeight"], face["boundingBoxY2"])
                body = {"assetId": vid, "personId": who["id"], "x": x, "y": y}
                body |= {"width": max(1, x2 - x), "height": max(1, y2 - y)}
                body |= {"imageWidth": face["imageWidth"], "imageHeight": face["imageHeight"]}
                entry["linking"] = [who["id"], [f["id"] for f in api.faces(vid)]]
                ledger.save()
                api.call("POST", "/faces", body)
                _record_link(api, ledger, vid)
                on_video.add(who["id"])
                log.append(f"{entry['name']}: linked {who['name'] or 'an unnamed person'}")
    return log


def orphans(api: Immich, ledger: Ledger) -> list[str]:
    return [vid for vid, e in ledger.videos.items() if live(e) and ((a := api.asset(vid)) is None or a["isTrashed"])]


def remove(api: Immich, ledger: Ledger, only: list[str] | None = None) -> int:
    """Delete everything in the ledger, and nothing else."""
    gone = 0
    _forget_missing_tag(api, ledger)
    for vid in list(ledger.videos) if only is None else only:
        entry = ledger.videos[vid]
        _recover_uploads(api, ledger, vid)
        current: set[str] = set()
        if api.asset(vid):
            _record_link(api, ledger, vid)
            current = {f["id"] for f in api.faces(vid)}
        for face in entry["links"]:
            if face in current:
                api.call("DELETE", f"/faces/{face}", {"force": True})
        if entry["stack"]:
            try:
                api.call("DELETE", f"/stacks/{entry['stack']}")
            except ImmichError as e:
                if ": 400 " not in str(e) and ": 404 " not in str(e):
                    raise
        ids = [a for a in live(entry) if api.asset(a)]
        if ids:
            if ledger.data["tag"]:  # Immich v4.0.1 answers 500 if a tag is deleted while its photos are being deleted
                api.call("DELETE", f"/tags/{ledger.data['tag']}/assets", {"ids": ids})
            api.call("DELETE", "/assets", {"ids": ids, "force": True})
            gone += len(ids)
        if entry["uploading"] and not entry.get("removed"):  # it may still turn up, so look once more next time
            entry.update(stills={}, stack=None, links=[], stacked=False, done=False, second=False, removed=True)
        else:
            del ledger.videos[vid]
        ledger.save()
    if not ledger.data["tag"] and "tags_before" in ledger.data:  # a tag that was made without being recorded
        before = ledger.data.pop("tags_before")
        ledger.data["tag"] = next(
            (t["id"] for t in api.call("GET", "/tags") if t["value"] == TAG and t["id"] not in before), None
        )
        # A new tag is ours only if nothing uses it. One that is in use was made by someone else after the failed request.
        ledger.data["made_tag"] = ledger.data["tag"] is not None and not api.tagged(ledger.data["tag"])
        ledger.save()
    if ledger.data["tag"] and not ledger.videos:
        if ledger.data["made_tag"]:
            api.call("DELETE", f"/tags/{ledger.data['tag']}")
        ledger.data["tag"] = None
        ledger.save()
    return gone


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["add", "second-pass", "link", "tidy", "orphans", "remove"])
    ap.add_argument("--ledger", type=Path, default=Path("kinframes-ledger.json"))
    ap.add_argument("--models", type=Path, default=Path("models"))
    ap.add_argument("--per-person", type=int, default=2)
    ap.add_argument("--method", choices=METHODS, default="sface")
    ap.add_argument("--fps", type=float, default=2)
    ap.add_argument("--max-frames", type=int, default=3000)
    ap.add_argument("--min-score", type=float, default=0.8, help="lowest detector confidence for a still")
    ap.add_argument("--min-face-px", type=float, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", nargs="+", metavar="ID", help="with add: just these videos")
    ap.add_argument("--no-wait", action="store_true", help="don't wait for Immich to finish looking for faces")
    args = ap.parse_args(argv)
    if args.dry_run and args.command != "add":
        ap.error("--dry-run only works with add")
    if args.only and args.command != "add":
        ap.error("--only only works with add")
    only = set(args.only) if args.only else None
    try:
        api = Immich(os.environ["IMMICH_URL"], os.environ["IMMICH_API_KEY"])
    except KeyError as e:
        print(f"Set {e.args[0]} first.", file=sys.stderr)
        return 2
    try:
        ledger = Ledger(args.ledger)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    try:
        api.check_version()
        if args.command in ("second-pass", "link", "tidy") and not args.no_wait:
            api.settle()  # all three act on what Immich found, and tidy deletes stills with no face
        if args.command in ("add", "second-pass"):
            from vision import Scanner

            scanner = Scanner(args.models, min_score=min(0.7, args.min_score), min_face_px=args.min_face_px)

            def scan(p: Path) -> tuple[list[Seen], Mapping[float, bytes], float]:
                return scanner.scan(p, args.fps, args.max_frames)

            if args.command == "add":
                lines = add(api, ledger, scan, args.per_person, args.method, args.min_score, args.dry_run, only)
            else:
                lines = second_pass(api, ledger, scan, args.per_person, args.method, args.min_score)
        elif args.command == "link":
            lines = link(api, ledger)
        elif args.command == "tidy":
            lines = tidy(api, ledger)
        elif args.command == "orphans":
            lines = [f"{ledger.videos[v]['name']}: source video is gone" for v in orphans(api, ledger)]
        else:
            lines = [f"removed {remove(api, ledger)} stills"]
            if ledger.videos:
                lines.append("Some uploads never got an answer. Run remove again in a few minutes to finish.")
    except ImmichError as e:
        print(e, file=sys.stderr)
        return 1
    print("\n".join(lines) or "nothing to do")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
