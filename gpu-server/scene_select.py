"""ReVision이 돌려준 후보 구간에서 최종 구간을 고른다 (GPU 의존성 없는 순수 함수).

후보는 {"start": 초, "end": 초, "score": 점수}. 창(window)마다 하나씩 나오고 창이 절반씩 겹치므로
같은 장면이 두 번 나올 수 있어서 먼저 겹치는 후보를 합친다(NMS).
"""
import os
from typing import Optional

# 1등과 점수 차이가 이 비율 안쪽(기본 5%)이어야 "진짜 비슷한" 후보로 본다 (1.0에 가까울수록 엄격).
SIMILAR_SCORE_RATIO = float(os.environ.get("SIMILAR_SCORE_RATIO", "0.95"))
MAX_ALTERNATIVES = 3
# 같은 장면으로 보는 겹침 기준: IoU가 이 값 이상이거나, 짧은 쪽의 이 비율 이상이 겹칠 때
DUPLICATE_IOU = 0.3
DUPLICATE_CONTAINED = 0.5
# 앞/뒤 관계에서 기준 장면과 이만큼(초)까지는 맞닿아 있어도 허용한다
RELATION_TOLERANCE = 0.5
# 앞/뒤 관계를 만족하는 후보 중 최고점의 이 비율 이상이면 시간상 가장 가까운 것을 고른다
RELATION_SCORE_RATIO = 0.9


def _overlap(a: dict, b: dict) -> float:
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def is_duplicate(a: dict, b: dict) -> bool:
    inter = _overlap(a, b)
    if inter <= 0:
        return False
    union = max(a["end"], b["end"]) - min(a["start"], b["start"])
    shorter = min(a["end"] - a["start"], b["end"] - b["start"])
    return inter / union >= DUPLICATE_IOU or (shorter > 0 and inter / shorter >= DUPLICATE_CONTAINED)


def merge_candidates(candidates: Optional[list]) -> list:
    """점수 높은 순으로 정렬하고, 이미 고른 후보와 같은 장면인 것은 버린다."""
    kept: list = []
    for cand in sorted(candidates or [], key=lambda c: c["score"], reverse=True):
        if cand["end"] > cand["start"] and not any(is_duplicate(cand, other) for other in kept):
            kept.append(cand)
    return kept


def similar_alternatives(merged: list, ratio: float = SIMILAR_SCORE_RATIO, limit: int = MAX_ALTERNATIVES) -> list:
    """1등과 점수가 거의 같고 서로 다른 장면인 후보. 없으면 빈 목록(= 바로 확정해도 되는 경우)."""
    if len(merged) < 2:
        return []
    best = merged[0]["score"]
    # 점수가 0 이하여도 "얼마나 가까운지"를 절대값 기준 비율로 본다
    gap = (1.0 - ratio) * abs(best)
    return [c for c in merged[1:] if best - c["score"] <= gap][:limit]


def pick_related(merged: list, anchor: dict, relation: str) -> Optional[dict]:
    """"anchor 뒤/앞" 조건을 만족하는 후보 중 하나를 고른다. 없으면 None.

    조건을 만족하는 후보 가운데 최고점에 가까운(RELATION_SCORE_RATIO) 것들 중 기준 장면에서 시간상 가장 가까운 것."""
    if relation == "after":
        valid = [c for c in merged if c["start"] >= anchor["end"] - RELATION_TOLERANCE]
        distance = lambda c: c["start"] - anchor["end"]
    elif relation == "before":
        valid = [c for c in merged if c["end"] <= anchor["start"] + RELATION_TOLERANCE]
        distance = lambda c: anchor["start"] - c["end"]
    else:
        return None
    if not valid:
        return None
    top = max(c["score"] for c in valid)
    gap = (1.0 - RELATION_SCORE_RATIO) * abs(top)
    close = [c for c in valid if top - c["score"] <= gap]
    return min(close, key=distance)


# 찾을 장면을 말하지 않은 "~한 뒤의 장면"은 기준 장면 바로 옆을 같은 길이로 잡되, 이 범위(초)로 맞춘다
ADJACENT_MIN_SECONDS = 3.0
ADJACENT_MAX_SECONDS = 10.0


def adjacent_segment(anchor_item: Optional[dict], relation: str, duration: float) -> Optional[dict]:
    """기준 장면의 바로 뒤(after) 또는 앞(before) 구간. 영상 밖으로 나가면 잘라 내고, 남는 길이가 없으면 None."""
    if anchor_item is None or relation not in ("after", "before"):
        return None
    length = min(max(anchor_item["end"] - anchor_item["start"], ADJACENT_MIN_SECONDS), ADJACENT_MAX_SECONDS)
    if relation == "after":
        start, end = anchor_item["end"], min(anchor_item["end"] + length, duration)
    else:
        start, end = max(anchor_item["start"] - length, 0.0), anchor_item["start"]
    if end - start < 0.5:
        return None
    return {"start": start, "end": end, "alternatives": []}


def resolve(item: Optional[dict], anchor_item: Optional[dict] = None, relation: Optional[str] = None) -> Optional[dict]:
    """한 질문의 ReVision 결과를 {"start","end","alternatives"} 또는 None으로 만든다.

    item: ReVision 결과 {"start","end","candidates": [...]} (못 찾았으면 None)
    anchor_item/relation: "…한 뒤/전에" 질문일 때 기준 장면의 결과와 관계("after"|"before")."""
    if relation and anchor_item is None:
        relation = None  # 기준 장면을 못 찾았으면 관계를 무시하고 질문만으로 고른다
    if item is None:
        return None

    merged = merge_candidates(item.get("candidates")) or [{"start": item["start"], "end": item["end"], "score": 0.0}]

    if relation:
        anchor_merged = merge_candidates(anchor_item.get("candidates")) or [{"start": anchor_item["start"], "end": anchor_item["end"], "score": 0.0}]
        picked = pick_related(merged, anchor_merged[0], relation)
        if picked is None:
            return None
        return {"start": picked["start"], "end": picked["end"], "alternatives": []}

    alternatives = [{"start": c["start"], "end": c["end"]} for c in similar_alternatives(merged)]
    # 모델이 고른 구간(item)을 그대로 쓰고, 합친 후보는 대안으로만 쓴다
    return {"start": item["start"], "end": item["end"], "alternatives": [a for a in alternatives if not is_duplicate(a, {"start": item["start"], "end": item["end"]})]}
