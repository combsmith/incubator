"""KinFrames spike: give a stock Immich library clear stills of the people inside its videos."""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from immich import Immich, ImmichError
from people import METHODS, Box, Seen, choose, people

TAG = "KinFrames"
Scan = Callable[[Path], tuple[list[Seen], dict[float, bytes], float]]


class Ledger:
    """A local record of everything KinFrames added. Saved after every change, so a run can stop at any point."""

    def __init__(self, path: Path) -> None:
        path = path.resolve()
        if path.suffix != ".json":
            raise ValueError(f"ledger path must be a .json file: {path.name}")
        self.path = path
        self.data: dict[str, Any] = json.loads(path.read_text()) if path.exists() else {"tag": None, "videos": {}}

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        tmp.replace(self.path)

    @property
    def videos(self) -> dict[str, Any]:
        return self.data["videos"]


def still_time(video: dict[str, Any], seconds: float) -> datetime:
    """The moment of the frame, in the video's own time zone."""
    utc = datetime.fromisoformat(video["fileCreatedAt"].replace("Z", "+00:00"))
    local = datetime.fromisoformat(video["localDateTime"].replace("Z", "+00:00"))  # local clock time, labeled UTC
    return (utc + timedelta(seconds=seconds)).astimezone(timezone(local - utc))


def dated(jpeg: bytes, at: datetime) -> bytes:
    """Add the capture time and time zone as EXIF. Immich ignores the zone of an upload's own date fields."""
    zone = at.strftime("%z")
    values = [
        (0x9003, at.strftime("%Y:%m:%d %H:%M:%S")),  # DateTimeOriginal
        (0x9011, f"{zone[:3]}:{zone[3:5]}"),  # OffsetTimeOriginal
        (0x9291, f"{at.microsecond // 1000:03d}"),  # SubSecTimeOriginal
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


def _put(api: Immich, ledger: Ledger, video: dict[str, Any], times: list[float], jpegs: dict[float, bytes]) -> None:
    """Upload stills, stack them under the video and tag them. Safe to repeat."""
    vid = video["id"]
    entry = ledger.videos[vid]
    fresh = [t for t in times if str(t) not in entry["stills"]]
    for t in fresh:
        at = still_time(video, t)
        name = f"kinframes-{vid[:8]}-{t:09.3f}s.jpg"
        # After an interruption Immich answers "duplicate" with the ID of the still it already has.
        asset, _ = api.upload(
            name, dated(jpegs[t], at), at.isoformat(timespec="milliseconds"), {"video": vid, "seconds": t}
        )
        entry["stills"][str(t)] = asset
        ledger.save()
    ids = live(entry)
    if not ids:
        return
    if fresh or not entry["stack"]:
        # Stacking the cover of an existing stack again merges the two and keeps the video as the cover.
        entry["stack"] = api.call("POST", "/stacks", {"assetIds": [vid, *ids]})["id"]
        ledger.save()
    if not ledger.data["tag"]:
        before = {t["id"] for t in api.call("GET", "/tags")}
        ledger.data["tag"] = api.call("PUT", "/tags", {"tags": [TAG]})[0]["id"]
        ledger.data["made_tag"] = ledger.data["tag"] not in before
        ledger.save()
    api.call("PUT", f"/tags/{ledger.data['tag']}/assets", {"ids": ids})


def live(entry: dict[str, Any]) -> list[str]:
    """Stills that are still in Immich. A still that was dropped keeps its time in the ledger with no asset."""
    return [a for a in entry["stills"].values() if a]


def _scan(api: Immich, video: dict[str, Any], scan: Scan) -> tuple[list[Seen], dict[float, bytes], float]:
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / ("video" + Path(video["originalFileName"]).suffix)
        api.download(video["id"], local)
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
        if (only and vid not in only) or (entry and entry["done"]):
            continue
        full = api.asset(vid)  # search results leave the stack out
        if full is None:
            continue
        if full["stack"] and not (entry and (entry["stack"] or entry["stills"])):
            log.append(f"{name}: skipped, already in a stack")
            continue
        seen, jpegs, fps = _scan(api, video, scan)
        found = people(seen, method)
        times = choose(found, per_person, min_score)
        log.append(f"{name}: {len(seen)} faces, {len(found)} people, {len(times)} stills, {fps:.2f} frames/s")
        if dry:
            continue
        entry = ledger.videos.setdefault(
            vid, {"name": name, "stills": {}, "stack": None, "links": [], "done": False, "second": False}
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
        jpegs: dict[float, bytes] = {}
        if live(entry):
            seen, jpegs, _ = _scan(api, video, scan)
            for person in people(seen, method):
                mine = [(entry["stills"][str(s.t)], s.box) for s in person.seen if entry["stills"].get(str(s.t))]
                if mine and not any(_matched(api, a, b) for a, b in mine):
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
                api.call("PATCH", "/assets", {"ids": [asset], "visibility": "archive"})
                archived += 1
    return [f"dropped {dropped} stills with no usable face, archived {archived} with everyone named"]


def link(api: Immich, ledger: Ledger) -> list[str]:
    """Put each person Immich recognized in a still on the source video too."""
    log: list[str] = []
    for vid, entry in ledger.videos.items():
        if not live(entry) or api.asset(vid) is None:
            continue
        before = api.faces(vid)
        on_video = {f["person"]["id"] for f in before if f["person"]}
        for still in live(entry):
            for face in api.faces(still):
                who = face["person"]
                if not who or who["id"] in on_video:
                    continue
                x, y = max(0, face["boundingBoxX1"]), max(0, face["boundingBoxY1"])
                x2, y2 = min(face["imageWidth"], face["boundingBoxX2"]), min(face["imageHeight"], face["boundingBoxY2"])
                body = {"assetId": vid, "personId": who["id"], "x": x, "y": y}
                body |= {"width": max(1, x2 - x), "height": max(1, y2 - y)}
                body |= {"imageWidth": face["imageWidth"], "imageHeight": face["imageHeight"]}
                api.call("POST", "/faces", body)
                known = {f["id"] for f in before}
                before = api.faces(vid)
                entry["links"] += [f["id"] for f in before if f["id"] not in known]
                ledger.save()
                on_video.add(who["id"])
                log.append(f"{entry['name']}: linked {who['name'] or 'an unnamed person'}")
    return log


def orphans(api: Immich, ledger: Ledger) -> list[str]:
    return [vid for vid, e in ledger.videos.items() if live(e) and ((a := api.asset(vid)) is None or a["isTrashed"])]


def remove(api: Immich, ledger: Ledger, only: list[str] | None = None) -> int:
    """Delete everything in the ledger, and nothing else."""
    gone = 0
    for vid in list(ledger.videos) if only is None else only:
        entry = ledger.videos[vid]
        current = {f["id"] for f in api.faces(vid)} if api.asset(vid) else set()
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
        del ledger.videos[vid]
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
    args = ap.parse_args(argv)
    try:
        api = Immich(os.environ["IMMICH_URL"], os.environ["IMMICH_API_KEY"])
    except KeyError as e:
        print(f"Set {e.args[0]} first.", file=sys.stderr)
        return 2
    ledger = Ledger(args.ledger)
    try:
        api.check_version()
        if args.command in ("add", "second-pass"):
            from vision import Scanner

            scanner = Scanner(args.models, min_face_px=args.min_face_px)

            def scan(p: Path) -> tuple[list[Seen], dict[float, bytes], float]:
                return scanner.scan(p, args.fps, args.max_frames)

            if args.command == "add":
                lines = add(api, ledger, scan, args.per_person, args.method, args.min_score, args.dry_run)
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
    except ImmichError as e:
        print(e, file=sys.stderr)
        return 1
    print("\n".join(lines) or "nothing to do")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
