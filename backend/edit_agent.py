"""채팅 편집 Agent (LangGraph).

문장 -> Understand(의도) -> SelectClip(대상 클립 id) -> BuildCommand(명령 JSON + 검사) -> 프론트가 적용.
애매하면 Clarify로 되묻고, 삭제처럼 큰 변경은 Confirm에서 interrupt()로 멈춰 승인을 기다린다.
Agent는 편집을 직접 하지 않는다. 편집 상태의 기준은 프론트의 Timeline State이고, clip_list는 요청마다 받는다.
"""
import json
import operator
import re
from typing import Annotated, Any, TypedDict

import httpx
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

MIN_CLIP_SECONDS = 0.5
MESSAGE_LOG_LIMIT = 12  # LLM에 보여 주는 최근 대화 수
YES_WORDS = {"응", "네", "넹", "예", "ㅇㅇ", "ㅇㅋ", "좋아", "그래", "해줘", "해", "삭제해", "ok", "okay", "yes", "y"}
NO_WORDS = {"아니", "아니오", "아니요", "싫어", "취소", "안해", "하지마", "no", "n"}

SUBTITLE_FONTS = ["nanum-gothic", "nanum-gothic-xbold", "gothic-a1", "gothic-a1-black", "plex-kr", "nanum-myeongjo", "black-han-sans", "do-hyeon", "jua", "gowun-dodum", "nanum-pen"]
DELETE_WORDS = re.compile(r"삭제|지워|지우|빼\s*줘|빼줘|빼고|제거|없애|버려|delete|remove|drop", re.IGNORECASE)
CAPTION_REQUEST_WORDS = re.compile(r"자막|달아\s*줘|넣어\s*줘|써\s*줘|해\s*줘")
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

# --- 어느 클립인지: 문장에 실제로 말한 것만 인정한다(LLM이 대신 고르지 않게) ---
ORDINALS = {"첫": 1, "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}
ORDINAL_WORDS = re.compile(r"(첫|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*(번\s*째|째)|(?<![가-힣])(일|이|삼|사|오|육|칠|팔|구|십)\s*번")
ALL_WORDS = re.compile(r"전체|전부|모든|모두|(?<![가-힣])다(?![가-힣])|싹|\ball\b", re.IGNORECASE)
FIRST_WORDS = re.compile(r"첫|맨\s*앞\s*(클립|장면|거)|처음\s*(클립|장면|거)|\bfirst\b", re.IGNORECASE)
LAST_WORDS = re.compile(r"마지막(?!\s*\d+\s*초)|맨\s*(뒤|끝)\s*(클립|장면|거)|\blast\b", re.IGNORECASE)
BACK_WORDS = re.compile(r"그\s*(거|것|클립|장면|부분)|(?<![가-힣])그거|거기|여기|이거|방금|아까|이\s*(클립|장면)|\bthat\b", re.IGNORECASE)
# 클립을 말하지 않아도 전체에 적용하는 편집(자막 위치·꾸미기)
ALL_BY_DEFAULT = {"MOVE_SUBTITLE", "STYLE_SUBTITLE"}

# 문장 전체가 인사·도움 요청·되돌리기일 때만 안내한다("‘안녕’ 자막 달아줘", "2번 속도 되돌려줘"는 편집 요청이다)
# 예전에 한 편집을 가리키는 말. 이런 말이 있을 때만 지난 편집 목록을 LLM에 보여 준다(없는데 보여 주면 예전 편집을 되풀이한다).
HISTORY_WORDS = re.compile(r"아까|전에|이전|예전|처음에|먼저|그때|방금|똑같|같은|같이|마찬가지|처럼|했던|한\s*(거|것|클립|장면)")
EDIT_LOG_LIMIT = 20
FIRST_EDIT_WORDS = re.compile(r"처음에|맨\s*처음|제일\s*먼저|첫\s*번째로")

# 말한 값만 인정한다(LLM이 배속·초를 지어내지 않게)
SPOKEN_SPEED = re.compile(r"(\d|한|두|세|네|다섯)\s*(배|x)|배속\s*(을|를)?\s*\d|원래|보통|정상|기본|절반|반\s*속", re.IGNORECASE)
SPOKEN_SECONDS = re.compile(r"(\d|일|이|삼|사|오|육|칠|팔|구|십|한|두|세|네|다섯|열|반|몇)\s*(초|분|s\b|sec)", re.IGNORECASE)
# 길이를 앞에서 바꾸는지 뒤에서 바꾸는지 말했는지. "맨 뒤 클립"처럼 클립을 가리키는 말은 빼고 본다.
CLIP_POSITION_WORDS = re.compile(r"(맨\s*)?(앞|뒤|끝|처음|마지막|첫)\s*(번\s*째\s*)?(클립|장면|거)")
FRONT_SIDE = re.compile(r"앞|시작|처음|초반|첫\s*\d+\s*초|\b(front|start|beginning)\b", re.IGNORECASE)
BACK_SIDE = re.compile(r"뒤|뒷|끝|후반|마지막\s*\d+\s*초|\b(end|back)\b", re.IGNORECASE)

HELP_WORDS = re.compile(r"^\s*(안녕(하세요)?|하이|hello|hi|help|도움말|사용법)\s*[.!?~]*\s*$|뭐\s*(를\s*)?(할|해\s*줄)\s*수\s*있|무엇을\s*할\s*수\s*있|어떻게\s*(써|사용)", re.IGNORECASE)
UNDO_WORDS = re.compile(r"^\s*(방금\s*(거|것|한\s*거)?\s*)?(되돌려|되돌리기|실행\s*취소|취소|undo)\s*(해|해\s*줘|줘)?\s*[.!]*\s*$", re.IGNORECASE)
EXAMPLES = "예: “2번 클립 2배속”, “1번 끝 3초 잘라줘”, “마지막 클립 삭제”, “3번에 ‘완성!’ 자막 달아줘”"
HELP_REPLY = f"클립의 길이·순서·배속·음소거·삭제와 자막을 편집할 수 있어요. {EXAMPLES}"
UNDO_REPLY = "되돌리기는 화면 위쪽의 되돌리기 버튼(⌘/Ctrl + Z)을 눌러 주세요."
NOTHING_PENDING_REPLY = f"지금 확인할 작업이 없어요. 어떤 편집을 할까요? {EXAMPLES}"


def _which_clip_question(count: int) -> str:
    return f"어느 클립에 적용할까요? 클립 번호를 알려 주세요. (1~{count}번) 예: “2번”, “마지막 클립”, “전체”"


def _parse_clip_answer(text: str) -> dict | None:
    """"어느 클립?"에 대한 답("2번", "마지막 거", "전체")이면 대상으로 바꾼다. 다른 말이면 None."""
    word = re.sub(r"[\s.,!?~]+", "", text.lower())
    word = re.sub(r"^(아|음|어|그럼|그러면)+", "", word)
    tail = r"(클립|장면|거|것)?(에다가|에다|에|으로|로)?(해줘|해주세요|해|적용해줘|적용|부탁해|이요|요)?"
    number = r"(?:클립)?(?:\d+|첫|두|세|네|다섯|여섯|일곱|여덟|아홉|열)(?:번째|번|째)?(?:클립|장면)?"
    if re.fullmatch(rf"{number}(?:(?:이랑|랑|하고|과|와|,)?{number})*{tail}", word):
        values = [int(v) if v.isdigit() else ORDINALS[v] for v in re.findall(r"\d+|첫|두|세|네|다섯|여섯|일곱|여덟|아홉|열", word)]
        return {"kind": "numbers", "value": values, "text": ""}
    for kind, head in (("first", r"(?:맨)?(?:첫|처음|맨앞)(?:번째)?"), ("last", r"(?:맨)?(?:마지막|맨뒤|맨끝)"), ("all", r"(?:클립)?(?:전체|전부|모두|모든클립|다)(?:다)?")):
        if re.fullmatch(rf"{head}{tail}", word):
            return {"kind": kind, "value": None, "text": ""}
    return None


def _says_side(message: str) -> bool:
    rest = CLIP_POSITION_WORDS.sub(" ", message)
    return bool(FRONT_SIDE.search(rest) or BACK_SIDE.search(rest))


def _is_shortening(intent: dict) -> bool:
    seconds = float(intent["seconds"])
    return seconds < 0 if intent["action"] == "ADJUST_END" else seconds > 0


def _side_question(intent: dict) -> str:
    seconds = abs(float(intent["seconds"]))
    amount, total = f"{seconds:g}초", f"{seconds * 2:g}초"
    if _is_shortening(intent):
        return f"앞부분 {amount}를 자를까요, 뒷부분 {amount}를 자를까요? (“앞”, “뒤”, “양쪽”: 앞뒤 {amount}씩, 모두 {total}를 잘라요)"
    return f"앞으로 {amount} 늘릴까요, 뒤로 {amount} 늘릴까요? (“앞”, “뒤”, “양쪽”: 앞뒤 {amount}씩, 모두 {total}를 늘려요)"


def _parse_side_answer(text: str) -> list[str] | None:
    word = re.sub(r"[\s.,!?~]+", "", text.lower())
    word = re.sub(r"^(아|음|어|그럼|그러면)+", "", word)
    tail = r"(쪽|부분)?(에서|에|으로|로|만|을|를)?(\d+(\.\d+)?초)?(씩)?(잘라줘|잘라|줄여줘|줄여|늘려줘|늘려|해줘|해|부탁해|이요|요)?"
    for sides, head in ((["front", "back"], r"(양쪽|앞뒤|둘다|양옆)(다|모두)?"), (["front"], r"(맨)?(앞|앞부분|앞쪽|시작|처음)"), (["back"], r"(맨)?(뒤|뒷부분|뒤쪽|끝|뒷)")):
        if re.fullmatch(rf"{head}{tail}", word):
            return sides
    return None


def _num(value: float) -> str:
    return f"{round(abs(value), 2):g}"


def _length_change(clip: dict, intent: dict) -> float:
    """길이를 intent["length"]초로 맞추려면 늘려야 하는 초(음수면 잘라야 한다). 바꿀 것이 없으면 0.
    "줄여"라고 했는데 이미 더 짧은(또는 "늘려"인데 이미 더 긴) 클립은 건드리지 않는다."""
    change = float(intent["length"]) - (clip["end"] - clip["start"])
    wrong_way = (intent.get("direction") == "shorter" and change > 0) or (intent.get("direction") == "longer" and change < 0)
    return 0.0 if wrong_way or abs(change) < 0.05 else change


def _unchanged_length_reply(ids: list[int], intent: dict, clips: list[dict]) -> str:
    order = [clip["id"] for clip in clips]
    names, _ = _clip_names(ids, order)
    target = f"{_num(intent['length'])}초"
    chosen = [clip for clip in clips if clip["id"] in ids]
    if all(abs(clip["end"] - clip["start"] - intent["length"]) < 0.05 for clip in chosen):
        return f"{names}의 길이는 이미 {target}예요."
    length = f"지금 {_num(chosen[0]['end'] - chosen[0]['start'])}초라서 " if len(chosen) == 1 else ""
    verb, other = ("줄일", "늘려줘") if intent.get("direction") == "shorter" else ("늘릴", "줄여줘")
    return f"{names}의 길이는 {length}{target}로 {verb} 수 없어요. 맞추려면 “{target}로 {other}”라고 해 주세요."


def _length_question(ids: list[int], intent: dict, clips: list[dict]) -> str:
    order = [clip["id"] for clip in clips]
    names, last = _clip_names(ids, order)
    target = f"{_num(intent['length'])}초"
    chosen = [clip for clip in clips if clip["id"] in ids]
    if len(chosen) != 1:
        return f"{names}의 길이를 {target}로 맞출게요. 어느 쪽을 조정할까요? (“앞”, “뒤”, “양쪽”: 필요한 길이를 앞뒤로 반씩)"
    change = _length_change(chosen[0], intent)
    need, ask = ("잘라야", "자를까요") if change < 0 else ("늘려야", "늘릴까요")
    particle = "은" if _batchim(last) else "는"
    return (
        f"{names}{particle} 지금 {_num(chosen[0]['end'] - chosen[0]['start'])}초예요. {target}로 맞추려면 {_num(change)}초를 {need} 해요. "
        f"어느 쪽을 {ask}? (“앞”, “뒤”, “양쪽”: 앞뒤 {_num(change / 2)}초씩)"
    )


def _with_side(intent: dict, side: str) -> dict:
    amount, shorten = abs(float(intent["seconds"])), _is_shortening(intent)
    if side == "front":
        change = {"action": "ADJUST_START", "seconds": amount if shorten else -amount}
    else:
        change = {"action": "ADJUST_END", "seconds": -amount if shorten else amount}
    return {**intent, **change, "ask_side": False}


SHORTEN_WORDS = re.compile(r"자르|잘라|잘라|줄여|줄이|빼|단축|trim|cut|shorten", re.IGNORECASE)
EXTEND_WORDS = re.compile(r"늘려|늘리|연장|길게|extend", re.IGNORECASE)
SECONDS_VALUE = re.compile(r"(\d+(?:\.\d+)?)\s*초")
SPEED_VALUE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:배|x)", re.IGNORECASE)
COPY_WORDS = re.compile(r"똑같|처럼|마찬가지")
LIKE_CLIP = re.compile(r"(\d+)\s*번(?:\s*(?:클립|장면))?\s*(?:처럼|(?:이랑|하고|과|와|랑)\s*(?:똑같|같))")
PAST_TARGET = re.compile(r"(?:한|했던|바꾼|바꿨던|편집한|수정한|자른|잘랐던|줄인)\s*(?:클립|장면|거|것)(?!\s*처럼)")


def _spoken_values(intents: list[dict], message: str) -> list[dict]:
    """문장에 분명히 적힌 값은 LLM의 해석 대신 문장에서 읽는다: 초·배속 숫자, 앞/뒤, 자르기/늘리기."""
    adjusts = [item for item in intents if item.get("action") in ("ADJUST_END", "ADJUST_START")]
    seconds = SECONDS_VALUE.findall(message)
    # 초를 한 번만 말했고 "앞뒤·양쪽·씩"이 아닌데 길이 조절이 여러 개면(문장이 가리키는 클립은 하나일 때) 하나만 남긴다.
    named = [item for item in adjusts if item["target"].get("kind") != "unspecified"]
    if len(adjusts) > 1 and len(seconds) == 1 and not re.search(r"씩|양쪽|앞뒤", message) and all(item["target"] == named[0]["target"] for item in named):
        keep = next((item for item in named or adjusts if item.get("seconds") is not None), (named or adjusts)[0])
        intents = [item for item in intents if item not in adjusts or item is keep]
        adjusts = [keep]
    speeds = [item for item in intents if item.get("action") == "SET_SPEED"]
    speed = SPEED_VALUE.findall(message)
    result = []
    for item in intents:
        if item in speeds and len(speeds) == 1 and len(speed) == 1:
            item = {**item, "speed": float(speed[0])}
        if item in adjusts and len(adjusts) == 1 and len(seconds) == 1:
            rest = CLIP_POSITION_WORDS.sub(" ", message)
            front, back = bool(FRONT_SIDE.search(rest)), bool(BACK_SIDE.search(rest))
            action = "ADJUST_START" if front and not back else "ADJUST_END" if back and not front else item["action"]
            shorten, extend = bool(SHORTEN_WORDS.search(message)), bool(EXTEND_WORDS.search(message))
            if shorten != extend:
                amount = float(seconds[0])
                value = (amount if shorten else -amount) if action == "ADJUST_START" else (-amount if shorten else amount)
                item = {**item, "action": action, "seconds": value}
        result.append(item)
    return result


# "5초로 줄여", "5초 길이로", "5초짜리로", "5초가 되게", "5초만 남겨": 몇 초만큼이 아니라 최종 길이가 몇 초
LENGTH_VALUE = re.compile(
    r"(?:(\d+)\s*분\s*)?(\d+(?:\.\d+)?)\s*초\s*(?:정도\s*)?(?:(?:길이|분량)\s*)?(?:(?:으)?로(?!\s*부터)|짜리|(?:가\s*)?(?:되게|되도록)|만\s*남)"
)
BOTH_SIDES = re.compile(r"양쪽|앞뒤|양\s*옆|반반")
# "처음 5초만 남겨"의 앞/뒤는 남길 쪽이라, 자르는 쪽은 반대다.
KEPT_SIDE = re.compile(r"(앞|처음|초반|시작|뒤|뒷|끝|마지막|후반)\s*(?:부분|쪽)?\s*(?:의\s*)?\d+(?:\.\d+)?\s*초\s*만\s*남")


def _length_side(message: str) -> str | None:
    rest = CLIP_POSITION_WORDS.sub(" ", message)
    if BOTH_SIDES.search(rest):
        return "both"
    if kept := KEPT_SIDE.search(rest):
        return "back" if kept.group(1) in ("앞", "처음", "초반", "시작") else "front"
    front, back = bool(FRONT_SIDE.search(rest)), bool(BACK_SIDE.search(rest))
    return None if front == back else "front" if front else "back"


def _spoken_lengths(intents: list[dict], message: str) -> list[dict]:
    """최종 길이를 말한 길이 조절은 SET_LENGTH로 바꾼다. 바꿀 초는 클립이 정해진 뒤에 계산한다."""
    if re.search(r"옮|지점|시점", message):  # 길이가 아니라 위치를 말한 문장
        return intents
    matches = list(LENGTH_VALUE.finditer(message))
    if not matches:
        return intents
    lengths = [int(m.group(1) or 0) * 60 + float(m.group(2)) for m in matches]
    spans = [m.span() for m in matches]
    amounts = [float(m.group(1)) for m in SECONDS_VALUE.finditer(message) if not any(a <= m.start() < b for a, b in spans)]
    shorten = bool(SHORTEN_WORDS.search(message) or re.search(r"남기|남겨|남김", message))
    extend = bool(EXTEND_WORDS.search(message))
    direction = None if shorten == extend else "shorter" if shorten else "longer"
    side = _length_side(message)

    result, used = [], 0
    for item in intents:
        if item.get("action") not in ("ADJUST_END", "ADJUST_START"):
            result.append(item)
            continue
        said = abs(float(item["seconds"])) if isinstance(item.get("seconds"), (int, float)) else None
        if amounts and (said not in lengths or said in amounts):  # "1번 5초로, 2번 3초 잘라": 만큼을 말한 쪽은 그대로
            result.append(item)
            continue
        length = said if said in lengths else lengths[min(used, len(lengths) - 1)]
        used += 1
        result.append({**item, "action": "SET_LENGTH", "length": length, "seconds": None, "direction": direction, "side": side, "ask_side": side is None})
    return result


def _referenced_edit(message: str, edit_log: list[dict], clip_list: list[dict]) -> int | None:
    """"처음에 한 것", "3번처럼", "아까 2배속한 거"가 가리키는 지난 편집의 번호(1부터). 모르면 None."""
    if not edit_log:
        return None
    if FIRST_EDIT_WORDS.search(message):
        return 1

    def latest(matches) -> int | None:
        return next((index for index in range(len(edit_log), 0, -1) if any(matches(c) for c in edit_log[index - 1]["commands"])), None)

    if like := LIKE_CLIP.search(message):
        number = int(like.group(1))
        return latest(lambda c: c["clip_id"] == clip_list[number - 1]["id"]) if 1 <= number <= len(clip_list) else None
    if done := re.search(r"(\d+(?:\.\d+)?)\s*배속?\s*(?:으로\s*)?(?:한|했던|바꾼|바꿨던)", message):
        return latest(lambda c: c["type"] == "SET_SPEED" and c["speed"] == float(done.group(1)))
    if re.search(r"음소거\s*(?:한|했던)", message):
        return latest(lambda c: c["type"] == "SET_MUTED" and c["muted"])
    if re.search(r"자른|잘랐던|줄인", message):
        return latest(lambda c: c["type"] == "SET_RANGE")
    return None


def _follow_history(intents: list[dict], message: str, edit_log: list[dict], clip_list: list[dict]) -> list[dict]:
    """지난 편집을 가리키는 말을 코드로 확정한다."""
    number = _referenced_edit(message, edit_log, clip_list)
    if number is None:
        return intents
    past = {"kind": "history", "value": number, "text": ""}
    # "처음에 바꾼 클립 음소거": 지난 편집의 클립이 대상
    if PAST_TARGET.search(message) and not COPY_WORDS.search(message):
        return [{**item, "target": past} for item in intents]
    # "3번도 아까처럼 똑같이": 새 값을 말하지 않았으면 지난 편집(배속·음소거)을 말한 클립에 그대로 한다
    if COPY_WORDS.search(message) and not (SPEED_VALUE.search(message) or SECONDS_VALUE.search(message) or "음소거" in message):
        rest = LIKE_CLIP.sub(" ", message)
        numbers = [int(value) for value in re.findall(r"(\d+)\s*번", rest)]
        copies = {}
        for command in edit_log[number - 1]["commands"]:
            if command["type"] in ("SET_SPEED", "SET_MUTED"):
                copies[command["type"]] = {"action": command["type"], "speed": command.get("speed"), "muted": command.get("muted")}
        if numbers and copies:
            target = {"kind": "numbers", "value": numbers, "text": ""}
            return [{**copy, "target": target, "with": None} for copy in copies.values()]
    return intents


def _grounded_values(intent: dict, message: str, refers_back: bool) -> dict:
    """문장에 없는 배속·초는 지운다(되묻게 한다). 앞/뒤를 말하지 않은 길이 조절은 표시해 둔다."""
    if refers_back:  # "아까처럼"은 값을 지난 편집에서 가져온다
        return intent
    action = intent.get("action")
    if action == "SET_SPEED" and not SPOKEN_SPEED.search(message):
        return {**intent, "speed": None}
    if action in ("ADJUST_END", "ADJUST_START"):
        if not SPOKEN_SECONDS.search(message):
            return {**intent, "seconds": None}
        return {**intent, "ask_side": intent.get("seconds") is not None and not _says_side(message)}
    return intent


def _grounded_target(target: dict, message: str, refers_back: bool) -> dict:
    """LLM이 고른 대상이 문장에 근거가 없으면 '말하지 않음'으로 바꾼다.
    "아까 2배속한 클립"처럼 지난 편집을 가리키면 번호가 문장에 없으므로 LLM의 선택을 따른다."""
    if refers_back:
        return target
    kind = target.get("kind")
    if kind == "number":
        value = target.get("value")
        spoken = re.search(rf"(?<![\d.]){value}(?![\d.]|\s*(?:초|배|x|%|퍼))", message) or ORDINAL_WORDS.search(message)
    elif kind == "all":
        spoken = ALL_WORDS.search(message)
    elif kind == "first":
        spoken = FIRST_WORDS.search(message)
    elif kind == "last":
        spoken = LAST_WORDS.search(message)
    elif kind == "last_edited":
        spoken = BACK_WORDS.search(message)
    elif kind == "history":
        spoken = False
    else:
        return target
    return target if spoken else {"kind": "unspecified", "value": None, "text": ""}

UNDERSTAND_PROMPT = """You turn a Korean (or English) video-editing request into structured edit intents.
The user edits a list of highlight clips. Clips are numbered 1..N in timeline order.

Actions (fill only the fields each action needs, null for the rest):
- ADJUST_END   seconds: the end of the clip moves by this many seconds (negative = trim/shorten, positive = extend)
- ADJUST_START seconds: the start moves (positive = trim from the front, negative = extend earlier)
- SET_SPEED    speed: playback speed (1 = normal, "2배속" = 2)
- SET_MUTED    muted: true/false
- MOVE         move_to: "first", "last", or a 1-based position as a string like "2"
- SWAP         with: the other clip (same shape as target); swaps the positions of target and with
- DELETE
- ADD_SUBTITLE        text: caption text, attached to the target clip for its whole length ("클립 2에 '진짜 맛있겠다' 자막 달아줘")
- SET_SUBTITLE_TEXT   text: replace the caption text of the target clip
- DELETE_SUBTITLE     remove the caption of the target clip
- MOVE_SUBTITLE       vertical and/or horizontal: where the caption sits ("자막 위로 올려줘" -> vertical=top, "가운데" -> middle)
- STYLE_SUBTITLE      size_factor (e.g. 1.3 for "더 크게", 0.8 for "작게"), color (hex like "#FFD400"), box (true = dark box behind text), font

Target kinds: number ("클립 2", "두 번째" -> number=2), first, last ("마지막 장면"), last_edited ("그 장면", "방금 수정한 부분", "그거"),
description ("끓이는 장면": copy the user's words into text), all ("전체", "모든 클립"), history (the clip(s) of an entry in "Earlier edits": number = that entry's #, e.g. "아까 음소거한 클립", "처음에 바꾼 거"),
unspecified (the request names no clip at all).
Never guess which clip: if no clip is named, use unspecified and still output the intent. The program decides which clip it means.

Rules:
- One sentence may contain several edits: output one intent per edit, in the order said.
- Numbers refer to the numbering at the moment the user speaks; do not renumber after a MOVE or SWAP.
- Only the last "Request" is to be executed. Earlier conversation and "Earlier edits" are context for resolving words, and those edits are already done: repeat one only when the user asks to ("아까처럼", "똑같이"), as new intents with the same action and values on the clips named now.
- "N초로 줄여/늘려/맞춰" says the final length of the clip, not an amount: still output ADJUST_END with seconds N; the program computes the change.
- If the amount (speed or seconds) is not said, leave it null. If it is not said whether to shorten or extend from the front or the back, still output ADJUST_END; the program asks.
- A missing clip, side or amount is not a reason to drop the intent when the action is clear. Never guess a missing destination, amount or text (e.g. "자막 옮겨줘" without where): output no intents and ask in "unclear".
- A swap is ONE SWAP intent. Never output the mirrored swap (A with B and B with A) or the same edit twice.
- Only output edits the user actually asked for. Do not add extra intents.
- If the request is not an edit, or an action/amount/target cannot be determined, output no intents and put a short Korean clarifying question in "unclear".
- "Last edited" in the input lists the clips the previous request changed. Use target kind last_edited when the request points back at them: "거기", "여기", "그 장면", "방금 그거", "그 클립", "거기에", or "also/too" phrasing such as "자막도 달아줘" / "그리고 자막도" with no clip named.
- When the user answers a clarifying question, combine the answer with the earlier request in the conversation (e.g. earlier "그 장면에 자막 달아줘" + answer "맛있겠다" -> ADD_SUBTITLE text "맛있겠다" on last_edited).
- Output a DELETE only when the user clearly says to delete/remove ("삭제", "지워", "빼줘"). Moving, swapping or trimming is never a delete.
- Use the recent conversation to resolve short replies such as "2번" or "마지막 거".

Examples (intents only):
- "클립 1이랑 3 위치 바꿔줘" -> exactly one intent: SWAP target number 1, with number 3.
- "클립 2를 맨 뒤로" -> one MOVE intent, move_to "last".
- "클립 2 끝 10초 잘라줘" -> one ADJUST_END with seconds -10.
- "클립 2 1초 늘려줘" -> one ADJUST_END with seconds 1.
- "클립 2를 5초로 줄여줘" -> one ADJUST_END with seconds 5, target number 2.
- "클립 1 삭제하고 클립 2 2배속" -> DELETE (target 1) and SET_SPEED (target 2, speed 2).
- "거기에 '맛있겠다' 자막 달아줘" -> one ADD_SUBTITLE, target last_edited, text "맛있겠다".
- "자막도 달아줘 '시작'" -> one ADD_SUBTITLE, target last_edited, text "시작".
- "그 장면에 자막 달아줘" (no wording given) -> no intents, unclear "자막에 어떤 문구를 넣을까요?".
- "끓이는 장면 2배속" -> one SET_SPEED, target description, text "끓이는 장면". A scene described by its content is a named clip, not unspecified.
- "3배속 해줘" -> one SET_SPEED with speed 3, target unspecified.
- "클립 5초 줄여줘" -> one ADJUST_END with seconds -5, target unspecified, unclear null (the program asks which clip and which side).
- Earlier edits '#1 "2번 2배속" -> clip 2 SET_SPEED {"speed": 2.0}', request "아까 2배속한 클립 음소거" -> SET_MUTED, target history number 1.
- Same earlier edits, request "3번도 처음에 한 것처럼 똑같이" -> SET_SPEED speed 2, target number 3.
- "자막 위로 올려줘" -> one MOVE_SUBTITLE, target unspecified, vertical top ("위/아래/가운데/왼쪽/오른쪽" is a given destination).
"""

_TARGET_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "number", "text"],
    "properties": {
        "kind": {"type": "string", "enum": ["number", "first", "last", "last_edited", "history", "description", "all", "unspecified"]},
        "number": {"type": ["integer", "null"]},
        "text": {"type": ["string", "null"]},
    },
}
UNDERSTAND_SCHEMA = {
    "name": "edit_intents",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["intents", "unclear"],
        "properties": {
            "intents": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["action", "target", "seconds", "speed", "muted", "move_to", "with", "text", "vertical", "horizontal", "size_factor", "color", "box", "font"],
                    "properties": {
                        "action": {"type": "string", "enum": ["ADJUST_END", "ADJUST_START", "SET_SPEED", "SET_MUTED", "MOVE", "SWAP", "DELETE", "ADD_SUBTITLE", "SET_SUBTITLE_TEXT", "DELETE_SUBTITLE", "MOVE_SUBTITLE", "STYLE_SUBTITLE"]},
                        "target": _TARGET_SCHEMA,
                        "seconds": {"type": ["number", "null"]},
                        "speed": {"type": ["number", "null"]},
                        "muted": {"type": ["boolean", "null"]},
                        "move_to": {"type": ["string", "null"]},
                        "with": {"anyOf": [_TARGET_SCHEMA, {"type": "null"}]},
                        "text": {"type": ["string", "null"]},
                        "vertical": {"type": ["string", "null"], "enum": ["top", "middle", "bottom", None]},
                        "horizontal": {"type": ["string", "null"], "enum": ["left", "center", "right", None]},
                        "size_factor": {"type": ["number", "null"]},
                        "color": {"type": ["string", "null"]},
                        "box": {"type": ["boolean", "null"]},
                        "font": {"type": ["string", "null"], "enum": SUBTITLE_FONTS + [None]},
                    },
                },
            },
            "unclear": {"type": ["string", "null"]},
        },
    },
}


def _normalize_target(raw: dict | None) -> dict | None:
    if not isinstance(raw, dict):
        return None
    return {"kind": raw.get("kind"), "value": raw.get("number", raw.get("value")), "text": raw.get("text") or ""}


class EditState(TypedDict, total=False):
    message_log: Annotated[list[dict], operator.add]  # 계속 쌓임
    clip_list: list[dict]  # 요청마다 프론트의 최신 목록으로 덮어씀
    video_duration: float
    request: list[dict]  # 이번 요청의 편집 의도
    unclear: str | None
    target_clip: list[Any]  # 의도마다 해석된 클립 id 목록 (애매하면 None)
    last_edited: list[int]  # 다음 요청까지 유지
    commands: list[dict]
    reply: str
    needs_confirm: bool
    question: str | None
    pending: list[dict] | None  # 클립이나 앞/뒤를 몰라서 보류한 편집. 다음 답을 받아 이어서 적용한다
    edit_log: Annotated[list[dict], operator.add]  # 지금까지 적용한 편집(오래된 것부터)
    notice: bool  # 되묻는 게 아니라 안내만 한 답(다음 문장의 해석에 영향을 주지 않는다)


def _batchim(number: int) -> bool:
    """번호를 읽을 때 받침으로 끝나는지(일·삼·육·칠·팔·십)."""
    return number % 10 in {0, 1, 3, 6, 7, 8}


def _eul(number: int) -> str:
    return "을" if _batchim(number) else "를"


def _clip_names(ids: list[int], order: list[int]) -> tuple[str, int]:
    """'클립 2', '클립 1, 3', '모든 클립'과 마지막 번호(조사용)."""
    numbers = sorted(order.index(i) + 1 for i in ids if i in order)
    if not numbers:
        return "클립", 0
    if len(numbers) == len(order) and len(order) > 1:
        return "모든 클립", 1  # "클립"은 ㅂ 받침이라 을/과를 받침 쪽으로 쓴다
    return "클립 " + ", ".join(str(n) for n in numbers), numbers[-1]


def _mmss(value: float) -> str:
    total = int(round(value))
    return f"{total // 60}:{total % 60:02d}"


def describe_commands(commands: list[dict], clip_list: list[dict]) -> str:
    """적용한 편집을 사용자가 말한 방식(클립 번호는 말한 시점 기준)으로 설명한다."""
    order = [clip["id"] for clip in clip_list]
    ranges = {clip["id"]: (clip["start"], clip["end"]) for clip in clip_list}
    sentences: list[str] = []
    groups: dict[str, list[int]] = {}  # 같은 내용의 편집은 클립을 묶어서 한 문장으로

    def add(key: str, clip_id: int) -> None:
        groups.setdefault(key, []).append(clip_id)

    def seconds(value: float) -> str:
        value = abs(value)
        return f"{value:g}초"

    vertical_ko = {"top": "위", "middle": "가운데", "bottom": "아래"}
    horizontal_ko = {"left": "왼쪽", "center": "가운데", "right": "오른쪽"}
    horizontal_to = {"left": "왼쪽으로", "center": "가운데로", "right": "오른쪽으로"}
    vertical_to = {"top": "위로", "middle": "가운데로", "bottom": "아래로"}

    # 앞과 뒤를 따로 바꿔도(“양쪽”) 클립마다 마지막 결과 하나로 설명한다.
    last_range = {command["clip_id"]: index for index, command in enumerate(commands) if command["type"] == "SET_RANGE"}
    for index, command in enumerate(commands):
        kind, clip_id = command["type"], command["clip_id"]
        if kind == "SET_RANGE" and last_range[clip_id] != index:
            continue
        if kind == "SET_RANGE":
            old_start, old_end = ranges[clip_id]
            ranges[clip_id] = (command["start"], command["end"])
            d_start, d_end = command["start"] - old_start, command["end"] - old_end
            both = abs(d_start) > 1e-6 and abs(d_end) > 1e-6
            even = both and abs(d_start + d_end) < 0.01
            length = f"길이 {_num(command['end'] - command['start'])}초"
            if "length" in command:
                cut = d_start - d_end > 0
                sides = [f"{name} {_num(diff)}초" for name, diff in (("앞", d_start), ("뒤", d_end)) if abs(diff) > 1e-6]
                where = f"앞뒤 {_num(d_start)}초씩" if even else ", ".join(sides)
                add(f"길이를 {_num(command['length'])}초로 맞췄어요 ({where} {'잘라냄' if cut else '늘림'})", clip_id)
            elif even:
                add(f"앞뒤를 {_num(d_start)}초씩 {'줄였어요' if d_start > 0 else '늘렸어요'} ({length})", clip_id)
            elif both:
                add(f"구간을 {_mmss(command['start'])}~{_mmss(command['end'])}로 조정했어요 ({length})", clip_id)
            elif abs(d_end) > 1e-6:
                add(f"끝을 {seconds(d_end)} {'늘렸어요' if d_end > 0 else '줄였어요'}", clip_id)
            elif abs(d_start) > 1e-6:
                add(f"시작을 {seconds(d_start)} {'줄였어요' if d_start > 0 else '앞으로 늘렸어요'}", clip_id)
        elif kind == "SET_SPEED":
            add("기본 속도로 바꿨어요" if command["speed"] == 1 else f"{command['speed']:g}배속으로 바꿨어요", clip_id)
        elif kind == "SET_MUTED":
            add("음소거했어요" if command["muted"] else "음소거를 풀었어요", clip_id)
        elif kind == "MOVE":
            position = command["to_index"] + 1
            add("맨 앞으로 옮겼어요" if position == 1 else "맨 뒤로 옮겼어요" if position == len(order) else f"{position}번째로 옮겼어요", clip_id)
            order.remove(clip_id)
            order.insert(command["to_index"], clip_id)
        elif kind == "SWAP":
            a, b = order.index(clip_id) + 1, order.index(command["with_clip_id"]) + 1
            sentences.append(f"클립 {a}{'과' if _batchim(a) else '와'} 클립 {b}의 위치를 바꿨어요.")
            i, j = order.index(clip_id), order.index(command["with_clip_id"])
            order[i], order[j] = order[j], order[i]
        elif kind == "DELETE":
            add("삭제했어요", clip_id)
        elif kind == "ADD_SUBTITLE":
            add(f"“{command['text']}” 자막을 달았어요", clip_id)
        elif kind == "SET_SUBTITLE_TEXT":
            add(f"자막 문구를 “{command['text']}”(으)로 바꿨어요", clip_id)
        elif kind == "DELETE_SUBTITLE":
            add("자막을 지웠어요", clip_id)
        elif kind == "MOVE_SUBTITLE":
            vertical, horizontal = command.get("vertical"), command.get("horizontal")
            where = f"{vertical_ko[vertical]} {horizontal_to[horizontal]}" if vertical and horizontal else vertical_to[vertical] if vertical else horizontal_to[horizontal]
            add(f"자막을 {where} 옮겼어요", clip_id)
        elif kind == "STYLE_SUBTITLE":
            parts = []
            if "size_factor" in command:
                parts.append(("글씨 크기를", "크기"))
            if "color" in command:
                parts.append(("글씨 색을", "색"))
            if "box" in command:
                parts.append(("배경 박스를", "박스"))
            if "font" in command:
                parts.append(("글꼴을", "글꼴"))
            if len(parts) == 1:
                add(f"자막 {parts[0][0]} 바꿨어요", clip_id)
            else:
                add(f"자막 {', '.join(name for _, name in parts)}{'을' if parts[-1][1] in ('색', '글꼴') else '를'} 바꿨어요", clip_id)

    # 편집을 말한 순서대로 문장으로 만든다. 클립 번호는 말한 시점 기준이므로 시작 순서(order0)로 센다.
    order0 = [clip["id"] for clip in clip_list]
    for action, ids in groups.items():
        names, last = _clip_names(list(dict.fromkeys(ids)), order0)
        if action.startswith("“") or action.startswith("자막"):
            # 자막 문장: "클립 2에 “…” 자막을 달았어요" / "클립 2 자막을 위로 옮겼어요"
            if action.startswith("“"):
                quote, rest = action.split("” ", 1)
                sentences.append(f"{names}에 {quote}” {rest}.")
            else:
                sentences.append(f"{names} {action}." if not action.startswith("자막 문구") else f"{names}의 {action}.")
        elif action.startswith(("끝을", "시작을", "구간을", "앞뒤를", "길이를")):
            sentences.append(f"{names} {action}.")
        elif action in ("삭제했어요", "음소거했어요", "음소거를 풀었어요") or action.endswith("옮겼어요"):
            sentences.append(f"{names}{_eul(last)} {action}.")
        else:
            sentences.append(f"{names}{_eul(last)} {action}.")
    return " ".join(sentences) or f"편집 {len(commands)}건을 적용했어요."


def _history_lines(edit_log: list[dict], clips: list[dict], first_only: bool = False) -> str:
    """지난 편집을 지금의 클립 번호로 적는다. 번호(#)는 편집한 순서.
    "처음에 한 것"은 LLM이 다른 항목을 고르지 않게 첫 편집만 보여 준다."""
    number = {clip["id"]: index for index, clip in enumerate(clips, 1)}
    lines = []
    entries = list(enumerate(edit_log, 1))
    for index, entry in entries[:1] if first_only else entries[-EDIT_LOG_LIMIT:]:
        edits = []
        for command in entry["commands"]:
            where = f"clip {number[command['clip_id']]}" if command["clip_id"] in number else "deleted clip"
            values = {key: value for key, value in command.items() if key not in ("type", "clip_id", "with_clip_id")}
            edits.append(f"{where} {command['type']} {json.dumps(values, ensure_ascii=False)}")
        lines.append(f"#{index} \"{entry['request']}\" -> " + "; ".join(edits))
    return "\n".join(lines)


def _clip_summary(clip: dict, index: int) -> str:
    label = clip.get("title") or clip.get("scenario") or ""
    return (
        f"clip {index}: \"{label}\" {clip['start']:.1f}s~{clip['end']:.1f}s "
        f"speed={clip.get('speed', 1)} muted={clip.get('muted', False)}"
        + (f" caption=\"{clip['subtitle']}\"" if clip.get("subtitle") else "")
    )


async def _call_llm(settings: dict, system: str, user: str, schema: dict | None = None) -> dict:
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {settings['api_key']}"},
            json={
                "model": settings["model"],
                "temperature": 0,
                "response_format": {"type": "json_schema", "json_schema": schema} if schema else {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
        )
    response.raise_for_status()
    return json.loads(response.json()["choices"][0]["message"]["content"])


GENERIC_WORDS = ("장면", "부분", "구간", "클립", "영상", "scene", "part", "clip")


def _bigrams(text: str) -> set[str]:
    text = text.lower()
    for word in GENERIC_WORDS:  # 모든 클립에 흔한 말은 구분에 도움이 안 된다
        text = text.replace(word, " ")
    compact = re.sub(r"\s+", "", text)
    return {compact[i : i + 2] for i in range(len(compact) - 1)} or ({compact} if compact else set())


def _describe_matches(text: str, clips: list[dict]) -> list[dict]:
    """설명으로 클립 찾기: 글자 2개 단위 겹침이 가장 큰 클립. 동점이면 모두 돌려준다(되묻기용)."""
    query = _bigrams(text)
    scored = []
    for clip in clips:
        label = _bigrams(f"{clip.get('scenario', '')} {clip.get('title') or ''}")
        scored.append((len(query & label) / len(query) if query else 0, clip))
    best = max((score for score, _ in scored), default=0)
    if best < 0.3:
        return []
    return [clip for score, clip in scored if score >= best - 1e-9]


def _log_entry(state: EditState) -> dict:
    said = [item["content"] for item in state.get("message_log", []) if item.get("role") == "user"]
    return {"request": said[-1] if said else "", "commands": state["commands"]}


def make_graph(settings: dict):
    """settings: {"api_key": str, "model": str}"""

    async def understand(state: EditState) -> dict:
        clips = state["clip_list"]
        log = state.get("message_log", [])[-MESSAGE_LOG_LIMIT:]
        # 직전 요청에 이어서 처리하지 않고 이번 문장만 따른다. 지난 대화는 직전에 되물은 질문에 대한 답일 때만 보여 준다.
        # ("그 장면" 같은 지시어는 대화가 아니라 last_edited로 해석한다.)
        previous = log[-2] if len(log) >= 2 else None
        answering_question = bool(previous and previous.get("kind") == "clarify")
        message = log[-1]["content"]
        pending = state.get("pending")
        # 보류한 편집의 답은 아래에서 직접 읽는다. 답이 아니면 새 요청이므로 앞 문장을 LLM에 보여 주지 않는다(되풀이 방지).
        if pending:
            answering_question, history = False, ""
        fresh = {"pending": None, "notice": False}

        def notice(reply: str) -> dict:
            return {**fresh, "request": [], "unclear": reply, "notice": True}

        if pending:
            if any(item.get("waiting") for item in pending):
                answer = _parse_clip_answer(message)
                if answer:
                    filled = [{**item, "target": answer} if item.get("waiting") else item for item in pending]
                    return {**fresh, "request": filled, "unclear": None}
            elif sides := _parse_side_answer(message):
                def answered(item: dict) -> list[dict]:
                    if not item.get("ask_side"):
                        return [item]
                    if item.get("action") == "SET_LENGTH":
                        return [{**item, "side": "both" if len(sides) == 2 else sides[0], "ask_side": False}]
                    return [_with_side(item, side) for side in sides]

                filled = [new for item in pending for new in answered(item)]
                return {**fresh, "request": filled, "unclear": None}
            if _interpret_answer(message) is False:
                return notice("취소했어요. 아무것도 바꾸지 않았어요.")
        if HELP_WORDS.search(message):
            return notice(HELP_REPLY)
        if UNDO_WORDS.search(message):
            return notice(UNDO_REPLY)
        if not answering_question and _interpret_answer(message) is not None:
            return notice(NOTHING_PENDING_REPLY)
        history = "\n".join(f"{item['role']}: {item['content']}" for item in log[-3:-1]) if answering_question else ""
        edited_numbers = [i + 1 for i, clip in enumerate(clips) if clip["id"] in state.get("last_edited", [])]
        last_edited_text = ("clip " + ", ".join(map(str, edited_numbers))) if edited_numbers else "none"
        refers_back = bool(state.get("edit_log")) and bool(HISTORY_WORDS.search(message))
        earlier = _history_lines(state["edit_log"], clips, bool(FIRST_EDIT_WORDS.search(message))) if refers_back else ""
        user = (
            "Clips:\n" + "\n".join(_clip_summary(clip, i + 1) for i, clip in enumerate(clips))
            + (f"\n\nEarlier edits:\n{earlier}" if earlier else "")
            + f"\n\nLast edited: {last_edited_text}"
            + f"\n\nRecent conversation:\n{history or '(none)'}\n\nRequest: {log[-1]['content']}"
        )
        try:
            data = await _call_llm(settings, UNDERSTAND_PROMPT, user, UNDERSTAND_SCHEMA)
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as error:
            print(f"[chat-edit] 의도 해석 실패: {error}")
            return {**fresh, "request": [], "unclear": f"요청을 이해하지 못했어요. 다시 말씀해 주시겠어요? {EXAMPLES}"}

        print(f"[chat-edit] {log[-1]['content']!r} -> {json.dumps(data, ensure_ascii=False)}")
        intents = data.get("intents") if isinstance(data.get("intents"), list) else []
        intents = [
            {**item, "target": _normalize_target(item.get("target")), "with": _normalize_target(item.get("with")), "to": item.get("move_to")}
            for item in intents
            if isinstance(item, dict) and isinstance(item.get("target"), dict)
        ]
        # 같은 교환을 뒤집어 한 번 더 내는 경우(A↔B, B↔A)를 막는다. 그대로 적용하면 교환이 취소된다.
        seen_swaps: set[frozenset] = set()
        unique = []
        for item in intents:
            if item.get("action") == "SWAP":
                pair = frozenset(json.dumps(ref, sort_keys=True, ensure_ascii=False) for ref in (item["target"], item["with"]))
                if pair in seen_swaps:
                    continue
                seen_swaps.add(pair)
            unique.append(item)
        # 삭제는 되돌리기 어려운 변경이라, 사용자가 삭제를 뜻하는 말을 했을 때만 인정한다(LLM이 엉뚱하게 끼워 넣는 경우가 있다).
        if not DELETE_WORDS.search(log[-1]["content"]):
            unique = [item for item in unique if item.get("action") != "DELETE"]
        # 되물은 질문에 답하는 중이면 대상이 앞 문장에 있으므로 그대로 둔다.
        if not answering_question:
            unique = [
                _grounded_values({**item, "target": _grounded_target(item["target"], message, refers_back)}, message, refers_back) for item in unique
            ]
        if refers_back:
            unique = _follow_history(unique, log[-1]["content"], state["edit_log"], clips)
        if not answering_question:
            unique = _spoken_lengths(_spoken_values(unique, log[-1]["content"]), log[-1]["content"])
        # LLM이 클립마다 하나씩 낸 편집은, 근거 없는 대상을 지우고 나면 똑같아진다. 한 번만 남긴다.
        intents = [item for index, item in enumerate(unique) if item not in unique[:index]]
        unclear = data.get("unclear") if isinstance(data.get("unclear"), str) else None
        if not intents:
            unclear = unclear or f"어떤 편집을 할지 알려 주시겠어요? {EXAMPLES}"
        return {**fresh, "request": intents, "unclear": unclear}

    def route_after_understand(state: EditState) -> str:
        return "Clarify" if not state["request"] else "SelectClip"

    def _resolve(ref: dict, state: EditState) -> tuple[list[int] | None, str | None]:
        """대상 표현 하나를 클립 id 목록으로. 못 찾으면 (None, 되묻는 말)."""
        clips = state["clip_list"]
        kind = ref.get("kind")
        if kind == "all":
            return [clip["id"] for clip in clips], None
        if kind == "first":
            return [clips[0]["id"]], None
        if kind == "last":
            return [clips[-1]["id"]], None
        if kind == "history":
            log = state.get("edit_log", [])
            number = ref.get("value")
            entry = log[number - 1] if isinstance(number, int) and 1 <= number <= len(log) else None
            changed = [command["clip_id"] for command in entry["commands"]] if entry else []
            alive = [clip["id"] for clip in clips if clip["id"] in changed]
            return (alive, None) if alive else (None, "어느 장면을 말씀하시는지 클립 번호로 알려 주시겠어요?")
        if kind == "ids":
            alive = [clip["id"] for clip in clips if clip["id"] in ref.get("value", [])]
            return (alive, None) if alive else (None, "어느 장면인지 알려 주시겠어요?")
        if kind == "numbers":
            numbers = ref.get("value") or []
            wrong = [n for n in numbers if not 1 <= n <= len(clips)]
            if wrong or not numbers:
                return None, f"클립 {wrong[0] if wrong else ''}번은 없어요. 현재 클립은 1~{len(clips)}번이에요."
            return [clips[n - 1]["id"] for n in dict.fromkeys(numbers)], None
        if kind == "number":
            try:
                number = int(ref.get("value"))
            except (TypeError, ValueError):
                return None, "몇 번 클립인지 알려 주시겠어요?"
            if not 1 <= number <= len(clips):
                return None, f"클립 {number}번은 없어요. 현재 클립은 1~{len(clips)}번이에요."
            return [clips[number - 1]["id"]], None
        if kind == "last_edited":
            alive = [clip_id for clip_id in state.get("last_edited", []) if any(c["id"] == clip_id for c in clips)]
            if not alive:
                return None, "어느 장면을 말씀하시는지 알려 주시겠어요? (방금 편집한 장면이 없어요)"
            return alive, None
        if kind == "description":
            matches = _describe_matches(str(ref.get("text", "")), clips)
            if not matches:
                return None, f"“{ref.get('text', '')}”에 해당하는 장면을 찾지 못했어요. 클립 번호로 알려 주시겠어요?"
            if len(matches) > 1:
                numbers = ", ".join(str(clips.index(clip) + 1) for clip in matches)
                return None, f"“{ref.get('text', '')}”에 해당할 수 있는 장면이 여러 개예요 (클립 {numbers}). 어느 것인가요?"
            return [matches[0]["id"]], None
        return None, "어느 장면인지 알려 주시겠어요?"

    def _resolve_unspecified(intent: dict, state: EditState, previous: list[int] | None) -> list[int] | None:
        """클립을 말하지 않았을 때: 같은 문장의 앞 대상 → (자막 꾸미기는 전체) → 직전에 편집한 클립 → 클립이 하나면 그것."""
        ids = [clip["id"] for clip in state["clip_list"]]
        if previous:
            return previous
        if intent.get("action") in ALL_BY_DEFAULT:
            return ids
        recent = [clip_id for clip_id in state.get("last_edited", []) if clip_id in ids]
        if recent:
            return recent
        return ids if len(ids) == 1 else None

    async def select_clip(state: EditState) -> dict:
        targets: list[Any] = []
        previous: list[int] | None = None  # 같은 문장에서 앞 편집이 가리킨 클립
        for position, intent in enumerate(state["request"]):
            if intent["target"].get("kind") == "unspecified":
                ids, question = _resolve_unspecified(intent, state, previous), None
                if ids is None:
                    # 아직 못 정한 편집만 표시해 두고, 다음 답으로 클립을 받는다.
                    waiting = [{**item, "waiting": item["target"].get("kind") == "unspecified"} for item in state["request"]]
                    return {"target_clip": [], "unclear": _which_clip_question(len(state["clip_list"])), "pending": waiting}
            else:
                ids, question = _resolve(intent["target"], state)
            if ids is None:
                # 없는 번호를 답한 경우에는 보류한 편집을 계속 들고 있는다.
                keep = state["request"] if intent.get("waiting") else None
                return {"target_clip": [], "unclear": question, "pending": keep}
            previous = ids
            extra = None
            if intent.get("action") == "SWAP":
                extra, question = _resolve(intent.get("with") or {}, state)
                if extra is None:
                    return {"target_clip": [], "unclear": question}
            targets.append({"ids": ids, "with": extra})
        clips = state["clip_list"]
        for intent, target in zip(state["request"], targets):
            changing = target["ids"]
            if intent.get("action") == "SET_LENGTH":
                changing = [clip["id"] for clip in clips if clip["id"] in target["ids"] and _length_change(clip, intent)]
                if not changing:
                    if len(state["request"]) == 1:
                        return {"target_clip": [], "unclear": _unchanged_length_reply(target["ids"], intent, clips), "notice": True}
                    continue
            if intent.get("ask_side"):
                # 클립은 정해졌으니 고정해 두고 앞/뒤만 묻는다.
                held = [{**item, "waiting": False, "target": {"kind": "ids", "value": chosen["ids"]}} for item, chosen in zip(state["request"], targets)]
                question = _length_question(changing, intent, clips) if intent.get("action") == "SET_LENGTH" else _side_question(intent)
                return {"target_clip": [], "unclear": question, "pending": held}
        return {"target_clip": targets, "unclear": None}

    def route_after_select(state: EditState) -> str:
        return "Clarify" if state.get("unclear") else "BuildCommand"

    async def build_command(state: EditState) -> dict:
        # 대상은 말한 시점의 클립 id로 이미 고정돼 있다. 이후 의도는 앞 의도가 반영된 가상 목록에서 검사한다.
        clips = {clip["id"]: dict(clip) for clip in state["clip_list"]}
        order = [clip["id"] for clip in state["clip_list"]]
        duration = float(state.get("video_duration") or 0)
        commands: list[dict] = []
        touched: list[int] = []

        def label(clip_id: int) -> str:
            clip = clips[clip_id]
            return f"클립 {order.index(clip_id) + 1}" if clip_id in order else str(clip.get("scenario", clip_id))

        def overlaps_other(clip_id: int, start: float, end: float) -> bool:
            old = clips[clip_id]
            for other_id, other in clips.items():
                if other_id == clip_id or other_id not in order:
                    continue
                now = start < other["end"] and end > other["start"]
                before = old["start"] < other["end"] and old["end"] > other["start"]
                if now and not before:
                    return True
            return False

        for intent, target in zip(state["request"], state["target_clip"]):
            action = intent.get("action")
            for clip_id in target["ids"]:
                if clip_id not in order:
                    return {"commands": [], "unclear": "이미 삭제된 장면이에요. 다른 장면을 알려 주시겠어요?"}
                clip = clips[clip_id]

                if action in ("ADJUST_END", "ADJUST_START", "SET_LENGTH"):
                    start, end = clip["start"], clip["end"]
                    if action == "SET_LENGTH":
                        change = _length_change(clip, intent)
                        if not change:
                            continue
                        front = {"front": change, "back": 0.0, "both": change / 2}[intent["side"]]
                        start, end = start - front, end + (change - front)
                    else:
                        try:
                            seconds = float(intent.get("seconds"))
                        except (TypeError, ValueError):
                            return {"commands": [], "unclear": "몇 초를 조정할까요? 예: “3초 잘라줘”, “2초 늘려줘”"}
                        if action == "ADJUST_END":
                            end += seconds
                        else:
                            start += seconds
                    if start < 0 or (duration and end > duration + 1e-6):
                        return {"commands": [], "unclear": f"{label(clip_id)}은 영상 범위(0~{duration:.1f}초)를 벗어나서 조정할 수 없어요."}
                    if end - start < MIN_CLIP_SECONDS:
                        return {"commands": [], "unclear": f"{label(clip_id)}이 너무 짧아져서(최소 {MIN_CLIP_SECONDS}초) 조정할 수 없어요."}
                    if overlaps_other(clip_id, start, end):
                        return {"commands": [], "unclear": f"{label(clip_id)}이 다른 클립과 겹치게 돼서 조정할 수 없어요."}
                    clip["start"], clip["end"] = round(start, 3), round(end, 3)
                    commands.append({"type": "SET_RANGE", "clip_id": clip_id, "start": clip["start"], "end": clip["end"],
                                     **({"length": intent["length"]} if action == "SET_LENGTH" else {})})

                elif action == "SET_SPEED":
                    try:
                        speed = float(intent.get("speed"))
                    except (TypeError, ValueError):
                        return {"commands": [], "unclear": "몇 배속으로 할까요? (0.25~4배) 예: “2배속”"}
                    if not 0.25 <= speed <= 4:
                        return {"commands": [], "unclear": "배속은 0.25배~4배 사이로 지정할 수 있어요."}
                    clip["speed"] = speed
                    commands.append({"type": "SET_SPEED", "clip_id": clip_id, "speed": speed})

                elif action == "SET_MUTED":
                    muted = bool(intent.get("muted", True))
                    clip["muted"] = muted
                    commands.append({"type": "SET_MUTED", "clip_id": clip_id, "muted": muted})

                elif action == "MOVE":
                    to = intent.get("to")
                    if to == "first":
                        index = 0
                    elif to == "last":
                        index = len(order) - 1
                    else:
                        try:
                            index = int(to) - 1
                        except (TypeError, ValueError):
                            return {"commands": [], "unclear": "어느 위치로 옮길까요? 예: “맨 앞”, “맨 뒤”, “3번째”"}
                    if not 0 <= index < len(order):
                        return {"commands": [], "unclear": f"위치는 1~{len(order)}번 사이로 지정해 주세요."}
                    order.remove(clip_id)
                    order.insert(index, clip_id)
                    commands.append({"type": "MOVE", "clip_id": clip_id, "to_index": index})

                elif action == "SWAP":
                    others = [other for other in (target["with"] or []) if other in order and other != clip_id]
                    if not others:
                        return {"commands": [], "unclear": "어느 클립과 바꿀까요? 예: “1번이랑 3번 바꿔줘”"}
                    other_id = others[0]
                    i, j = order.index(clip_id), order.index(other_id)
                    order[i], order[j] = order[j], order[i]
                    # 프론트가 MOVE 두 번으로 적용하지 않도록 한 명령으로 보낸다
                    commands.append({"type": "SWAP", "clip_id": clip_id, "with_clip_id": other_id})
                    touched.append(other_id)

                elif action == "DELETE":
                    order.remove(clip_id)
                    commands.append({"type": "DELETE", "clip_id": clip_id})

                elif action == "ADD_SUBTITLE" or action == "SET_SUBTITLE_TEXT":
                    text = str(intent.get("text") or "").strip()
                    # 문구를 안 줬는데 LLM이 요청 문장 자체를 문구로 쓰는 경우가 있어 막는다
                    if not text or CAPTION_REQUEST_WORDS.search(text):
                        return {"commands": [], "unclear": "자막에 어떤 문구를 넣을까요? 문구만 말씀해 주세요."}
                    commands.append({"type": action, "clip_id": clip_id, "text": text})

                elif action == "DELETE_SUBTITLE":
                    commands.append({"type": "DELETE_SUBTITLE", "clip_id": clip_id})

                elif action == "MOVE_SUBTITLE":
                    vertical, horizontal = intent.get("vertical"), intent.get("horizontal")
                    if not vertical and not horizontal:
                        return {"commands": [], "unclear": "자막을 어디로 옮길까요? (위·가운데·아래, 왼쪽·오른쪽)"}
                    command = {"type": "MOVE_SUBTITLE", "clip_id": clip_id}
                    if vertical:
                        command["vertical"] = vertical
                    if horizontal:
                        command["horizontal"] = horizontal
                    commands.append(command)

                elif action == "STYLE_SUBTITLE":
                    command = {"type": "STYLE_SUBTITLE", "clip_id": clip_id}
                    factor = intent.get("size_factor")
                    if isinstance(factor, (int, float)) and not isinstance(factor, bool):
                        if not 0.3 <= factor <= 3:
                            return {"commands": [], "unclear": "글자 크기는 현재의 0.3배~3배 사이로 바꿀 수 있어요."}
                        command["size_factor"] = float(factor)
                    if isinstance(intent.get("color"), str) and HEX_COLOR.match(intent["color"]):
                        command["color"] = intent["color"].upper()
                    if isinstance(intent.get("box"), bool):
                        command["box"] = intent["box"]
                    if intent.get("font") in SUBTITLE_FONTS:
                        command["font"] = intent["font"]
                    if len(command) == 2:
                        return {"commands": [], "unclear": "자막을 어떻게 바꿀까요? (크기, 색, 배경 박스, 글꼴)"}
                    commands.append(command)

                else:
                    return {"commands": [], "unclear": "지원하지 않는 편집이에요. 길이·순서·배속·음소거·삭제와 자막(추가·이동·스타일)을 할 수 있어요."}
                touched.append(clip_id)

        if not commands:
            return {"commands": [], "unclear": "적용할 편집이 없어요."}
        survivors = [clip_id for clip_id in dict.fromkeys(touched) if clip_id in order]
        return {
            "commands": commands,
            "last_edited": survivors,  # 지운 클립만 건드렸으면 비운다(예전에 편집한 클립이 대신 잡히지 않게)
            "unclear": None,
            "needs_confirm": any(command["type"] == "DELETE" for command in commands),
        }

    def route_after_build(state: EditState) -> str:
        if state.get("unclear"):
            return "Clarify"
        return "Confirm" if state.get("needs_confirm") else "Done"

    async def clarify(state: EditState) -> dict:
        question = state.get("unclear") or "무슨 편집인지 다시 말씀해 주시겠어요?"
        return {"commands": [], "needs_confirm": False, "reply": question, "question": question,
                "message_log": [{"role": "assistant", "content": question, "kind": "notice" if state.get("notice") else "clarify"}]}

    async def confirm(state: EditState) -> dict:
        order = [clip["id"] for clip in state["clip_list"]]
        names, last = _clip_names([command["clip_id"] for command in state["commands"] if command["type"] == "DELETE"], order)
        question = f"{names}{_eul(last)} 삭제할까요?"
        approved = interrupt({"question": question})
        if approved:
            reply = describe_commands(state["commands"], state["clip_list"])
            return {"needs_confirm": False, "reply": reply, "message_log": [{"role": "assistant", "content": reply}], "edit_log": [_log_entry(state)]}
        reply = "취소했어요. 아무것도 바꾸지 않았어요."
        return {"commands": [], "needs_confirm": False, "reply": reply, "message_log": [{"role": "assistant", "content": reply}]}

    async def done(state: EditState) -> dict:
        reply = describe_commands(state["commands"], state["clip_list"])
        return {"reply": reply, "message_log": [{"role": "assistant", "content": reply}], "edit_log": [_log_entry(state)]}

    graph = StateGraph(EditState)
    graph.add_node("Understand", understand)
    graph.add_node("SelectClip", select_clip)
    graph.add_node("BuildCommand", build_command)
    graph.add_node("Clarify", clarify)
    graph.add_node("Confirm", confirm)
    graph.add_node("Done", done)
    graph.add_edge(START, "Understand")
    graph.add_conditional_edges("Understand", route_after_understand, ["Clarify", "SelectClip"])
    graph.add_conditional_edges("SelectClip", route_after_select, ["Clarify", "BuildCommand"])
    graph.add_conditional_edges("BuildCommand", route_after_build, ["Clarify", "Confirm", "Done"])
    graph.add_edge("Clarify", END)
    graph.add_edge("Confirm", END)
    graph.add_edge("Done", END)
    return graph.compile(checkpointer=MemorySaver())


def _interpret_answer(text: str) -> bool | None:
    word = re.sub(r"[\s.!?~]+", "", text.lower())
    if word in YES_WORDS:
        return True
    if word in NO_WORDS:
        return False
    return None


# 대화를 이어 가는 데 필요한 상태. 프로젝트별로 저장해 두었다가 새 thread에 넣어 준다.
MEMORY_KEYS = ("message_log", "edit_log", "pending", "last_edited")


async def thread_memory(graph, thread_id: str) -> dict:
    values = (await graph.aget_state({"configurable": {"thread_id": thread_id}})).values
    return {key: values[key] for key in MEMORY_KEYS if key in values}


async def run_edit(graph, thread_id: str, message: str, clips: list[dict], video_duration: float, confirm: bool | None = None,
                   memory: dict | None = None) -> dict:
    """한 번의 채팅 요청을 처리한다. memory는 이 thread가 처음일 때(다시 열었거나 서버를 다시 켰을 때) 이어받을 이전 상태.
    반환: {reply, commands, needs_confirm, question}"""
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = await graph.aget_state(config)
    waiting = bool(snapshot.next)  # Confirm에서 승인을 기다리는 중

    if waiting:
        answer = confirm if confirm is not None else _interpret_answer(message)
        if answer is None:
            question = snapshot.tasks[0].interrupts[0].value["question"] if snapshot.tasks and snapshot.tasks[0].interrupts else "삭제할까요?"
            return {"reply": f"{question} “응” 또는 “아니”로 답해 주세요.", "commands": [], "needs_confirm": True, "question": question}
        result = await graph.ainvoke(Command(resume=answer), config)
    else:
        saved = {key: value for key, value in (memory or {}).items() if key in MEMORY_KEYS} if not snapshot.values else {}
        result = await graph.ainvoke(
            {**saved, "message_log": [*saved.get("message_log", []), {"role": "user", "content": message}],
             "clip_list": clips, "video_duration": video_duration,
             "unclear": None, "needs_confirm": False, "commands": [], "reply": "", "question": None},
            config,
        )

    interrupts = result.get("__interrupt__")
    if interrupts:
        question = interrupts[0].value["question"]
        return {"reply": question, "commands": [], "needs_confirm": True, "question": question}
    return {
        "reply": result.get("reply", ""),
        "commands": result.get("commands", []),
        "needs_confirm": False,
        "question": result.get("question"),
    }
