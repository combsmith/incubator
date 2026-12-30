import pytest

from people import Seen, choose, iou, people, quality

A, B = (1.0, 0.0), (0.0, 1.0)


def face(t, x=0, emb=A, q=0.5, score=0.9):
    return Seen(t, (x, 0, 100, 100), q, score, emb, emb)


def test_iou():
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1
    assert iou((0, 0, 10, 10), (20, 0, 10, 10)) == 0


def test_quality_drops_with_low_confidence():
    assert quality(0.95, 200, 200, 1) == pytest.approx(1)
    assert quality(0.6, 200, 200, 1) == 0


def test_position_splits_a_person_who_moves_but_recognition_rejoins_them():
    seen = [face(0), face(0.5), face(5, x=600), face(5.5, x=600)]
    assert len(people(seen, "position")) == 2
    assert len(people(seen, "color")) == 1
    assert len(people(seen, "sface")) == 1


def test_sparse_sampling_still_tracks_a_face_that_stays_put():
    seen = [face(t * 2.4) for t in range(5)]
    assert len(people(seen, "position", fps=1 / 2.4)) == 1


def test_a_cut_to_someone_else_in_the_same_place_starts_a_new_person():
    seen = [face(0), face(0.5), face(1, emb=B), face(1.5, emb=B)]
    assert len(people(seen, "position")) == 1
    assert len(people(seen, "sface")) == 2


def test_two_faces_in_one_frame_are_never_merged():
    assert len(people([face(0), face(0, x=600)], "sface")) == 2


def test_different_people_stay_apart():
    assert len(people([face(0), face(5, emb=B)], "sface")) == 2


def test_long_videos_are_compared_in_blocks():
    names = [tuple(float(i == n) for i in range(3)) for n in range(3)]
    seen = [face(t * 5, emb=names[t % 3]) for t in range(500)]
    assert len(people(seen, "sface")) == 3


def test_blocks_stop_when_everyone_is_different():
    seen = [face(t * 5, emb=tuple(float(i == t) for i in range(210))) for t in range(210)]
    assert len(people(seen, "sface")) == 210


def test_no_embedding_is_not_a_match():
    assert len(people([face(0, emb=()), face(5, emb=())], "sface")) == 2


def test_unknown_method():
    with pytest.raises(ValueError):
        people([], "guess")


def test_choose_takes_the_best_frames_from_different_moments():
    found = people([face(0, q=0.9), face(0.5, q=0.8), face(1.5, q=0.7)], "sface")
    assert choose(found, 2) == [0, 1.5]


def test_choose_skips_low_confidence():
    assert choose(people([face(0, score=0.7)], "sface"), 2) == []


def test_choose_reuses_a_frame_that_shows_several_people():
    seen = [face(0, q=0.9), face(0, x=600, emb=B, q=0.8), face(3, x=600, emb=B, q=0.85)]
    assert choose(people(seen, "sface"), 1) == [0]
