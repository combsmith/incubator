"""vision.py needs OpenCV, numpy and ffmpeg, which the shared CI tools don't install, so they are stubbed here."""

import importlib
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest


class Arr:
    """Just enough of a numpy array for vision.py."""

    def __init__(self, h=100, w=200, size=1):
        self.shape = (h, w, 3)
        self.size = size

    def __getitem__(self, _):
        return Arr(size=self.size)


class Slice:
    def __itruediv__(self, _):
        return self


class Faces(list):
    """Detector output: rows that support `[:, :14] /= scale`."""

    def __getitem__(self, key):
        return Slice() if isinstance(key, tuple) else super().__getitem__(key)

    def __setitem__(self, key, value):
        pass


@pytest.fixture
def vision(monkeypatch):
    cv2 = MagicMock()
    cv2.IMREAD_COLOR = 1
    cv2.resize.side_effect = lambda img, size: Arr(size[1], size[0])
    cv2.imdecode.return_value = Arr()
    cv2.normalize.return_value.flatten.return_value = [0.5, 0.25]
    cv2.Laplacian.return_value.var.return_value = 150.0
    np = types.SimpleNamespace(frombuffer=lambda b, d: b, uint8=None)
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setitem(sys.modules, "numpy", np)
    sys.modules.pop("vision", None)
    mod = importlib.import_module("vision")
    mod.cv2 = cv2
    yield mod
    sys.modules.pop("vision", None)


def test_exe_resolves_or_fails(vision, monkeypatch):
    monkeypatch.setattr(vision.shutil, "which", lambda n: f"/usr/bin/{n}")
    assert vision._exe("ffmpeg") == "/usr/bin/ffmpeg"
    monkeypatch.setattr(vision.shutil, "which", lambda n: None)
    with pytest.raises(FileNotFoundError, match="install ffmpeg"):
        vision._exe("ffprobe")


def test_duration(vision, monkeypatch):
    monkeypatch.setattr(vision.shutil, "which", lambda n: f"/usr/bin/{n}")
    run = MagicMock(return_value=types.SimpleNamespace(stdout="12.5\n"))
    monkeypatch.setattr(vision.subprocess, "run", run)
    assert vision.duration(Path("v.mp4")) == 12.5
    assert run.call_args[0][0][0] == "/usr/bin/ffprobe"


class FakeProc:
    def __init__(self, data, code=0):
        self.stdout = MagicMock()
        chunks = [data, b""]
        self.stdout.read.side_effect = lambda n: chunks.pop(0)
        self.returncode = code

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.mark.parametrize("cmd", ["exit 1", "echo N/A"])
def test_a_file_with_no_length_is_a_scan_error(vision, monkeypatch, tmp_path, cmd):
    probe = tmp_path / "ffprobe"
    probe.write_text(f"#!/bin/sh\n{cmd}\n")
    probe.chmod(0o755)
    monkeypatch.setattr(vision.shutil, "which", lambda n: str(probe))
    with pytest.raises(vision.ScanError):
        vision.duration(Path("v.mp4"))


def test_frames_splits_jpegs(vision, monkeypatch):
    monkeypatch.setattr(vision.shutil, "which", lambda n: f"/usr/bin/{n}")
    data = b"\xff\xd8aa\xff\xd9\xff\xd8bb\xff\xd9"
    monkeypatch.setattr(vision.subprocess, "Popen", lambda *a, **k: FakeProc(data))
    assert list(vision.frames(Path("v.mp4"), 2)) == [b"\xff\xd8aa\xff\xd9", b"\xff\xd8bb\xff\xd9"]


def test_frames_reports_ffmpeg_failure(vision, monkeypatch):
    monkeypatch.setattr(vision.shutil, "which", lambda n: f"/usr/bin/{n}")
    monkeypatch.setattr(vision.subprocess, "Popen", lambda *a, **k: FakeProc(b"", 1))
    with pytest.raises(RuntimeError, match="exit code 1"):
        list(vision.frames(Path("v.mp4"), 2))


def test_frontal(vision):
    assert vision._frontal([0, 0, 0, 0, 10, 0, 30, 0, 20]) == 1
    assert vision._frontal([0, 0, 0, 0, 10, 0, 30, 0, 30]) == 0.5
    assert vision._frontal([0, 0, 0, 0, 10, 0, 10, 0, 10]) == 0.2


def test_torso(vision):
    vision.cv2.calcHist.return_value = "h"
    assert vision._torso(Arr(), (10, 10, 20, 20)) == (0.5, 0.25)
    assert vision._torso(Arr(size=0), (10, 10, 20, 20)) == ()


def test_frame_spool_keeps_each_time_once(vision):
    spool = vision.FrameSpool()
    spool.add(1.0, b"a")
    spool.add(1.0, b"b")
    spool.add(2.0, b"c")
    assert spool[1.0] == b"a" and list(spool) == [1.0, 2.0] and len(spool) == 2


def test_scanner_needs_models(vision, tmp_path):
    with pytest.raises(FileNotFoundError, match="ONNX"):
        vision.Scanner(tmp_path)


def _scanner(vision, tmp_path):
    (tmp_path / "face_detection_yunet_x.onnx").write_bytes(b"")
    (tmp_path / "face_recognition_sface_x.onnx").write_bytes(b"")
    return vision.Scanner(tmp_path, min_face_px=10)


def test_scan_collects_faces(vision, tmp_path, monkeypatch):
    sc = _scanner(vision, tmp_path)
    face = [50.0, 40.0, 30.0, 30.0] + [0.0] * 10 + [0.9]
    face[4], face[6], face[8] = 40.0, 60.0, 50.0
    small = [1.0, 1.0, 5.0, 5.0] + [0.0] * 11
    sc.detector.detect.return_value = (1, Faces([face, small]))
    sc.recognizer.feature.return_value.flatten.return_value = [1.0, 0.0]
    monkeypatch.setattr(vision, "duration", lambda v: 10.0)
    monkeypatch.setattr(vision, "frames", lambda v, fps: iter([b"j0", b"j1"]))
    seen, kept, fps = sc.scan(Path("v.mp4"), 2, 3000)
    assert fps == 2 and len(seen) == 2 and len(kept) == 2
    assert seen[0].score == 0.9 and seen[0].emb == (1.0, 0.0) and seen[1].t == 0.5


def test_scan_skips_undecodable_frames_and_caps_rate(vision, tmp_path, monkeypatch):
    sc = _scanner(vision, tmp_path)
    vision.cv2.imdecode.return_value = None
    monkeypatch.setattr(vision, "duration", lambda v: 1000.0)
    monkeypatch.setattr(vision, "frames", lambda v, fps: iter([b"j0"]))
    seen, kept, fps = sc.scan(Path("v.mp4"), 2, 500)
    assert seen == [] and len(kept) == 0 and fps == 0.5


def test_detect_downscales_large_frames_and_handles_none(vision, tmp_path):
    sc = _scanner(vision, tmp_path)
    sc.detector.detect.return_value = (0, None)
    assert sc._detect(Arr(h=2000, w=4000)) == []
    sc.detector.setInputSize.assert_called_with((1280, 640))
    sc.detector.detect.return_value = (1, Faces([[0.0] * 15]))
    assert len(sc._detect(Arr(h=2000, w=4000))) == 1
