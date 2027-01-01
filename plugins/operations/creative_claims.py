"""Keep peer inspiration out of factual support for a locked post."""
from decimal import Decimal
import re
from unicodedata import normalize

VERSION = 2
FREQUENCY = re.compile(r"每(?:一)?(?:次|回|天|晚|周|星期|月|年)|天天|次次|总是|老是|从来都|一向都|从未|从不")
PERSONAL = re.compile(r"(?:我(?:们|家)?|本人|自家|亲自).{0,10}(?:试用|测试|测量|测得|称重|用过|记录|观察|坚持|亲历|花了|买了)|实测|亲测")
TEST_CLAIM = re.compile(r"实测|亲测|(?:亲自|我(?:们)?|本人)(?:做了|做过|有过)?测试")
TEST_RECORD = re.compile(r"亲测|实测|测试|测量|测得|测过|测了|测出|读数|试验")
NO_TEST = re.compile(r"(?:没有|没做|并未|未做|未经|尚未|未曾|不曾|未|没)[^，,。！？；;\n]{0,16}?(?:亲测|实测|测试|测量|试验)")
QUESTION = re.compile(r"你们?|大家|有人|多久|多少|几次|怎么|是否|可以吗|要不要|吗[?？]")
NUMBER = r"[-+]?\d{1,12}(?:\.\d{1,6})?|半|[一二两三四五六七八九十]{1,3}"
MEASURE = re.compile(
    rf"(?<![\d.])(?P<values>(?:{NUMBER})(?:\s*(?:和|与|、|至|到|~)\s*(?:{NUMBER})){{0,8}})\s*"
    r"(?P<unit>摄氏度|°c|千克|公斤|毫克|克|毫升|升|千米|公里|厘米|毫米|米|元|%|小时|分钟|秒钟?|天|周|个月|"
    r"(?:kg|mg|g|ml|l|km|cm|mm|m|min|h)(?![a-z]))"
)
CHINESE = {number: value for value, number in enumerate("零一二三四五六七八九")} | {"两": 2}
UNITS = {
    "千克": "kg", "公斤": "kg", "毫克": "mg", "克": "g", "毫升": "ml", "升": "l",
    "千米": "km", "公里": "km", "厘米": "cm", "毫米": "mm", "米": "m",
    "摄氏度": "°c", "小时": "h", "分钟": "min", "秒钟": "秒",
}
SCALES = {"kg": (1000, "g"), "l": (1000, "ml"), "h": (60, "min"), "km": (1000, "m")}


def factual_sources(content, sources):
    card = (content.get("selected_topic") or {}).get("creative_brief")
    if not card:
        return sources
    allowed = set(card["facts"]).intersection(content["source_ids"])
    return [row for row in sources if row["id"] in allowed and row["id"] != card["primary_id"]]


def _quantity(number):
    if number == "半":
        return Decimal("0.5")
    if number[0].isdigit() or number[0] in "+-":
        return Decimal(number)
    if "十" in number:
        first, _, last = number.partition("十")
        if first in ("", *CHINESE) and last in ("", *CHINESE):
            return CHINESE.get(first, 1) * 10 + CHINESE.get(last, 0)
    return CHINESE.get(number, number)


def _measures(text):
    for match in MEASURE.finditer(normalize("NFKC", text).lower()):
        unit = match["unit"]
        unit = UNITS.get(unit, unit)
        scale, unit = SCALES.get(unit, (1, unit))
        for number in re.findall(NUMBER, match["values"]):
            value = _quantity(number)
            yield (value * scale if not isinstance(value, str) else value, unit)


def _clauses(text):
    for match in re.finditer(r"[^，,。！!？?；;\n]+[?？]?", text):
        phrase = match[0].strip()
        if (phrase.endswith(("?", "？")) or phrase.startswith(("请问", "想问", "你们"))) and QUESTION.search(phrase) and not PERSONAL.search(phrase):
            continue
        if phrase:
            yield phrase


def unsupported(content, card, sources):
    observation = card["observation"]
    references = factual_sources(content, sources)
    supported = "\n".join([observation, *(row.get("text", "") for row in references)])
    personal_measures = set(_measures(observation))
    fact_measures = set(_measures(supported))
    for phrase in _clauses(content["title"] + "\n" + content["body"]):
        assertion = NO_TEST.sub("", phrase)
        personal = bool(PERSONAL.search(assertion))
        basis = observation if personal else supported
        if TEST_CLAIM.search(assertion) and not TEST_RECORD.search(NO_TEST.sub("", observation)):
            return phrase, "亲测说法缺少本人测试记录", "只写已确认的细节，或补充本人的测试记录"
        if personal and not observation:
            return phrase, "个人经历缺少本人记录", "去掉亲历说法，或补充本人的实际记录"
        if any(match[0] not in basis for match in FREQUENCY.finditer(phrase)):
            return phrase, "现有材料没有确认这个频次", "只说这次观察，去掉未经确认的频次"
        measures = personal_measures if personal else fact_measures
        if any(value not in measures for value in _measures(phrase)):
            return phrase, "数值或单位缺少对应依据", "删除无依据的数字，或按已确认的记录保留数值和条件"
    return None
