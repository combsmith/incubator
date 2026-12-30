"""Tell people apart within one video and choose their clearest frames. Standard library only."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from operator import mul

Box = tuple[float, float, float, float]  # x, y, width, height
METHODS = ("position", "color", "sface")
SFACE_SAME = 0.363  # OpenCV's published cosine threshold for SFace
COLOR_SAME = 0.80
SFACE_CUT = 0.2  # below this, a face in the same place is someone else, as after a cut
TRACK_GAP_S = 1.5
BLOCK = 200  # tracks compared at once
TRACK_IOU = 0.3


class ScanError(RuntimeError):
    """One video could not be read. The others can still go on."""


@dataclass
class Seen:
    """One face in one sampled frame."""

    t: float
    box: Box
    quality: float
    score: float = 1.0  # the detector's own confidence
    color: tuple[float, ...] = ()
    emb: tuple[float, ...] = ()


@dataclass
class Person:
    seen: list[Seen] = field(default_factory=list)

    @property
    def times(self) -> set[float]:
        return {s.t for s in self.seen}


def iou(a: Box, b: Box) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


def quality(score: float, size_px: float, sharpness: float, frontal: float) -> float:
    """0 to 1. Any weak factor pulls the whole value down. Detector confidence counts most: in the POC it was
    the best predictor of whether Immich's own detector would accept the same face."""
    return (
        max(0.0, min(1.0, (score - 0.65) / 0.3)) * min(1.0, size_px / 112) * min(1.0, sharpness / 100) ** 0.5 * frontal
    )


def _cut(a: Seen, b: Seen) -> bool:
    if not a.emb or not b.emb:
        return False
    norm = math.sqrt(sum(x * x for x in a.emb) * sum(y * y for y in b.emb))
    return norm > 0 and sum(map(mul, a.emb, b.emb)) / norm < SFACE_CUT


def tracks(seen: list[Seen], fps: float = 2, check_face: bool = False) -> list[Person]:
    """Join faces that stay in about the same place from one sampled frame to the next."""
    done: list[Person] = []
    gap = max(TRACK_GAP_S, 1.5 / fps)  # long videos are sampled less often
    for t in sorted({s.t for s in seen}):
        now = [s for s in seen if s.t == t]
        pairs = sorted(
            (
                (iou(p.seen[-1].box, s.box), i, j)
                for i, p in enumerate(done)
                if 0 < t - p.seen[-1].t <= gap
                for j, s in enumerate(now)
                if not (check_face and _cut(p.seen[-1], s))
            ),
            reverse=True,
        )
        used_p: set[int] = set()
        used_s: set[int] = set()
        for score, i, j in pairs:
            if score >= TRACK_IOU and i not in used_p and j not in used_s:
                done[i].seen.append(now[j])
                used_p.add(i)
                used_s.add(j)
        done += [Person([s]) for j, s in enumerate(now) if j not in used_s]
    return done


def _mean(vectors: list[tuple[float, ...]]) -> tuple[float, ...]:
    vectors = [v for v in vectors if v]
    return tuple(sum(c) / len(vectors) for c in zip(*vectors, strict=True)) if vectors else ()


def _unit(p: Person, method: str) -> tuple[float, ...]:
    best = sorted(p.seen, key=lambda s: -s.quality)[:5]
    mean = _mean([s.color if method == "color" else s.emb for s in best])
    norm = math.sqrt(sum(x * x for x in mean))
    return tuple(x / norm for x in mean) if norm else ()


def people(seen: list[Seen], method: str = "sface", fps: float = 2) -> list[Person]:
    """Group faces into people, joining the most alike tracks first."""
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    found = dict(enumerate(tracks(seen, fps, method == "sface")))
    if method == "position":
        return list(found.values())
    limit = COLOR_SAME if method == "color" else SFACE_SAME
    unit = {i: _unit(p, method) for i, p in found.items()}

    def alike(i: int, j: int) -> float:
        if not unit[i] or not unit[j] or found[i].times & found[j].times:  # two faces in one frame are two people
            return -1.0
        return sum(map(mul, unit[i], unit[j]))

    def join_closest(ids: list[int]) -> None:
        """Merge the most alike pair again and again until no pair is alike enough."""
        near = {i: max(((alike(i, j), j) for j in ids if j != i), default=(-1.0, -1)) for i in ids}
        while near:
            i = max(near, key=lambda k: near[k][0])
            score, j = near[i]
            if score < limit:
                return
            found[i].seen = sorted(found[i].seen + found.pop(j).seen, key=lambda s: s.t)
            unit[i] = _unit(found[i], method)
            del near[j]
            for k in near:
                if k == i or near[k][1] in (i, j):
                    near[k] = max(((alike(k, m), m) for m in near if m != k), default=(-1.0, -1))
                elif (v := alike(k, i)) > near[k][0]:
                    near[k] = (v, i)

    # Work in blocks so time grows with video length, not with its cube. Then join the people found in each block.
    ids = list(found)
    while len(ids) > BLOCK:
        for n in range(0, len(ids), BLOCK):
            join_closest(ids[n : n + BLOCK])
        before, ids = len(ids), [i for i in ids if i in found]
        if len(ids) > 0.9 * before:  # blocks no longer help; the rest really are different
            break
    ids.sort(key=lambda i: -max(s.quality for s in found[i].seen))
    join_closest(ids[: 4 * BLOCK])
    return list(found.values())


def choose(found: list[Person], per_person: int, min_score: float = 0.8, min_gap_s: float = 1.0) -> list[float]:
    """Pick frame times. A frame already chosen for someone else is reused when it is nearly as good."""
    chosen: list[float] = []
    for person in sorted(found, key=lambda p: -max(s.quality for s in p.seen)):
        mine: list[float] = []
        for s in sorted(person.seen, key=lambda s: (-s.quality, s.t)):
            if len(mine) >= per_person:
                break
            if s.score < min_score:
                continue
            if any(abs(s.t - t) < min_gap_s for t in mine):
                continue
            shared = [
                o
                for o in person.seen
                if o.t in chosen
                and o.score >= min_score
                and o.quality >= 0.85 * s.quality
                and all(abs(o.t - t) >= min_gap_s for t in mine)
            ]
            mine.append(max(shared, key=lambda o: o.quality).t if shared else s.t)
        chosen += [t for t in mine if t not in chosen]
    return sorted(chosen)
