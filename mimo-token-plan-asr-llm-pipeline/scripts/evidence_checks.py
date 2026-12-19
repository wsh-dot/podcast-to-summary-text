"""Offline checks for concrete contradictions. These are not semantic entailment tests."""

import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal


_DIGITS = dict(zip("零一二三四五六七八九", range(10)))
_DIGITS.update({"〇": 0, "两": 2})
_SCALE = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}
_CN = r"[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二三四五六七八九]+)?"
_UNITS = {
    "毫秒": "ms", "秒钟": "s", "秒": "s", "分钟": "min", "小时": "h",
    "seconds": "s", "second": "s", "minutes": "min", "hours": "h",
    "个百分点": "pp", "percentage points": "pp", "percent": "%",
    "美金": "美元", "usd": "美元", "人民币": "元", "摄氏度": "°c",
}
# Exact decimal factors only. Currency, percentages and percentage points stay distinct.
_CONVERSIONS = {
    "ms": ("s", "0.001"), "min": ("s", "60"), "h": ("s", "3600"),
    "公里": ("米", "1000"), "千米": ("米", "1000"), "km": ("米", "1000"),
    "厘米": ("米", "0.01"), "毫米": ("米", "0.001"),
    "吨": ("克", "1000000"), "千克": ("克", "1000"), "公斤": ("克", "1000"),
    "kg": ("克", "1000"),
}
_METRIC = re.compile(
    r"((?:平均|峰值|峰值响应|最高|最低|最大|最小|中位|P\d{2,3})?(?:响应时间|等待时间|耗时|延迟|时延|速度|温度|价格|单价|成本|费用|时长|值)"
    r"|预算|收入|利润|支出|营收|毛利率|准确率|正确率|错误率|误差率|召回率|成功率|失败率|通过率|覆盖率|吞吐量"
    r"|(?:average|peak|maximum|minimum|mean)\s+latency)"
    r"(?:分别|约为|约|接近|达到|达到约|为|是|有|从|由|为约|等于|降至|升至|到|至|降低|下降|增长|上升|提高|了|[:=]|is|was|of|\s)*$", re.I)
_CONDITIONS = re.compile(r"只有|仅当|仅限|只限|除非|前提是|如果|必须|不得|禁止|至少|至多|不超过|不低于|不高于|才能|方可|\bonly if\b|\bunless\b", re.I)
_CONDITION_BODY = re.compile(r"(?:只有|仅当|仅限|只限|除非|如果|前提是)(.+?)(?=才|方可|就|否则|[，,。；;！？\n]|$)")
_NEGATION = re.compile(r"不能|不会|无法|没有|并未|未曾|未能|并非|不(?!仅|但|过|同|少|错)|未(?!来)|没|无(?!论)|\b(?:not|never|cannot)\b", re.I)
_MEASUREMENT = re.compile(
    rf"(?P<pct>百分之)?(?P<num>[-+]?(?:\d+(?:\.\d+)?|{_CN}))\s*"
    r"(?P<scale>万亿|亿|万|千)?\s*"
    r"(?P<unit>个百分点|%|毫秒|秒钟?|分钟|小时|天|周|个月|年|倍|次|人|项|台|条|份|"
    r"公里|千米|厘米|毫米|米|千克|公斤|克|吨|美元|美金|欧元|人民币|元|摄氏度|°c|"
    r"(?:percentage points|percent|seconds?|minutes|hours|usd|ms|min|s|h|kb|mb|gb|tb|kg|km|hz|tokens?)(?![a-z]))?",
    re.I,
)
_MODEL = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z][A-Za-z0-9]*(?:[-_.][A-Za-z0-9]+)*)(?![A-Za-z0-9])"
)
_NAMES = re.compile(
    r"(?:^|[，。；：、\s]|由|据|与|和|向|来自|采访)"
    r"([王李张刘陈杨黄赵吴周徐孙马朱胡郭何林高罗郑梁谢宋唐许韩冯邓曹彭曾肖萧田董潘袁于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶顾毛郝龚邵万钱严覃武戴莫孔向汤齐乔文安][\u4e00-\u9fff]{1,2})"
    r"(?=表示|指出|认为|负责|强调|提到|介绍说|教授|博士|宣布|透露|提出)"
)
_ORGS = re.compile(
    r"(?:^|[，。；：、\s]|由|在|来自|加入|就读于)([\u4e00-\u9fff]{2,6}?(?:大学|学院|研究院|实验室|集团|公司|银行))"
)
_PRODUCTS = re.compile(r"Qwen|Gemini|Claude|ChatGPT|Llama|通义千问|文心一言", re.I)
_IDENTIFIERS = re.compile(r"OpenAI|DeepMind|Google|Anthropic|DeepSeek|Microsoft|Meta|"
                          r"腾讯|阿里巴巴|字节跳动|微软|谷歌|华为|百度|小米|清华大学|北京大学", re.I)
_UP = re.compile(r"上升|增长|增加|提升|提高|上涨|升至|升到|增至|增到|变高|延长|"
                 r"\b(?:increas(?:e[ds]?|ing)|rose|grew|higher|raised)\b", re.I)
_DOWN = re.compile(r"下降|降低|减少|下跌|缩短|降至|降到|减至|减到|下滑|变低|"
                   r"\b(?:decreas(?:e[ds]?|ing)|reduc(?:e[ds]?|ing)|fell|dropped|lower)\b", re.I)
_POLARITY = re.compile(
    r"(不再|不能|不会|没有|并未|无法|未能|未曾|并非|不是|不|未|没|无)?(?:已经|可以|能够|成功|仍然|再)?"
    r"(支持|允许|通过|批准|可行|有效|安全|具备|启用|提供|实现|完成|采用|达标|上线|"
    r"需要|适用|存在|发生|达到|发布|增长|增加|上升|下降|减少|提高|降低|成功|满足|开放|兼容|联网|运行|访问|使用|上传|下载)"
    r"|\b((?:does |did |is |was )?not |never |cannot )?(supports?|allows?|passed|available|enabled|failed)\b",
    re.I,
)


def _integer(text):
    if all(c in _DIGITS for c in text):
        return int("".join(str(_DIGITS[c]) for c in text))
    total = group = digit = 0
    for char in text:
        if char in _DIGITS:
            digit = _DIGITS[char]
        elif _SCALE[char] < 10000:
            group += (digit or 1) * _SCALE[char]
            digit = 0
        else:
            total += (group + digit or 1) * _SCALE[char]
            group = digit = 0
    return total + group + digit


def _measurements(text):
    text = re.sub(r"\b\d{2}:\d{2}-\d{2}:\d{2}\b", "", text)
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    # In “二千克” 千 belongs to the unit, whereas in “二千元” it is a multiplier.
    text = re.sub(r"(?<=[零〇一二两三四五六七八九十百\d])千(?=[克米])", " 千", text)
    for match in _MEASUREMENT.finditer(text):
        number, unit = match["num"], (match["unit"] or "").lower()
        if len(number) > 64:
            continue
        if not number.lstrip("+-")[0].isdigit():
            # Ignore incidental numerals in phrases such as “一个方案” and “统一”.
            if not unit and not match["pct"] and len(number) == 1:
                continue
            if (number == "一" and unit in {"项", "份", "条"}) or (
                    not unit and re.fullmatch(r"[一二三四五六七八九]{2}", number)):
                continue
            whole, _, fraction = number.lstrip("+-").partition("点")
            value = Decimal(str(_integer(whole)) + "." + "".join(str(_DIGITS[c]) for c in fraction))
            if number.startswith("-"):
                value = -value
        else:
            value = Decimal(number)
        scale = match["scale"]
        if scale == "千" and unit in {"克", "米"}:
            unit = scale + unit
        elif scale:
            value *= 10**12 if scale == "万亿" else _SCALE[scale]
        unit = "%" if match["pct"] else _UNITS.get(unit, unit)
        if unit in _CONVERSIONS:
            unit, factor = _CONVERSIONS[unit]
            value *= Decimal(factor)
        label = _METRIC.search(text[max(0, match.start()-32):match.start()])
        yield label[1].casefold() if label else "", (value, unit)


def _quantities(text):
    return [value for _, value in _measurements(text)]


def _binding_issues(details, originals):
    by_metric = defaultdict(set)
    for name, value in originals:
        if name:
            by_metric[name].add(value)
    return ["metric and value differ from source"] if any(
        name in by_metric and value not in by_metric[name] for name, value in details
    ) else []


def _polarities(text):
    result = set()
    for match in _POLARITY.finditer(text):
        cn_neg, cn_action, en_neg, en_action = match.groups()
        result.add(((cn_action or en_action).lower().removesuffix("s"), bool(cn_neg or en_neg)))
    return result


def _direction(text):
    return {i for i, pattern in enumerate((_UP, _DOWN)) if pattern.search(text)}


def _metric_directions(text):
    pairs = set()
    for direction, pattern in enumerate((_UP, _DOWN)):
        for change in pattern.finditer(text):
            label = _METRIC.search(text[max(0, change.start()-32):change.start()])
            if label:
                pairs.add((label[1].casefold(), direction))
    return pairs


def _conditions(text):
    # Match restriction wording while allowing punctuation and equivalent units.
    # The numeric comparison separately checks quantities and their dimensions.
    return Counter(re.sub(r"\s+", "", _MEASUREMENT.sub("#", clause)).casefold()
                   for clause in _CONDITION_BODY.findall(text))


def _object_negations(text):
    """Keep opposing uses of the same verb apart (online vs offline support)."""
    bindings = set()
    for match in _POLARITY.finditer(text):
        if match[2]:
            obj = re.match(r"(?:了|对)?([\u4e00-\u9fffA-Za-z]{2,8})", text[match.end():])
            if obj:
                bindings.add((match[2], obj[1], bool(match[1])))
    return bindings


def _bypasses_condition(detail, source):
    if not re.search(r"直接|无条件|无需|不必|随时|任意|所有用户", detail):
        return False
    for gate in re.finditer(r"(?:只有|仅当)[^。！？\n]{1,60}?(?:才(?:能|可|可以)?|方可)([^。！？；，,\n]{2,30})", source):
        action = gate[1].strip()
        if action in detail and gate[0] not in detail:
            return True
    return False


def proofreading_issues(candidate, original):
    """Unlike a summary, a proofread window must retain the source facts."""
    candidate, original = (unicodedata.normalize("NFKC", s).strip() for s in (candidate, original))
    if candidate == original:
        return []
    issues = contradiction_issues(candidate, original)
    if Counter(_quantities(candidate)) != Counter(_quantities(original)):
        issues.append("数值、单位或出现次数改变")
    if _direction(candidate) != _direction(original):
        issues.append("变化方向改变或缺失")
    if _polarities(candidate) != _polarities(original):
        issues.append("动作或否定关系改变")
    if len(_NEGATION.findall(candidate)) != len(_NEGATION.findall(original)):
        issues.append("否定词数量改变")
    if (Counter(_CONDITIONS.findall(candidate)) != Counter(_CONDITIONS.findall(original))
            or _conditions(candidate) != _conditions(original)):
        issues.append("条件或范围限定改变")
    return issues


def _entities(text):
    # Compare like roles. A speaker's name can be implicit in a first-person answer.
    entities = {
        "person": set(_NAMES.findall(text)),
        "organization": {name for name in _ORGS.findall(text)
                         if not re.search(r"的|些|这个|不同|所有|创业|前沿|科技", name)},
        "identifier": set(_IDENTIFIERS.findall(text)),
        "product": set(_PRODUCTS.findall(text)),
        "model": set(),
    }
    for token in _MODEL.findall(text):
        if any(c.isdigit() for c in token):
            entities["model"].add(token)
    return entities


def contradiction_issues(detail, source, *, claim=False):
    """Compare an evidence cell to its anchor, or a broader claim to its whole window."""
    detail, source = (unicodedata.normalize("NFKC", s).strip() for s in (detail, source))
    if not detail or detail == source:
        return []
    measurements, baseline = list(_measurements(detail)), list(_measurements(source))
    issues = _binding_issues(measurements, baseline)
    if _bypasses_condition(detail, source):
        issues.append("required condition contradicted")
    values = [v for _, v in measurements]
    originals = [v for _, v in baseline]
    if claim:
        # Claims summarize a whole conversation window and may introduce context.
        # Only compare measurements with an explicit counterpart in that window.
        values = [(v, u) for v, u in values if u and any(unit == u for _, unit in originals)]
        values = [(v % 100 if u == "年" and v >= 2000 and (v % 100, u) in originals else v, u)
                  for v, u in values]
    if values:
        # Preserve order for a transition. A summary may omit other measurements.
        if len(values) > 1 and re.search(r"从|由|到|至|\bfrom\b|→", detail, re.I):
            remaining = iter(originals)
            if not all(value in remaining for value in values):
                issues.append("measurement sequence differs from source")
        elif any(value not in originals for value in values):
            issues.append("number, percentage or unit differs from source")
    direction, original = _direction(detail), _direction(source)
    if direction and original and direction.isdisjoint(original):
        issues.append("direction contradicts source")
    elif direction and len(original) > 1:
        trends = _metric_directions(source)
        if any((name, 1 - trend) in trends and (name, trend) not in trends
               for name, trend in _metric_directions(detail)):
            issues.append("metric direction contradicts source")
    polarity, original_polarity = _polarities(detail), _polarities(source)
    if any((word, not neg) in original_polarity and (word, neg) not in original_polarity
           for word, neg in polarity):
        issues.append("negation contradicts source")
    if any((word, True) in original_polarity and (word, False) in original_polarity
           for word, _ in polarity):
        objects = _object_negations(source)
        if any((verb, obj, not neg) in objects and (verb, obj, neg) not in objects
               for verb, obj, neg in _object_negations(detail)):
            issues.append("negation linked to wrong object")
    folded = source.casefold()
    original_names = _entities(source)
    for role, names in _entities(detail).items():
        if role == "model":
            missing = {n.casefold() for n in names} - {n.casefold() for n in original_names[role]}
        else:
            missing = original_names[role] and any(n.casefold() not in folded for n in names)
        if missing:
            issues.append(f"{role} differs from source")
    return issues
