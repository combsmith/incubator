import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from immich import Immich, ImmichError


class Handler(BaseHTTPRequestHandler):
    major = 4
    busy: str = ""
    got: list = []

    def _reply(self, body, code=200):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        if self.path == "/api/assets/cut/original":  # the connection drops partway
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"part")
            return None
        path = self.path.removeprefix("/api")
        idle = {"active": 0, "waiting": 0, "delayed": 0, "paused": 0}
        busy = {**idle, Handler.busy or "active": 1}
        known = {
            "/server/version": {"major": Handler.major, "minor": 0, "patch": 1},
            "/faces?id=a": [{"id": "f"}],
            "/queues": [
                {"name": "faceDetection", "statistics": busy if Handler.busy else idle},
                {"name": "videoConversion", "statistics": busy},
            ],
            "/assets/a": {"id": "a"},
            "/assets/a/original": "bytes",
        }
        self._reply(known[path]) if path in known else self._reply({"message": "no"}, 500 if "boom" in path else 400)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        Handler.got.append((self.path, self.headers["x-api-key"], raw))
        if self.path.endswith("/assets"):
            return self._reply({"id": "new", "status": "created"})
        if "originalFileName" in json.loads(raw):
            items = [{"id": "x", "originalFileName": "a.jpg"}, {"id": "y", "originalFileName": "aa.jpg"}]
            return self._reply({"assets": {"items": items}})
        page = json.loads(raw)["page"]
        item = {"id": f"v{page}", "isTrashed": page == 2}
        self._reply({"assets": {"items": [item], "nextPage": "2" if page == 1 else None}})

    def log_message(self, *_):
        pass


@pytest.fixture
def api():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.major = 4
    Handler.busy = ""
    Handler.got = []
    yield Immich(f"http://127.0.0.1:{server.server_port}/", "key")
    server.shutdown()


def test_version(api):
    assert api.check_version() == "v4.0.1"
    Handler.major = 3
    assert api.check_version() == "v3.0.1"
    Handler.major = 5
    with pytest.raises(ImmichError, match="Nothing was changed"):
        api.check_version()


@pytest.mark.parametrize(("major", "method"), [(3, "PUT"), (4, "PATCH")])
def test_archive_uses_the_request_of_each_version(api, monkeypatch, major, method):
    Handler.major = major
    api.check_version()
    calls = []
    monkeypatch.setattr(api, "call", lambda *a: calls.append(a))
    api.archive("a")
    assert calls == [(method, "/assets", {"ids": ["a"], "visibility": "archive"})]


def test_upload_sends_the_file_and_fields(api):
    assert api.upload("a.jpg", b"JPEG", "2020-01-01T00:00:00Z", {"video": "v"}) == ("new", True)
    path, key, raw = Handler.got[0]
    assert path == "/api/assets" and key == "key"
    assert b'filename="a.jpg"' in raw and b"\r\n\r\nJPEG\r\n" in raw and b"kinframes" in raw


def test_videos_follows_pages_and_skips_trash(api):
    assert [v["id"] for v in api.videos()] == ["v1"]


def test_reads(api, tmp_path):
    assert api.asset("a") == {"id": "a"}
    assert api.asset("gone") is None
    with pytest.raises(ImmichError):
        api.asset("boom")
    assert api.faces("a") == [{"id": "f"}]
    api.download("a", tmp_path / "f")
    assert (tmp_path / "f").read_bytes() == b'"bytes"'


def test_a_cut_off_download_is_an_error(api, tmp_path):
    with pytest.raises(ImmichError, match="got 4 of 100 bytes"):
        api.download("cut", tmp_path / "f")


def test_settle_waits_for_face_work_only(api):
    api.settle(quiet_s=0)
    for state in ("active", "waiting", "delayed", "paused"):
        Handler.busy = state
        with pytest.raises(ImmichError, match="still looking for faces"):
            api.settle(quiet_s=0, timeout_s=0.1)


def test_named_needs_an_exact_match(api):
    assert api.named("a.jpg") == ["x"]


def test_no_server(tmp_path):
    down = Immich("http://127.0.0.1:1", "key")
    with pytest.raises(ImmichError):
        down.check_version()
    with pytest.raises(ImmichError):
        down.download("a", tmp_path / "f")
