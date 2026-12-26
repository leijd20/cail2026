from __future__ import annotations

import re
from decimal import Decimal

PACK = "【包装规格】"

SCOPE = "【平面设计类型】"

UNIT = r"千克|公斤|毫升|升|克|kg|ml|g|l"

BOX = r"袋|盒|瓶|箱|包|桶|罐"

NUMBER = r"\d+(?:\.\d+)?"

SIZE = re.compile(rf"(?<![\d.])({NUMBER})\s*({UNIT})\s*[/／]\s*({BOX})", re.IGNORECASE)

NET = re.compile(
    rf"每({BOX})净(?:重|含量)(?:为|是|[:：])?\s*({NUMBER})\s*({UNIT})(?![a-z\d.])",
    re.IGNORECASE,
)

CANCEL = re.compile(r"取消|废止|不再适用|另定|不包括|不适用|替代|作废|另行确定|原规格|仅供参考")

SCOPE_EX = re.compile(
    r"部分|可选|备选|拟|例如|示例|另行委托|第三方|另案|其他项目|其它项目|原定|不含|排除|不予|不包括|除外|仅包括部分"
)

SCOPE_PATTERNS = [
    re.compile(
        r"(?:完成\s*(?:乙方(?:完成|承接))?\s*甲方委托的)\s*([^，,。；;：:【】]{2,85}?)\s*工作为准"
    ),
    re.compile(
        r"(?:本项目|本合同)(?:项下|的)?(?:平面)?设计(?:服务)?范围(?:为|是|[:：])\s*([^，,。；;：:【】]{2,85})(?=[。；;]|$)"
    ),
]

FACTORS = {
    "kg": ("mass", 1000),
    "公斤": ("mass", 1000),
    "千克": ("mass", 1000),
    "克": ("mass", 1),
    "g": ("mass", 1),
    "升": ("volume", 1000),
    "l": ("volume", 1000),
    "毫升": ("volume", 1),
    "ml": ("volume", 1),
}


def quantity(number, unit, box):
    kind, factor = FACTORS[unit.lower()]
    return kind, Decimal(number) * factor, box


def subject(t):
    m = re.search(r"适合([\u4e00-\u9fff]{1,16}?)(?:运输|贮存)", t)
    if not m:
        m = re.search(
            r"(?:^|[，。；：])(?:本次|本合同项下|本批)?([\u4e00-\u9fff]{1,15}?)的(?:内袋|外箱)?包装规格",
            t,
        )
    return m[1] if m else None


def topic_prefix(s, start):
    return re.split(r"[,，。；;：:、\n]", s[:start])[-1].strip()


def pack_value(raw, cur, p, target):
    product = subject(target)
    if not product:
        return None
    sentence = next((s for s in re.split(r"[。；;]", target) if PACK in s), "")
    masses = list(NET.finditer(sentence))
    if len(masses) != 1 or re.search(r"毛重|不得超过|不低于|不少于|约为|暂定", sentence):
        return None
    m = masses[0]
    key = quantity(m[2], m[3], m[1])
    if not any(quantity(z[2], z[3], z[1]) == key for z in NET.finditer(raw[p])):
        return None
    if product != subject(raw[p]) and product not in raw[min(raw)]:
        return None
    for s in (*raw.values(), *cur.values()):
        if CANCEL.search(s) and ("规格" in s or "包装" in s):
            return None
    vals = {}
    # A specification can state both outer and inner net contents. Read the inner
    # row only when the target explicitly identifies that packaging layer.
    nested = re.compile(
        rf"{re.escape(product)}每(?:箱|盒|包)[^，,（(。；;]{{1,20}}[（(]内含\d+({BOX})[，,]每\1({NUMBER})\s*({UNIT})[）)]",
        re.IGNORECASE,
    )
    for q, s in cur.items():
        if (
            q == p
            or "规格" not in s
            or re.search(r"上限|下限|示例|参考|建议|备选|拟用|原定|不得|不超过|不低于|毛重", s)
        ):
            continue
        if re.search(r"(?:或|二选一|暂定|更改为)", s) and len(list(SIZE.finditer(s))) > 1:
            continue
        single = re.search(r"(?:本次采购|本批供应)([^，,。；;：:]{1,16})[,，]", s)
        prev = cur.get(q - 1, "").strip()
        item = re.fullmatch(r"(?:产品|货物|商品)名称\s*[:：]\s*([^。；;、，,]{1,24})", prev)
        if "内" + m[1] + "包装规格" in target:
            for z in nested.finditer(s):
                if z[0] in raw[q] and z[1] == m[1]:
                    vals[quantity(z[2], z[3], z[1])] = (z[2] + z[3] + "/" + z[1], q)
        for size in SIZE.finditer(s):
            if size[0] not in raw[q]:
                continue
            prefix = topic_prefix(s, size.start())
            # Product-specific list entry, a single stated purchase, or a specification
            # immediately under the named item. Exclude a line assigned to another product.
            explicit = prefix == product or prefix == product + "采用"
            sole = not prefix and (
                single
                and single[1] == product
                or item
                and re.fullmatch(r"(?:进口|国产)?" + re.escape(product), item[1])
            )
            if explicit or sole:
                vals[quantity(*size.groups())] = (size[0], q)
    return vals[key] if vals.keys() == {key} else None


def scope_value(raw, cur, p, target):
    if not re.search(
        r"(?:仅提供平面设计.{0,15}具体设计类型|平面设计类型)(?:为|是|[:：])" + re.escape(SCOPE),
        target,
    ):
        return None
    evidence = {}
    for q, s in cur.items():
        if q == p:
            continue
        if any("设计" in t and CANCEL.search(t) for t in (raw[q], s)):
            return None
        for pat in SCOPE_PATTERNS:
            # The reviewer can add a separate acceptance condition after the
            # named work. Its unmodified name is still attested in the signed scope.
            original = raw[q].replace("宣转海报", "宣传海报")
            for m in pat.finditer(original):
                val = m[1].strip()
                clause = re.split(r"[。；;]", original[: m.start()])[-1] + m[0]
                signed_sentences = [part for part in re.split(r"[。；;]", s) if val in part]
                if not signed_sentences or any(SCOPE_EX.search(part) for part in signed_sentences):
                    continue
                if SCOPE_EX.search(clause) or not val.endswith(("设计", "排版", "制作")):
                    continue
                # Each listed deliverable must be a design discipline. Do not use an
                # undivided event, consulting project or installation scope.
                parts = re.split(r"以及|及|和|、", val)
                if not all(
                    re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{1,32}(?:设计|排版)", z) for z in parts
                ):
                    continue
                # Accept a spelling correction only if the raw clause independently
                # supports exactly the same phrase after this lexical normalization.
                if val not in s or not all(
                    re.search(
                        r"平面|视觉|海报|封面|图册|标识|导视|版式|宣传册|排版|插画|商标|标志|标贴|标牌|彩页|包装|字体|广告|画册",
                        part,
                    )
                    for part in parts
                ):
                    continue
                evidence[val] = q
    return next(iter(evidence.items())) if len(evidence) == 1 else None


def edits(raw, cur, pids):
    rows = []
    for p in sorted(pids):
        for marker, reader in ((PACK, pack_value), (SCOPE, scope_value)):
            if raw[p].count(marker) != 1 or cur[p].count(marker) != 1:
                continue
            result = reader(raw, cur, p, cur[p])
            if result:
                value, q = result
                rows.append({"p": p, "marker": marker, "value": value, "source": q})
    return rows


def apply(current, rows):
    result = {}
    for r in rows:
        p = r["p"]
        s = result.get(p, current[p])
        if s.count(r["marker"]) != 1:
            raise ValueError("Missing or duplicated field")
        result[p] = s.replace(r["marker"], r["value"], 1)
    return result
