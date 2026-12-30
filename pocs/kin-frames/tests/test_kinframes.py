import json
import sys
from types import SimpleNamespace

import pytest

import kinframes as k
from immich import ImmichError
from people import ScanError, Seen

JPEG = b"\xff\xd8rest"


class Fake:
    """An in-memory Immich with just the behavior KinFrames relies on."""

    def __init__(self):
        self.assets = {"mine": self._new("IMAGE"), "vid": self._new("VIDEO")}
        self.face = {}
        self.stacks = {}
        self.tag = {}
        self.fail_after = None
        self.settled = self.busy = False
        self.n = 0

    def _new(self, kind):
        when = {"fileCreatedAt": "2020-07-01T17:00:00.000Z", "localDateTime": "2020-07-01T12:00:00.000Z"}
        return {
            "type": kind,
            "visibility": "timeline",
            "isTrashed": False,
            "width": 1000,
            "height": 1000,
            "tags": [],
            **when,
        }

    def _id(self):
        self.n += 1
        return f"id{self.n}"

    def settle(self):
        self.settled = True
        if self.busy:
            raise ImmichError("still looking for faces")

    def videos(self):
        return [{"id": i, "originalFileName": f"{i}.mov", **a} for i, a in self.assets.items() if a["type"] == "VIDEO"]

    def download(self, asset, to):
        to.write_bytes(b"video")

    def upload(self, name, data, taken, metadata=None):
        for i, a in self.assets.items():
            if a.get("data") == data:
                return i, False
        i = self._id()
        self.assets[i] = {**self._new("IMAGE"), "data": data, "taken": taken, "name": name}
        if self.fail_after is not None:
            self.fail_after -= 1
            if self.fail_after == 0:
                raise KeyboardInterrupt
        return i, True

    def named(self, name):
        return [i for i, a in self.assets.items() if a.get("name") == name]

    def tagged(self, tag):
        return bool(self.tag[tag])

    def asset(self, i):
        if i not in self.assets:
            return None
        stack = next(({"id": s} for s, ids in self.stacks.items() if i in ids), None)
        return {"id": i, **self.assets[i], "stack": stack}

    def archive(self, i):
        self.assets[i]["visibility"] = "archive"

    def faces(self, i):
        return [f for f in self.face.values() if f["asset"] == i]

    def see(self, asset, person=None, name="", x=0):
        i = self._id()
        box = {"boundingBoxX1": x, "boundingBoxY1": 0, "boundingBoxX2": x + 100, "boundingBoxY2": 100}
        who = {"id": person, "name": name} if person else None
        self.face[i] = {"id": i, "asset": asset, "person": who, "imageWidth": 1000, "imageHeight": 1000, **box}

    def call(self, method, path, body=None, **_):
        what = (method, *path.strip("/").split("/"))
        match what:
            case ("POST", "stacks"):
                old = [s for s, ids in self.stacks.items() if ids[0] in body["assetIds"]]
                ids = list(body["assetIds"]) + [i for s in old for i in self.stacks.pop(s) if i not in body["assetIds"]]
                i = self._id()
                self.stacks[i] = ids
                return {"id": i}
            case ("DELETE", "stacks", i):
                if i not in self.stacks:
                    raise ImmichError("DELETE: 400 not found")
                del self.stacks[i]
            case ("GET", "tags"):
                return [{"id": i, "value": "KinFrames"} for i in self.tag]
            case ("PUT", "tags"):
                self.tag.setdefault("t", set())
                return [{"id": "t"}]
            case ("PUT", "tags", i, "assets"):
                self.tag[i] |= set(body["ids"])
            case ("DELETE", "tags", i, "assets"):
                self.tag[i] -= set(body["ids"])
            case ("DELETE", "tags", i):
                del self.tag[i]
            case ("POST", "faces"):
                self.see(body["assetId"], body["personId"])
            case ("DELETE", "faces", i):
                del self.face[i]
            case ("DELETE", "assets"):
                for i in body["ids"]:
                    del self.assets[i]
                    self.face = {f: v for f, v in self.face.items() if v["asset"] != i}
            case _:
                raise AssertionError(what)
        return None

    def state(self):
        return json.dumps(
            [self.assets, self.face, self.stacks, {t: sorted(v) for t, v in self.tag.items()}], default=str
        )


def scan(_):
    seen = [Seen(float(t), (0, 0, 100, 100), 0.9 - t / 100, 0.9, (1.0,), (1.0,)) for t in range(0, 10, 2)]
    return seen, {s.t: JPEG + str(s.t).encode() for s in seen}, 2.0


@pytest.fixture
def api():
    return Fake()


@pytest.fixture
def ledger(tmp_path):
    return k.Ledger(tmp_path / "ledger.json")


def add(api, ledger, dry=False):
    return k.add(api, ledger, scan, 2, "sface", 0.8, dry)


def stills(ledger):
    return k.live(ledger.videos["vid"])


def test_still_keeps_the_videos_time_zone(api):
    at = k.still_time(api.videos()[0], 90.5)
    assert at.isoformat() == "2020-07-01T12:01:30.500000-05:00"
    raw = k.dated(JPEG, at, "abcd")
    assert raw.startswith(b"\xff\xd8\xff\xe1") and raw.endswith(b"rest")
    assert b"2020:07:01 12:01:30\0" in raw and b"-05:00\0" in raw and b"500\0" in raw and b"abcd\0" in raw


def test_dry_run_changes_nothing(api, ledger):
    before = api.state()
    assert "2 stills" in add(api, ledger, dry=True)[0]
    assert api.state() == before and not ledger.path.exists()


def test_add_puts_the_video_first_in_the_stack_and_tags_stills(api, ledger):
    add(api, ledger)
    ((_, ids),) = api.stacks.items()
    assert ids == ["vid", *stills(ledger)] and len(ids) == 3
    assert api.tag["t"] == set(stills(ledger))
    assert add(api, ledger) == []


def test_a_stacked_video_is_skipped(api, ledger):
    api.stacks["own"] = ["vid", "mine"]
    assert "already in a stack" in add(api, ledger)[0]
    assert list(api.stacks) == ["own"] and "vid" not in ledger.videos


def test_resume_after_an_unrecorded_upload(api, ledger):
    api.fail_after = 1
    with pytest.raises(KeyboardInterrupt):
        add(api, ledger)
    api.fail_after = None
    again = k.Ledger(ledger.path)
    add(api, again)
    assert len(api.assets) == 2 + len(stills(again)) == 4


def test_remove_finds_an_unrecorded_upload(api, ledger):
    before = api.state()
    api.fail_after = 1
    with pytest.raises(KeyboardInterrupt):
        add(api, ledger)
    assert k.remove(api, k.Ledger(ledger.path)) == 1
    assert api.state() == before


def test_remove_accepts_a_ledger_from_before_uploads_were_tracked(api, ledger):
    add(api, ledger)
    for entry in ledger.videos.values():
        del entry["uploading"]
    ledger.save()
    assert k.remove(api, k.Ledger(ledger.path)) == 2


def test_remove_accepts_the_old_upload_states(api, ledger):
    """The first version stored null after an upload and the bare filename while one was interrupted."""
    api.fail_after = 1
    with pytest.raises(KeyboardInterrupt):
        add(api, ledger)
    (entry,) = ledger.videos.values()
    (_, name) = entry["uploading"][0]
    entry["uploading"] = name
    ledger.save()
    assert k.Ledger(ledger.path).videos["vid"]["uploading"][0][1] == name
    assert k.remove(api, k.Ledger(ledger.path)) == 1
    ledger = k.Ledger(ledger.path)
    add(api, ledger)
    for entry in ledger.videos.values():
        entry["uploading"] = None
    ledger.save()
    assert k.Ledger(ledger.path).videos["vid"]["uploading"] == []
    assert k.remove(api, k.Ledger(ledger.path)) == 2


def test_add_finishes_stacking_of_a_done_video(api, ledger):
    add(api, ledger)
    ledger.videos["vid"]["stacked"] = False
    api.stacks.clear()
    ledger.save()
    again = k.Ledger(ledger.path)
    k.add(api, again, lambda p: (scan(p)[0], scan(p)[1], 2.0), 1, "sface", 0.8, False)
    assert len(api.stacks) == 1 and again.videos["vid"]["stacked"]


def lose_a_reply(api, monkeypatch):
    """The first upload reaches Immich, but its reply is lost."""
    real, left = api.upload, [1]

    def upload(*a):
        out = real(*a)
        if left[0]:
            left[0] = 0
            raise ImmichError("dropped")
        return out

    monkeypatch.setattr(api, "upload", upload)


def test_an_unrecorded_upload_is_kept_when_settings_change(api, ledger, monkeypatch):
    before = api.state()
    lose_a_reply(api, monkeypatch)
    with pytest.raises(ImmichError):
        add(api, ledger)
    again = k.Ledger(ledger.path)
    k.add(api, again, lambda p: (scan(p)[0][3:], scan(p)[1], 2.0), 1, "sface", 0.8, False)
    ((_, ids),) = api.stacks.items()
    assert len(stills(again)) == 2 and set(ids) == {"vid", *stills(again)}
    assert again.videos["vid"]["uploading"] == []
    k.remove(api, again)
    assert api.state() == before


def one_unanswered_upload(api, ledger, monkeypatch):
    real = api.upload
    monkeypatch.setattr(api, "upload", lambda *_: (_ for _ in ()).throw(ImmichError("down")))
    with pytest.raises(ImmichError):
        add(api, ledger)
    monkeypatch.setattr(api, "upload", real)
    k.add(api, ledger, lambda p: (scan(p)[0][3:], scan(p)[1], 2.0), 1, "sface", 0.8, False)
    ((_, name),) = ledger.videos["vid"]["uploading"]
    return name


@pytest.mark.parametrize("command", [add, lambda a, led: k.second_pass(a, led, scan, 2, "sface", 0.8)])
def test_a_late_upload_is_stacked_and_tagged(api, ledger, monkeypatch, command):
    name = one_unanswered_upload(api, ledger, monkeypatch)
    late, _ = api.upload(name, b"late", "")
    for s in stills(ledger):
        api.see(s, "p", "Ann")
    command(api, ledger)
    ((_, ids),) = api.stacks.items()
    assert late in ids and late in api.tag["t"] and late in stills(ledger)


def test_remove_looks_once_more_for_a_late_upload(api, ledger, monkeypatch, cli, capsys):
    before = api.state()
    name = one_unanswered_upload(api, ledger, monkeypatch)
    assert cli("remove") == 0
    assert "Run remove again" in capsys.readouterr().out
    api.upload(name, b"late", "")
    assert cli("remove") == 0
    assert api.state() == before and k.Ledger(ledger.path).videos == {}


def test_remove_gives_up_on_an_upload_that_never_arrived(api, ledger, monkeypatch, cli):
    one_unanswered_upload(api, ledger, monkeypatch)
    cli("remove")
    cli("remove")
    assert k.Ledger(ledger.path).data["videos"] == {} and api.tag == {}


def test_two_ledgers_never_share_a_still(api, ledger, tmp_path, monkeypatch):
    lose_a_reply(api, monkeypatch)
    with pytest.raises(ImmichError):
        add(api, ledger)
    other = k.Ledger(tmp_path / "other.json")
    add(api, other)
    k.remove(api, k.Ledger(ledger.path))
    assert len(stills(other)) == 2 and all(s in api.assets for s in stills(other))


def test_an_unreadable_video_does_not_stop_the_rest(api, ledger, monkeypatch):
    api.assets["later"] = api._new("VIDEO")
    api.assets["gone"] = api._new("VIDEO")
    real = api.download

    def download(asset, to):
        if asset == "gone":
            raise ImmichError("404")
        real(asset, to)
        to.write_bytes(asset.encode())

    def picky(path):
        if path.read_bytes() == b"vid":
            raise ScanError("ffmpeg stopped")
        return scan(path)

    monkeypatch.setattr(api, "download", download)
    log = k.add(api, ledger, picky, 2, "sface", 0.8, False)
    assert ["could not be read" in line for line in log] == [True, False, True]
    assert list(ledger.videos) == ["later"]
    monkeypatch.setattr(api, "download", real)
    add(api, ledger)  # the next run tries them again
    assert set(ledger.videos) == {"vid", "later", "gone"}


def test_second_pass_goes_on_after_an_unreadable_video(api, ledger):
    add(api, ledger)

    def broken(_):
        raise ScanError("ffmpeg stopped")

    assert "could not be read" in k.second_pass(api, ledger, broken, 2, "sface", 0.8)[0]
    assert not ledger.videos["vid"]["second"]


def test_a_tag_made_just_before_a_crash_is_still_removed(api, ledger, monkeypatch):
    failing_once(api, monkeypatch, "PUT", "/tags", after=True)
    with pytest.raises(ImmichError):
        add(api, ledger)
    again = k.Ledger(ledger.path)
    add(api, again)
    k.remove(api, again)
    assert api.tag == {}


def test_remove_can_be_retried_after_the_tag_is_already_gone(api, ledger, monkeypatch):
    before = api.state()
    add(api, ledger)
    failing_once(api, monkeypatch, "DELETE", "/tags/t", after=True)
    with pytest.raises(ImmichError):
        k.remove(api, ledger)
    again = k.Ledger(ledger.path)
    k.remove(api, again)
    assert api.state() == before and again.data["tag"] is None


def test_everything_works_after_the_user_deletes_the_tag(api, ledger):
    add(api, ledger)
    del api.tag["t"]
    api.assets["later"] = api._new("VIDEO")
    add(api, ledger)
    assert api.tag["t"] == set(k.live(ledger.videos["later"]))
    k.remove(api, ledger)
    assert api.tag == {}


def test_remove_finds_an_unrecorded_tag(api, ledger, monkeypatch):
    before = api.state()
    failing_once(api, monkeypatch, "PUT", "/tags", after=True)
    with pytest.raises(ImmichError):
        add(api, ledger)
    k.remove(api, k.Ledger(ledger.path))
    assert api.state() == before


def test_remove_keeps_a_tag_made_by_someone_else_after_a_failed_request(api, ledger, monkeypatch):
    failing_once(api, monkeypatch, "PUT", "/tags", after=False)
    with pytest.raises(ImmichError):
        add(api, ledger)
    api.tag["t"] = {"mine"}  # the user made the tag and used it
    k.remove(api, k.Ledger(ledger.path))
    assert api.tag == {"t": {"mine"}}


def test_dry_run_is_refused_where_it_would_not_be_dry():
    with pytest.raises(SystemExit):
        k.main(["remove", "--dry-run"])


def test_second_pass_only_adds_for_unmatched_people(api, ledger):
    add(api, ledger)
    for s in stills(ledger):
        api.see(s)
    assert k.second_pass(api, ledger, scan, 2, "sface", 0.8) == ["vid.mov: 1 more"]
    assert len(stills(ledger)) == 3 and len(api.stacks) == 1
    assert k.second_pass(api, ledger, scan, 2, "sface", 0.8) == []


def test_second_pass_leaves_matched_people_alone(api, ledger):
    add(api, ledger)
    api.see(stills(ledger)[0], "p", "Ann")
    assert k.second_pass(api, ledger, scan, 2, "sface", 0.8) == []
    assert len(stills(ledger)) == 2


def failing_once(api, monkeypatch, method, path, after=False):
    """Fail one request, before or after the server acts on it."""
    real, left = api.call, [1]

    def call(m, p, body=None, **kw):
        if left[0] and (m, p) == (method, path):
            left[0] = 0
            if after:
                real(m, p, body, **kw)
            raise ImmichError("503")
        return real(m, p, body, **kw)

    monkeypatch.setattr(api, "call", call)


def test_second_pass_finishes_stacking_after_a_failure(api, ledger, monkeypatch):
    add(api, ledger)
    for s in stills(ledger):
        api.see(s)
    failing_once(api, monkeypatch, "POST", "/stacks")
    with pytest.raises(ImmichError):
        k.second_pass(api, ledger, scan, 2, "sface", 0.8)
    k.second_pass(api, ledger, scan, 2, "sface", 0.8)
    ((_, ids),) = api.stacks.items()
    assert set(stills(ledger)) < set(ids) and api.tag["t"] == set(stills(ledger))


def test_second_pass_after_tidy_dropped_everything(api, ledger):
    add(api, ledger)
    k.tidy(api, ledger)
    assert stills(ledger) == []
    k.second_pass(api, ledger, scan, 2, "sface", 0.8)
    assert len(stills(ledger)) == 1


def test_a_link_made_just_before_a_crash_is_still_removed(api, ledger, monkeypatch):
    add(api, ledger)
    api.see(stills(ledger)[0], "p", "Ann")
    failing_once(api, monkeypatch, "POST", "/faces", after=True)
    with pytest.raises(ImmichError):
        k.link(api, ledger)
    assert len(api.faces("vid")) == 1
    k.remove(api, k.Ledger(ledger.path))
    assert api.faces("vid") == []


def test_copies_of_one_video_get_separate_stills(api, ledger):
    api.assets["copy"] = api._new("VIDEO")
    add(api, ledger)
    assert not set(stills(ledger)) & set(k.live(ledger.videos["copy"]))


def test_link_adds_each_person_once(api, ledger):
    add(api, ledger)
    for s in stills(ledger):
        api.see(s, "p", "Ann")
    assert k.link(api, ledger) == ["vid.mov: linked Ann"]
    assert k.link(api, ledger) == []
    assert len(api.faces("vid")) == 1


def test_link_skips_people_already_on_the_video(api, ledger):
    api.see("vid", "p", "Ann")
    add(api, ledger)
    api.see(stills(ledger)[0], "p", "Ann")
    assert k.link(api, ledger) == []


def test_tidy_drops_faceless_archives_named_keeps_the_rest(api, ledger):
    add(api, ledger)
    first, second = stills(ledger)
    api.see(first, "p", "Ann")
    k.tidy(api, ledger)
    assert api.assets[first]["visibility"] == "archive" and second not in api.assets
    assert stills(ledger) == [first]


def test_tidy_keeps_unnamed_people_in_the_timeline(api, ledger):
    add(api, ledger)
    for s in stills(ledger):
        api.see(s, "p")
    k.tidy(api, ledger)
    assert all(api.assets[s]["visibility"] == "timeline" for s in stills(ledger))


def test_remove_restores_the_starting_state(api, ledger):
    api.see("vid", "q", "Bo")
    before = api.state()
    add(api, ledger)
    for s in stills(ledger):
        api.see(s, "p", "Ann")
    k.link(api, ledger)
    k.tidy(api, ledger)
    assert k.remove(api, ledger) == 2
    assert api.state() == before


def test_remove_keeps_a_tag_the_user_already_had(api, ledger):
    api.tag["t"] = {"mine"}
    add(api, ledger)
    k.remove(api, ledger)
    assert api.tag == {"t": {"mine"}}


def test_remove_after_the_user_deleted_things(api, ledger):
    add(api, ledger)
    api.stacks.clear()
    del api.assets[stills(ledger)[0]]
    assert k.remove(api, ledger) == 1


def test_orphans(api, ledger):
    add(api, ledger)
    assert k.orphans(api, ledger) == []
    del api.assets["vid"]
    assert k.orphans(api, ledger) == ["vid"]


def test_main_needs_settings(monkeypatch, capsys):
    monkeypatch.delenv("IMMICH_URL", raising=False)
    assert k.main(["link"]) == 2
    assert "IMMICH_URL" in capsys.readouterr().err


@pytest.fixture
def cli(api, ledger, monkeypatch):
    monkeypatch.setenv("IMMICH_URL", "http://x")
    monkeypatch.setenv("IMMICH_API_KEY", "k")
    monkeypatch.setattr(api, "check_version", lambda: "v4.0.1", raising=False)
    monkeypatch.setattr(k, "Immich", lambda *_: api)
    return lambda *args: k.main([*args, "--ledger", str(ledger.path)])


@pytest.mark.parametrize("command", ["link", "tidy", "orphans", "remove"])
def test_main(command, api, cli, capsys):
    assert cli(command) == 0
    assert capsys.readouterr().out
    assert api.settled == (command in ("link", "tidy"))


def test_tidy_deletes_nothing_while_immich_is_busy(api, ledger, cli):
    add(api, ledger)
    before = api.state()
    api.busy = True
    assert cli("tidy") == 1
    assert api.state() == before
    assert cli("tidy", "--no-wait") == 0
    assert api.state() != before


def test_add_only_the_listed_videos(api, ledger, cli, monkeypatch):
    monkeypatch.setitem(
        sys.modules, "vision", SimpleNamespace(Scanner=lambda *_, **__: SimpleNamespace(scan=lambda p, *_: scan(p)))
    )
    api.assets["later"] = api._new("VIDEO")
    assert cli("add", "--only", "later") == 0
    assert list(k.Ledger(ledger.path).videos) == ["later"]
    with pytest.raises(SystemExit):
        cli("tidy", "--only", "later")
