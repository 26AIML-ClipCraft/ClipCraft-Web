import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scene_select import merge_candidates, pick_related, resolve, similar_alternatives


def c(start, end, score):
    return {"start": start, "end": end, "score": score}


def test_merge_drops_overlapping_duplicates_keeping_best():
    merged = merge_candidates([c(10, 20, 0.30), c(12, 21, 0.28), c(60, 70, 0.29)])
    assert [(m["start"], m["end"]) for m in merged] == [(10, 20), (60, 70)]


def test_merge_drops_contained_candidate():
    merged = merge_candidates([c(0, 100, 0.3), c(40, 50, 0.29)])
    assert len(merged) == 1


def test_no_alternatives_when_best_is_clear():
    merged = merge_candidates([c(10, 20, 0.30), c(60, 70, 0.22)])
    assert similar_alternatives(merged) == []


def test_alternatives_when_scores_are_close_and_scenes_differ():
    merged = merge_candidates([c(10, 20, 0.300), c(60, 70, 0.298), c(120, 130, 0.150)])
    alts = similar_alternatives(merged)
    assert [(a["start"], a["end"]) for a in alts] == [(60, 70)]


def test_single_candidate_has_no_alternatives():
    assert resolve({"start": 5, "end": 9}) == {"start": 5, "end": 9, "alternatives": []}
    assert resolve(None) is None


def test_resolve_keeps_model_pick_and_lists_alternatives():
    item = {"start": 10, "end": 20, "candidates": [c(10, 20, 0.30), c(60, 70, 0.299)]}
    out = resolve(item)
    assert (out["start"], out["end"]) == (10, 20)
    assert out["alternatives"] == [{"start": 60, "end": 70}]


def test_after_picks_nearest_valid_candidate_after_anchor():
    target = {"start": 5, "end": 8, "candidates": [c(5, 8, 0.31), c(40, 45, 0.30), c(90, 95, 0.30)]}
    anchor = {"start": 20, "end": 30, "candidates": [c(20, 30, 0.3)]}
    out = resolve(target, anchor, "after")
    assert (out["start"], out["end"]) == (40, 45)


def test_before_picks_candidate_before_anchor():
    target = {"start": 90, "end": 95, "candidates": [c(90, 95, 0.31), c(40, 45, 0.30), c(5, 8, 0.12)]}
    anchor = {"start": 60, "end": 70, "candidates": [c(60, 70, 0.3)]}
    out = resolve(target, anchor, "before")
    assert (out["start"], out["end"]) == (40, 45)


def test_relation_with_no_valid_candidate_returns_none():
    target = {"start": 5, "end": 8, "candidates": [c(5, 8, 0.31)]}
    anchor = {"start": 20, "end": 30, "candidates": [c(20, 30, 0.3)]}
    assert resolve(target, anchor, "after") is None


def test_missing_anchor_falls_back_to_plain_result():
    target = {"start": 5, "end": 8, "candidates": [c(5, 8, 0.31)]}
    assert resolve(target, None, "after") == {"start": 5, "end": 8, "alternatives": []}


def test_pick_related_unknown_relation():
    assert pick_related([c(1, 2, 0.3)], c(0, 1, 0.3), "during") is None


def test_adjacent_after_uses_anchor_length_within_limits():
    from scene_select import adjacent_segment
    assert adjacent_segment({"start": 10, "end": 14}, "after", 100) == {"start": 14, "end": 18, "alternatives": []}
    assert adjacent_segment({"start": 10, "end": 11}, "after", 100)["end"] == 14.0   # 짧은 장면은 최소 3초
    assert adjacent_segment({"start": 10, "end": 40}, "after", 100)["end"] == 50.0   # 최대 10초


def test_adjacent_clamps_to_video_and_gives_up_when_nothing_is_left():
    from scene_select import adjacent_segment
    assert adjacent_segment({"start": 10, "end": 14}, "after", 16)["end"] == 16
    assert adjacent_segment({"start": 10, "end": 99.8}, "after", 100) is None
    assert adjacent_segment({"start": 0, "end": 5}, "before", 100) is None
    assert adjacent_segment({"start": 10, "end": 14}, "before", 100) == {"start": 6, "end": 10, "alternatives": []}
    assert adjacent_segment(None, "after", 100) is None
