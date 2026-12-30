"""Sample a video with ffmpeg and find faces with OpenCV's YuNet and SFace models."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from people import ScanError, Seen, quality


def _exe(name: str) -> str:
    """Full path of an ffmpeg tool, so no command is launched by bare name."""
    found = shutil.which(name)
    if not found:
        raise FileNotFoundError(f"{name} is required; install ffmpeg")
    return found


def duration(video: Path) -> float:
    cmd = [_exe("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)]
    try:
        return float(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip())
    except (subprocess.CalledProcessError, ValueError) as e:  # not a video, or no known length
        raise ScanError("ffprobe could not read its length") from e


def frames(video: Path, fps: float) -> Iterator[bytes]:
    """JPEG frames, rotated upright, with interlaced frames deinterlaced."""
    cmd = [
        _exe("ffmpeg"),
        "-v",
        "error",
        "-i",
        str(video),
        "-an",
        "-vf",
        f"bwdif=mode=send_frame:deint=interlaced,fps={fps}",
    ]
    cmd += ["-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "2", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        assert proc.stdout
        buf = b""
        while chunk := proc.stdout.read(1 << 20):
            buf += chunk
            while (end := buf.find(b"\xff\xd9")) >= 0:
                yield buf[: end + 2]
                buf = buf[end + 2 :]
    if proc.returncode:
        raise ScanError(f"ffmpeg stopped with exit code {proc.returncode}")


def _frontal(face: Any) -> float:
    """1 when the nose sits midway between the eyes, falling toward 0.2 in profile."""
    right, left, nose = face[4], face[6], face[8]
    width = abs(left - right)
    return max(0.2, 1 - abs((nose - (left + right) / 2) / width)) if width > 1 else 0.2


def _torso(img: Any, box: tuple[float, float, float, float]) -> tuple[float, ...]:
    x, y, w, h = box
    top, bottom = int(y + 1.3 * h), int(y + 3 * h)
    patch = img[max(0, top) : max(0, bottom), max(0, int(x - w / 2)) : max(0, int(x + 1.5 * w))]
    if patch.size == 0:
        return ()
    hist = cv2.calcHist([cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256])
    return tuple(float(v) for v in cv2.normalize(hist, None).flatten())


class FrameSpool(Mapping[float, bytes]):
    """Candidate JPEGs held on disk, so memory does not grow with the number of frames kept."""

    def __init__(self) -> None:
        self._dir = tempfile.TemporaryDirectory(prefix="kinframes-")
        self._paths: dict[float, Path] = {}

    def add(self, t: float, jpeg: bytes) -> None:
        if t not in self._paths:
            path = Path(self._dir.name) / f"{len(self._paths)}.jpg"
            path.write_bytes(jpeg)
            self._paths[t] = path

    def __getitem__(self, t: float) -> bytes:
        return self._paths[t].read_bytes()

    def __iter__(self) -> Iterator[float]:
        return iter(self._paths)

    def __len__(self) -> int:
        return len(self._paths)


class Scanner:
    def __init__(self, models: Path, min_score: float = 0.7, min_face_px: float = 0) -> None:
        try:
            det_path = str(next(models.glob("face_detection_yunet*.onnx")))
            rec_path = str(next(models.glob("face_recognition_sface*.onnx")))
        except StopIteration as e:
            raise FileNotFoundError(f"Required ONNX models not found in {models}") from e
        self.detector = cv2.FaceDetectorYN.create(det_path, "", (320, 320), min_score)
        self.recognizer = cv2.FaceRecognizerSF.create(rec_path, "")
        self.min_face_px = min_face_px

    def scan(
        self, video: Path, fps: float = 2, max_frames: int = 3000
    ) -> tuple[list[Seen], Mapping[float, bytes], float]:
        """Faces, the JPEG of each frame that has one, and the sampling rate used."""
        fps = min(fps, max_frames / max(duration(video), 0.1))  # long videos are sampled less often, never cut short
        seen: list[Seen] = []
        kept = FrameSpool()
        for n, jpeg in enumerate(frames(video, fps)):
            img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            if img is None or img.size == 0:
                continue
            t = round(n / fps, 3)
            for face in self._detect(img):
                box = (float(face[0]), float(face[1]), float(face[2]), float(face[3]))
                size = min(box[2], box[3])
                if size < self.min_face_px:
                    continue
                aligned = self.recognizer.alignCrop(img, face)
                sharp = float(cv2.Laplacian(cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
                emb = tuple(float(v) for v in self.recognizer.feature(aligned).flatten())
                score = float(face[14])
                seen.append(Seen(t, box, quality(score, size, sharp, _frontal(face)), score, _torso(img, box), emb))
                kept.add(t, jpeg)
        return seen, kept, fps

    def _detect(self, img: Any) -> Any:
        h, w = img.shape[:2]
        scale = min(1.0, 1280 / max(h, w))
        small = cv2.resize(img, (int(w * scale), int(h * scale))) if scale < 1 else img
        self.detector.setInputSize((small.shape[1], small.shape[0]))
        found = self.detector.detect(small)[1]
        if found is None:
            return []
        found[:, :14] /= scale
        return found
