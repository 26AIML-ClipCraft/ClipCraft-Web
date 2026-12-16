"""단어 발화 시각을 기준으로, 문장이 끝나는 곳과 말 사이에 틈이 있는 곳에서 자막을 나눈다.
뜻을 이해하는 것은 아니고 문장 부호와 끝말을 보는 규칙이다. 틈 없이 너무 길게 이어질 때는 길이로도 나눈다."""

import unicodedata

# 말이 이만큼 끊기면 자막도 끊는다(초).
PAUSE_GAP = 0.5
# 틈 없이 이어지는 말이 화면을 덮지 않게 하는 상한. 한글·한자처럼 넓은 글자를 1, 로마자·숫자·공백을 0.5로 센 길이로,
# 세로 영상에서 두세 줄 정도다.
MAX_WIDTH = 40.0
MAX_DURATION = 10.0
SENTENCE_ENDINGS = (".", "?", "!", "。", "？", "！", "…")
CLAUSE_ENDINGS = (",", "、", "，")
# 문장 부호가 없어도 문장이 끝났다고 보는 한국어 끝말
KOREAN_SENTENCE_ENDINGS = ("니다", "니까", "세요", "어요", "아요", "해요", "에요", "예요", "여요", "워요", "와요", "네요", "군요", "게요", "까요", "래요", "데요", "죠")
# 여기서 이어지는 말이 있어 끊어도 자연스러운 끝말
KOREAN_CLAUSE_ENDINGS = ("고", "서", "면", "는데", "은데", "니까", "지만")
# 뒤에 오는 말에 붙어야 해서, 여기서 끊으면 어색한 말
ATTACHING_WORDS = {"그", "이", "저", "한", "두", "세", "좀", "더", "잘", "안", "못", "꼭", "딱", "막", "제", "내", "우리", "아주", "정말", "진짜", "너무", "먼저", "그리고", "그래서", "그다음에", "근데", "하지만", "the", "a", "an", "and", "to", "of"}
ATTACHING_ENDINGS = ("을", "를", "의")
# 말이 이보다 짧게 끊긴 것은, 앞말이 뒤에 붙어야 하는 말이면 끊지 않는다(초).
LONG_PAUSE_GAP = 1.2
# 짧은 문장 여러 개가 틈 없이 이어지면 한 자막에 담는다.
SHORT_SENTENCES_WIDTH = 16.0


def text_width(text: str) -> float:
    return sum(1.0 if unicodedata.east_asian_width(char) in ("W", "F") else 0.5 for char in text)


def _join(words: list) -> str:
    # Whisper의 단어에는 필요한 앞 공백이 이미 들어 있다(띄어쓰지 않는 언어는 공백이 없다).
    return "".join(word.word for word in words).strip()


def _ends_sentence(word: str) -> bool:
    return word.endswith(SENTENCE_ENDINGS) or word.rstrip(",").endswith(KOREAN_SENTENCE_ENDINGS)


def _attaches_to_next(word: str) -> bool:
    return word.lower() in ATTACHING_WORDS or word.endswith(ATTACHING_ENDINGS)


def _split_at_pauses(words: list) -> list[list]:
    groups = [[words[0]]]
    for word in words[1:]:
        previous = groups[-1][-1]
        gap = word.start - previous.end
        if gap >= LONG_PAUSE_GAP or (gap >= PAUSE_GAP and not _attaches_to_next(previous.word.strip())):
            groups.append([])
        groups[-1].append(word)
    return groups


def _split_at_sentence_ends(words: list) -> list[list]:
    """문장이 끝나면 다음 말은 다음 자막으로 넘긴다. 아주 짧은 문장끼리는 합친다."""
    sentences = [[]]
    for word in words:
        sentences[-1].append(word)
        if _ends_sentence(word.word.strip()):
            sentences.append([])

    groups: list[list] = []
    for sentence in filter(None, sentences):
        if groups and text_width(_join(groups[-1] + sentence)) <= SHORT_SENTENCES_WIDTH:
            groups[-1] = groups[-1] + sentence
        else:
            groups.append(sentence)
    return groups


def _split_long(words: list) -> list[list]:
    """너무 길면 둘로 나누기를 되풀이한다. 잠깐 쉰 곳·이어지는 끝말을 우선하고, 그다음으로 길이가 비슷해지는 곳을 고른다."""
    if len(words) < 2 or (text_width(_join(words)) <= MAX_WIDTH and words[-1].end - words[0].start <= MAX_DURATION):
        return [words]

    total = text_width(_join(words))

    def cost(index: int) -> float:
        left = text_width(_join(words[:index]))
        right = text_width(_join(words[index:]))
        value = abs(left - right) / max(total, 1.0)
        last = words[index - 1].word.strip()
        if last.endswith(CLAUSE_ENDINGS) or last.endswith(KOREAN_CLAUSE_ENDINGS):
            value -= 0.25
        if _attaches_to_next(last):
            value += 0.5
        value -= min(max(words[index].start - words[index - 1].end, 0.0), PAUSE_GAP) * 2
        return value

    cut = min(range(1, len(words)), key=cost)
    return _split_long(words[:cut]) + _split_long(words[cut:])


def split_segment(segment) -> list[tuple[float, float, str]]:
    """Whisper 구간 하나를 (시작, 끝, 문장) 목록으로 바꾼다. 단어 시각이 없으면 그대로 돌려준다."""
    words = [word for word in (getattr(segment, "words", None) or []) if word.word.strip()]
    if not words:
        text = segment.text.strip()
        return [(float(segment.start), float(segment.end), text)] if text else []

    pieces = []
    for group in (sentence for paused in _split_at_pauses(words) for sentence in _split_at_sentence_ends(paused)):
        for chunk in _split_long(group):
            start = float(chunk[0].start)
            pieces.append((start, max(float(chunk[-1].end), start + 0.1), _join(chunk)))
    return pieces
