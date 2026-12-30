"""The few Immich API calls KinFrames needs. Standard library only."""

from __future__ import annotations

import json
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

TESTED_MAJORS = (3, 4)
# The jobs a new still goes through before its faces are matched.
FACE_QUEUES = {"sidecar", "metadataExtraction", "thumbnailGeneration", "faceDetection", "facialRecognition"}


class ImmichError(RuntimeError):
    pass


class Immich:
    def __init__(self, url: str, key: str) -> None:
        self.url = url.rstrip("/") + "/api"
        self.key = key
        self.major = max(TESTED_MAJORS)  # corrected by check_version

    def _send(self, method: str, path: str, data: bytes | None, content_type: str) -> bytes:
        req = urllib.request.Request(self.url + path, data=data, method=method, headers={"x-api-key": self.key})
        if data is not None:
            req.add_header("Content-Type", content_type)
        try:
            with urllib.request.urlopen(req, timeout=120) as res:
                return res.read()
        except urllib.error.HTTPError as e:
            raise ImmichError(f"{method} {path}: {e.code} {e.read().decode(errors='replace')[:500]}") from e
        except OSError as e:  # refused, dropped or timed out
            raise ImmichError(f"{method} {path}: {e}") from e

    def call(self, method: str, path: str, body: Any = None, **params: Any) -> Any:
        if params:
            path += "?" + urllib.parse.urlencode(params)
        raw = self._send(method, path, None if body is None else json.dumps(body).encode(), "application/json")
        return json.loads(raw) if raw else None

    def check_version(self) -> str:
        v = self.call("GET", "/server/version")
        if v["major"] not in TESTED_MAJORS:
            tested = " and ".join(f"v{m}" for m in TESTED_MAJORS)
            raise ImmichError(
                f"KinFrames is tested on Immich {tested}; this server is v{v['major']}. Nothing was changed."
            )
        self.major = v["major"]
        return f"v{v['major']}.{v['minor']}.{v['patch']}"

    def upload(self, name: str, data: bytes, taken: str, metadata: dict[str, Any] | None = None) -> tuple[str, bool]:
        """Return the asset ID and whether this call created it."""
        fields = {"fileCreatedAt": taken, "fileModifiedAt": taken, "filename": name}
        if metadata:
            fields["metadata"] = json.dumps([{"key": "kinframes", "value": metadata}])
        mark = uuid.uuid4().hex
        parts = [
            f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()
        ]
        safe_name = name.replace("\\", "\\\\").replace('"', '\\"')
        head = f'--{mark}\r\nContent-Disposition: form-data; name="assetData"; filename="{safe_name}"\r\n'
        parts += [
            head.encode(),
            b"Content-Type: application/octet-stream\r\n\r\n",
            data,
            f"\r\n--{mark}--\r\n".encode(),
        ]
        res = json.loads(self._send("POST", "/assets", b"".join(parts), f"multipart/form-data; boundary={mark}"))
        return res["id"], res["status"] == "created"

    def download(self, asset: str, to: Path) -> None:
        """Stream to disk, because home videos can be larger than memory."""
        req = urllib.request.Request(f"{self.url}/assets/{asset}/original", headers={"x-api-key": self.key})
        try:
            with urllib.request.urlopen(req, timeout=120) as res, to.open("wb") as out:
                shutil.copyfileobj(res, out, 1 << 20)
                size = res.headers.get("Content-Length")
                if size and out.tell() != int(size):  # a dropped connection can look like a normal end
                    raise ImmichError(f"GET /assets/{asset}/original: got {out.tell()} of {size} bytes")
        except urllib.error.HTTPError as e:
            raise ImmichError(f"GET /assets/{asset}/original: {e.code}") from e
        except OSError as e:
            raise ImmichError(f"GET /assets/{asset}/original: {e}") from e

    def videos(self) -> list[dict[str, Any]]:
        """Every video in the timeline. Hidden, archived, locked and trashed videos are left out."""
        out: list[dict[str, Any]] = []
        page: str | None = "1"
        while page:
            body = {"type": "VIDEO", "visibility": "timeline", "withStacked": True, "page": int(page), "size": 250}
            res = self.call("POST", "/search/metadata", body)["assets"]
            out += res["items"]
            page = res.get("nextPage")
        return [v for v in out if not v["isTrashed"]]

    def named(self, name: str) -> list[str]:
        """IDs of photos with exactly this file name."""
        found = self.call("POST", "/search/metadata", {"originalFileName": name, "type": "IMAGE"})["assets"]["items"]
        return [a["id"] for a in found if a["originalFileName"] == name]

    def tagged(self, tag: str) -> bool:
        """Does any photo or video carry this tag?"""
        found = self.call("POST", "/search/metadata", {"tagIds": [tag], "withDeleted": True, "size": 1})
        return bool(found["assets"]["items"])

    def asset(self, asset: str) -> dict[str, Any] | None:
        try:
            return self.call("GET", f"/assets/{asset}")
        except ImmichError as e:
            if ": 400 " in str(e) or ": 404 " in str(e):
                return None
            raise

    def archive(self, asset: str) -> None:
        # Immich v4 changed this request from PUT to PATCH.
        self.call("PUT" if self.major < 4 else "PATCH", "/assets", {"ids": [asset], "visibility": "archive"})

    def faces(self, asset: str) -> list[dict[str, Any]]:
        return self.call("GET", "/faces", id=asset)

    def settle(self, quiet_s: float = 6, timeout_s: float = 1800) -> None:
        """Wait until Immich has had no face work for a while. Needs queue.read and an admin's API key."""
        end = time.monotonic() + timeout_s
        idle_since: float | None = None
        while time.monotonic() < end:
            stats = [q["statistics"] for q in self.call("GET", "/queues") if q["name"] in FACE_QUEUES]
            # v4 counts paused jobs as waiting; v3 counts them only as paused.
            busy = sum(
                s.get("active", 0) + s.get("waiting", 0) + s.get("delayed", 0) + s.get("paused", 0) for s in stats
            )
            now = time.monotonic()
            idle_since = None if busy else (idle_since or now)
            if idle_since and now - idle_since >= quiet_s:
                return
            time.sleep(1)
        raise ImmichError(
            "Immich is still looking for faces, or its jobs are paused. Nothing was changed; try again later."
        )
