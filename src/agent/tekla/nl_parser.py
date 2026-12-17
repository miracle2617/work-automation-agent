"""Rule-based Korean/English prompt parser → BuildingSpec.

Works offline with no API key. Every value it had to assume is written to
``spec.assumptions`` so the design report shows exactly what was guessed.

Examples it understands::

    3층 철골 사무실, X방향 8m 4경간, Y방향 7m 3경간, 1층 층고 4.5m, 기준층 4m, 역V형 가새
    폭 24m 길이 60m 철골 창고, 처마높이 9m, 지붕경사 1/10, 프레임 간격 7.5m
    4-storey steel office, 5 bays of 8 m in X, 3 bays of 7.5 m in Y, floor height 4 m
"""

from __future__ import annotations

import math
import re

from agent.tekla.catalog import find_h
from agent.tekla.spec import BuildingSpec

NUM = r"(\d+(?:\.\d+)?)"
UNIT = r"\s*(mm|cm|m|미터|meters?|metres?)?"
_EN_NUMBERS = {
    "one": 1, "single": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20,
}
_KO_NUMBERS = {"단": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}


def _mm(value: str | float, unit: str | None = None) -> float:
    v = float(value)
    u = (unit or "").lower()
    if u == "mm":
        return v
    if u == "cm":
        return v * 10
    if u in ("m", "미터", "meter", "meters", "metre", "metres"):
        return v * 1000
    return v if v > 200 else v * 1000  # bare numbers: >200 means mm


def _find(pattern: str, text: str, flags: int = re.IGNORECASE) -> re.Match | None:
    return re.search(pattern, text, flags)


def _lengths(segment: str) -> list[float]:
    return [_mm(m.group(1), m.group(2)) for m in re.finditer(NUM + r"\s*(mm|cm|m|미터)(?![²2/])", segment, re.I)]


_DIR_X = r"(?:(?<![A-Za-z])[Xx]\s*(?:방향|축|-?dir(?:ection)?)|(?:가로|장변|길이)\s*방향|longitudinal(?:ly)?)"
_DIR_Y = r"(?:(?<![A-Za-z])[Yy]\s*(?:방향|축|-?dir(?:ection)?)|(?:세로|단변|폭)\s*방향|transverse(?:ly)?)"
_DIR_X_EN = r"(?:(?<![A-Za-z])[Xx](?![A-Za-z])|longitudinal)"
_DIR_Y_EN = r"(?:(?<![A-Za-z])[Yy](?![A-Za-z])|transverse)"
_COUNT = NUM + r"\s*(?:개\s*)?(?:경간|스팬|span(?:s)?|bays?|칸|베이)"
_COUNT_OF = r"(\d+)\s*(?:bays?|spans?)\s*(?:of|@|x|×)\s*" + NUM + UNIT


def _parse_direction(
    text: str, dir_pattern: str, other_pattern: str, en_pattern: str
) -> tuple[list[float] | None, str]:
    """Return spans for one direction from the text after its keyword."""
    for m in re.finditer(_COUNT_OF + r"\s*(?:in|along)\s*(?:the\s*)?" + en_pattern, text, re.I):
        return [_mm(m.group(2), m.group(3))] * int(m.group(1)), m.group(0)
    for m in re.finditer(dir_pattern, text):
        start = m.end()
        rest = text[start:]
        stop = re.search(r"(?<!\d)\.|\.(?!\d)|[;\n/]|" + other_pattern + r"|층고|처마|높이|height|가새|brac|\d+\s*층", rest, re.I)
        seg = rest[: stop.start()] if stop else rest[:80]
        seg = seg[:90]
        spans = _spans_from_segment(seg)
        if spans:
            return spans, seg
    return None, ""


def _spans_from_segment(seg: str) -> list[float] | None:
    seg = seg.strip(" :：,=은는")
    m = re.search(_COUNT_OF, seg, re.I)
    if m:
        return [_mm(m.group(2), m.group(3))] * int(m.group(1))
    count = re.search(_COUNT, seg, re.I)
    listed = re.search(r"(\d+(?:\.\d+)?(?:\s*[,+]\s*\d+(?:\.\d+)?)+)\s*(mm|m|미터)", seg)
    if listed and not count:
        return [_mm(v, listed.group(2)) for v in re.split(r"\s*[,+]\s*", listed.group(1))]
    lengths = _lengths(seg)
    times = re.search(NUM + UNIT + r"\s*[x×*X]\s*(\d+)(?!\s*(?:mm|m|\.\d))", seg)
    if times and not count:
        return [_mm(times.group(1), times.group(2))] * int(times.group(3))
    if count and lengths:
        n = int(float(count.group(1)))
        span = lengths[0]
        total = re.search(r"(?:총|전체|total)\s*" + NUM + UNIT, seg, re.I)
        if total or span > 20000:
            span = _mm(total.group(1), total.group(2)) / n if total else span / n
        return [span] * n
    if len(lengths) >= 2 and re.search(r"[,+]", seg):
        return lengths
    if count and not lengths:
        return None
    if len(lengths) == 1:
        return [lengths[0]]
    return None


def _split_long(spans: list[float], limit: float, target: float, label: str, notes: list[str]) -> list[float]:
    """A single 'span' longer than a buildable bay is an overall length: divide it."""
    if len(spans) == 1 and spans[0] > limit:
        n = max(2, math.ceil(spans[0] / max(target, 1.0) - 0.25))
        notes.append(f"{label}방향 전체 {spans[0]/1000:g} m를 {n}경간({spans[0]/n/1000:.3g} m)으로 분할")
        return [spans[0] / n] * n
    return spans


def _overall_dims(text: str) -> tuple[float | None, float | None]:
    """'24m x 60m', '가로 32m 세로 18m', '폭 24m 길이 60m' → (width, length)."""
    width = length = None
    m = re.search(NUM + r"\s*(m|mm)?\s*(?:[x×*]|by)\s*" + NUM + r"\s*(m|mm)(?!\s*[x×*])", text, re.I)
    if m:
        a, b = _mm(m.group(1), m.group(2) or m.group(4)), _mm(m.group(3), m.group(4))
        if max(a, b) >= 6000:
            width, length = min(a, b), max(a, b)
    w = _find(r"(?:폭|너비|전폭|스팬|span|width|세로|단변)\s*(?:은|는|이|:|=)?\s*" + NUM + UNIT, text)
    ln = _find(r"(?:길이|전장|가로|장변|length)\s*(?:은|는|이|:|=)?\s*" + NUM + UNIT, text)
    if w:
        width = _mm(w.group(1), w.group(2))
    if ln:
        length = _mm(ln.group(1), ln.group(2))
    return width, length


def _stories(text: str) -> int | None:
    if re.search(r"단층|single[\s-]*stor", text, re.I):
        return 1
    for m in re.finditer(r"(?:지상\s*)?(\d+)\s*층(?!\s*(?:은|는|의)?\s*(?:층고|높이|바닥|\d))", text):
        tail = text[m.end(): m.end() + 6]
        if re.match(r"\s*(?:은|는)?\s*\d", tail):
            continue
        return int(m.group(1))
    for word, n in _KO_NUMBERS.items():
        if re.search(word + r"\s*층", text) and word != "단":
            return n
    m = _find(r"(\d+)[\s-]*(?:stor(?:e)?y|stories|storeys|floors?|levels?)\b", text)
    if m:
        return int(m.group(1))
    m = _find(r"\b(" + "|".join(_EN_NUMBERS) + r")[\s-]*(?:stor(?:e)?y|stories|storeys|floors?)", text)
    if m:
        return _EN_NUMBERS[m.group(1).lower()]
    return None


def _story_heights(text: str, n: int) -> tuple[list[float] | None, list[str]]:
    found: list[str] = []
    typical = None
    m = _find(r"(?:기준\s*층|나머지\s*층|그\s*외\s*층?|상부\s*층|typical\s*(?:floor|stor(?:e)?y))\s*(?:층고)?\s*(?:은|는|:|=)?\s*" + NUM + UNIT, text)
    if not m:
        m = _find(r"(?<!층)(?<!층\s)(?:층고|floor[\s-]*(?:to[\s-]*floor\s*)?height|stor(?:e)?y\s*height)\s*(?:은|는|:|=)?\s*" + NUM + UNIT, text)
    if m:
        typical = _mm(m.group(1), m.group(2))
    specific: dict[int, float] = {}
    for m in re.finditer(r"(\d+)\s*층\s*(?:은|는|의)?\s*(?:층고\s*)?(?:은|는|:)?\s*" + NUM + r"\s*(mm|m|미터)", text):
        specific[int(m.group(1))] = _mm(m.group(2), m.group(3))
    m = _find(r"(?:ground|first)[\s-]*(?:floor|stor(?:e)?y)\s*(?:height\s*)?(?:of|is|=|:)?\s*" + NUM + UNIT, text)
    if m:
        specific[1] = _mm(m.group(1), m.group(2))
    if typical is None and not specific:
        return None, found
    base = typical or (specific.get(2) or next(iter(specific.values())))
    heights = [specific.get(i + 1, base) for i in range(n)]
    if typical is None:
        found.append(f"기준층 층고를 {base/1000:g} m로 가정")
    return heights, found


def _slope(text: str) -> float | None:
    key = r"(?:지붕\s*)?(?:경사|구배|물매|roof\s*slope|slope|pitch)\s*(?:는|은|:|=)?\s*"
    m = _find(key + NUM + r"\s*[/:]\s*" + NUM, text)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return a / b if b else None
    m = _find(key + NUM + r"\s*(?:%|퍼센트|percent)", text)
    if m:
        return float(m.group(1)) / 100
    m = _find(key + NUM + r"\s*(?:도|°|deg)", text)
    if m:
        return math.tan(math.radians(float(m.group(1))))
    return None


def _profile(text: str, keywords: str) -> str | None:
    m = _find(
        r"(?:" + keywords + r")\s*(?:은|는|:|=|로|으로)?\s*(?:규격\s*)?(H\s*-?\s*\d+\s*[x×*X]\s*\d+(?:\s*[x×*X]\s*[\d.]+\s*[x×*X]\s*[\d.]+)?)",
        text,
    )
    if not m:
        return None
    profile = find_h(m.group(1))
    return profile.name if profile else None


def _load(text: str, keywords: str) -> float | None:
    m = _find(r"(?:" + keywords + r")\s*(?:은|는|:|=)?\s*" + NUM + r"\s*(?:kN/m2|kN/m²|kN/㎡|kPa|kN)?", text)
    return float(m.group(1)) if m else None


def parse_prompt(prompt: str) -> BuildingSpec:
    text = prompt.strip()
    spec = BuildingSpec(source_prompt=text, parser="rules")
    assumed = spec.assumptions

    # ---------------------------------------------------------------- name
    m = _find(r"(?:프로젝트|현장|공사|건물)\s*(?:명|이름)\s*[:：]\s*([^\n,;]+)|project\s*(?:name)?\s*[:：]\s*([^\n,;]+)", text)
    if m:
        spec.name = (m.group(1) or m.group(2)).strip()

    # ---------------------------------------------------------------- usage / type
    usage_map = [
        (r"창고|물류|warehouse|storage|logistics", "warehouse"),
        (r"공장|제조|플랜트|factory|plant|workshop", "factory"),
        (r"주차|parking", "parking"),
        (r"학교|교실|school", "school"),
        (r"병원|hospital", "hospital"),
        (r"상가|판매|매장|마트|\bretail\b|\bshops?\b|\bstores?\b", "retail"),
        (r"사무|오피스|업무|office", "office"),
        (r"주거|아파트|주택|기숙사|residential|apartment|housing", "residential"),
    ]
    for pattern, usage in usage_map:
        if _find(pattern, text):
            spec.usage = usage
            break
    stories = _stories(text)
    portal_words = _find(r"박공|게이블|gable|portal|라멘\s*창고|pre[\s-]*engineered|PEB|처마|eave|지붕\s*경사|roof\s*slope|중도리|purlin", text)
    if portal_words or (spec.usage in ("warehouse", "factory") and (stories in (None, 1))):
        spec.structure_type = "portal_frame"
    if stories and stories > 1:
        spec.structure_type = "braced_frame"
    portal = spec.structure_type == "portal_frame"
    if not _find(usage_map[0][0] + "|" + "|".join(p for p, _ in usage_map[1:]), text):
        assumed.append(f"용도를 {'창고' if portal else '사무소'}로 가정")
        spec.usage = "warehouse" if portal else "office"

    # ---------------------------------------------------------------- grid
    spans_x, _ = _parse_direction(text, _DIR_X, _DIR_Y, _DIR_X_EN)
    spans_y, _ = _parse_direction(text, _DIR_Y, _DIR_X, _DIR_Y_EN)
    width, length = _overall_dims(text)
    bay = _find(r"(?:프레임|라멘|기둥|골조|모듈|bay|frame|column)\s*(?:간격|스팬|spacing|pitch|span)\s*(?:은|는|:|=)?\s*" + NUM + UNIT, text)
    bay_mm = _mm(bay.group(1), bay.group(2)) if bay else None

    if portal:
        if spans_y is None:
            if width:
                cnt = _find(r"(\d+)\s*(?:개\s*)?(?:경간|스팬|연동|spans?)", text)
                n_sp = int(cnt.group(1)) if cnt else max(1, math.ceil(width / 40000.0 - 1e-6))
                n_sp = min(max(n_sp, 1), 6)
                spans_y = [width / n_sp] * n_sp
                if n_sp > 1:
                    assumed.append(f"폭 {width/1000:g} m를 {n_sp}경간({width/n_sp/1000:.3g} m 간격 중간기둥, 두부 핀접합)의 단일 박공으로 계획")
            else:
                spans_y = [24000.0]
                assumed.append("골조 스팬(폭)을 24 m로 가정")
        if spans_x is None:
            target = bay_mm or 7500.0
            if length:
                n = max(1, round(length / target))
                spans_x = [length / n] * n
            else:
                spans_x = [target] * 6
                assumed.append("길이를 6칸 × 7.5 m = 45 m로 가정")
            if not bay_mm:
                assumed.append(f"프레임 간격을 약 {spans_x[0]/1000:.3g} m로 가정")
        eave = _find(r"(?:처마\s*높이|처마고|처마|eaves?\s*height|eaves?|높이|height)\s*(?:는|은|:|=)?\s*" + NUM + UNIT, text)
        if eave:
            spec.eave_height = _mm(eave.group(1), eave.group(2))
        else:
            spec.eave_height = 8000.0
            assumed.append("처마높이를 8 m로 가정")
        slope = _slope(text)
        if slope is None:
            spec.roof_slope = 0.1
            assumed.append("지붕경사를 1/10으로 가정")
        else:
            spec.roof_slope = slope
        spec.bracing = "x"
        spec.base = "pinned"
    else:
        default_x, default_y = (8000.0, 7000.0)
        if spans_x is None:
            if length:
                n = max(1, round(length / (bay_mm or default_x)))
                spans_x = [length / n] * n
            else:
                spans_x = [bay_mm or default_x] * 3
                assumed.append(f"X방향을 {spans_x[0]/1000:g} m × 3경간으로 가정")
        if spans_y is None:
            if width:
                n = max(1, round(width / (bay_mm or default_y)))
                spans_y = [width / n] * n
            else:
                spans_y = [bay_mm or default_y] * 2
                assumed.append(f"Y방향을 {spans_y[0]/1000:g} m × 2경간으로 가정")
        n = stories or 3
        if stories is None:
            assumed.append("층수를 3층으로 가정")
        heights, notes = _story_heights(text, n)
        assumed.extend(notes)
        if heights is None:
            heights = [4500.0] + [4000.0] * (n - 1)
            assumed.append("층고를 1층 4.5 m, 기준층 4.0 m로 가정")
        spec.story_heights = heights
    limit_x = 12000.0 if portal else 15000.0
    limit_y = 50000.0 if portal else 15000.0
    target_x = bay_mm or (7500.0 if portal else 8000.0)
    spans_x = _split_long(spans_x, limit_x, target_x, "X", assumed)
    spans_y = _split_long(spans_y, limit_y, bay_mm or 7000.0, "Y", assumed)
    spec.spans_x = [round(s) for s in spans_x]
    spec.spans_y = [round(s) for s in spans_y]

    # ---------------------------------------------------------------- system
    no_brace = _find(r"(?:가새|브레이스|brac\w*)\s*(?:는|은)?\s*(?:없|미설치|제외|none|not)|no\s*brac|without\s*brac|모멘트\s*(?:골조|프레임)|강접\s*골조|moment[\s-]*(?:resisting\s*)?frame", text)
    if no_brace:
        spec.bracing = "none"
        spec.connection = "end_plate"
        if not portal:
            spec.base = "fixed"
            assumed.append("모멘트골조이므로 주각을 고정(fixed)으로 가정")
    elif _find(r"(?:역\s*)?V\s*(?:형|자|타입)|chevron|쉐브론|K\s*형|inverted\s*v", text) and not portal:
        spec.bracing = "v"
    elif _find(r"X\s*(?:형|자|타입|brac|브레이스|가새)|엑스\s*(?:형|자)|cross[\s-]*brac", text):
        spec.bracing = "x"
    elif _find(r"대각\s*가새|단일\s*가새|single\s*diagonal", text):
        spec.bracing = "single"
    elif not portal:
        assumed.append("가새 형식을 역V형(chevron)으로 가정")
    if _find(r"엔드\s*플레이트|end[\s-]*plate|강접|moment\s*connection|모멘트\s*접합", text):
        spec.connection = "end_plate"
    if _find(r"전단\s*(?:플레이트|탭|판)|shear\s*(?:plate|tab)|핀\s*접합|pin(?:ned)?\s*connection|단순\s*접합", text):
        spec.connection = "shear_plate"
    if _find(r"고정\s*주각|주각\s*(?:은|는)?\s*고정|fixed\s*base|강접\s*주각", text):
        spec.base = "fixed"
    elif _find(r"핀\s*주각|주각\s*(?:은|는)?\s*핀|pinned\s*base", text):
        spec.base = "pinned"
    m = _find(r"작은\s*보\s*(?:간격|spacing)\s*(?:은|는|:|=)?\s*" + NUM + UNIT, text)
    if m:
        spec.secondary_beam_spacing = _mm(m.group(1), m.group(2))
    m = _find(r"작은\s*보\s*(?:는|은)?\s*(?:경간당\s*)?(\d+)\s*(?:개|본|줄|열)", text)
    if m:
        bay_len = min(spec.spans_x + spec.spans_y)
        spec.secondary_beam_spacing = bay_len / (int(m.group(1)) + 1) + 1
    if _find(r"작은\s*보\s*(?:는|은)?\s*X\s*방향|secondary\s*beams?\s*(?:along|in)\s*x", text):
        spec.secondary_direction = "x"
    elif _find(r"작은\s*보\s*(?:는|은)?\s*Y\s*방향|secondary\s*beams?\s*(?:along|in)\s*y", text):
        spec.secondary_direction = "y"

    # ---------------------------------------------------------------- material / sizes
    m = _find(r"\b(SS275|SS400|SM275|SM355|SM490|SN275|SN355|SN400|SN490|SHN275|SHN355|SHN490|SM460|S275|S355)\b", text)
    if m:
        spec.steel_grade = m.group(1).upper()
    else:
        assumed.append("강종을 SS275로 가정")
    spec.column_profile = _profile(text, r"기둥|column")
    spec.girder_profile = _profile(text, r"큰\s*보|거더|girder|main\s*beam")
    spec.beam_profile = _profile(text, r"작은\s*보|secondary\s*beam|joist")
    spec.brace_profile = _profile(text, r"가새|브레이스|brace")
    spec.rafter_profile = _profile(text, r"라프터|레프터|지붕\s*보|서까래|rafter")
    spec.purlin_profile = _profile(text, r"중도리|퍼린|purlin")
    if spec.girder_profile is None and spec.beam_profile is None:
        generic = _profile(text, r"(?<!작은\s)(?<!큰\s)보|beam")
        if generic:
            spec.girder_profile = generic
    m = _find(r"\bM(16|20|22|24)\b", text)
    if m:
        spec.bolt_diameter = int(m.group(1))
    m = _find(r"(?:운반|부재\s*최대|최대\s*부재|max(?:imum)?\s*piece)\s*(?:길이|length)?\s*(?:은|는|:|=)?\s*" + NUM + UNIT, text)
    if m:
        spec.max_piece_length = _mm(m.group(1), m.group(2))
    m = _find(r"(?:중도리|퍼린|purlin)\s*(?:간격|spacing)\s*(?:은|는|:|=)?\s*" + NUM + UNIT, text)
    if m:
        spec.purlin_spacing = _mm(m.group(1), m.group(2))
    m = _find(r"(?:띠장|거트|girt)\s*(?:간격|spacing)\s*(?:은|는|:|=)?\s*" + NUM + UNIT, text)
    if m:
        spec.girt_spacing = _mm(m.group(1), m.group(2))
    if _find(r"(?:샛기둥|박공\s*기둥|wind\s*column|gable\s*column)\s*(?:은|는)?\s*(?:없|제외|미설치|none|no)", text):
        spec.wind_columns = False

    # ---------------------------------------------------------------- loads
    live = _load(text, r"활\s*하중|적재\s*하중|live\s*load|LL")
    if live is not None:
        spec.live_load = live
    dead = _load(text, r"고정\s*하중|dead\s*load|DL")
    if dead is not None:
        if portal:
            spec.roof_dead_load = dead
        else:
            spec.dead_load = dead
    snow = _load(text, r"적설\s*하중|적설|snow(?:\s*load)?")
    if snow is not None:
        spec.snow_load = snow
    wind = _load(text, r"풍\s*압|설계\s*풍압|wind\s*pressure")
    if wind is not None:
        spec.wind_pressure = wind
    m = _find(r"(?:기본\s*)?풍속\s*(?:은|는|:|=)?\s*" + NUM + r"\s*m/s|wind\s*speed\s*(?:of|=|:)?\s*" + NUM + r"\s*m/s", text)
    if m:
        v = float(m.group(1) or m.group(2))
        spec.wind_pressure = round(0.5 * 1.225 * v**2 / 1000 * 1.2 * 1.3, 2)
    if _find(r"크레인|호이스트|crane|hoist", text):
        spec.notes.append("크레인/호이스트 하중과 주행보는 이번 모델에 포함되지 않았습니다(별도 검토 필요).")
    if _find(r"지하|basement", text):
        spec.notes.append("지하층(RC)은 철골 모델 범위에서 제외했습니다.")
    if _find(r"슬래브|데크|deck|slab", text):
        spec.notes.append("슬래브/데크플레이트는 하중으로만 반영했습니다(Tekla 모델에는 강재만 생성).")
    return spec.normalized()
