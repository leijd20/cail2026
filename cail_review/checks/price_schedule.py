from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise

from cail_review.base.textutil import parse_chinese_amount

NUM = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"

BLANK = r"(?:【[^】]{0,24}】|_{2,}|待填(?:写)?)"

VALUE = rf"(?:{NUM}万?|{BLANK})"

UNITS = r"平方米|立方米|千克|公斤|套|株|米|件|台|吨|支|个|袋|箱|册|张|瓶|块|组|卷|包|只|副|辆|对|批"

CELL = re.compile(
    rf"\s*(?:[¥￥]|人民币)?\s*(?P<v>{VALUE})\s*(?:元(?:\s*/\s*(?:{UNITS}))?|[（(](?:{UNITS})[）)]|{UNITS})?\s*"
)

LINE = re.compile(
    rf"(?<![\d.,])(?P<q>{NUM})\s*(?P<unit>{UNITS})\s*[,，、]\s*单价\s*[为：:]?\s*(?:人民币)?\s*(?P<u>{NUM})\s*元(?:\s*/\s*(?P<per>{UNITS}))?\s*[,，、]\s*(?:金额|小计|总价值|合价)\s*[为：:]?\s*(?P<a>{VALUE})\s*元"
)

CAP = re.compile(
    r"[零壹贰叁肆伍陆柒捌玖拾][零壹贰叁肆伍陆柒捌玖拾佰仟万萬亿]*(?=[元圆](?:整|正|[，。；）)\s]|$))"
)

CASH = re.compile(rf"(?<![\d.,])(?P<v>{VALUE})(?=\s*[元圆])")

TOTAL = re.compile(
    r"^(?:(?:报价[表单]?|本表|清单|货款|价税)?(?:合计|总合计)|总报价|总价(?:大写|[（(：:])|合同总价|全部货款总额)"
)

BLOCK = re.compile(
    r"折扣|优惠率|[零一二三四五六七八九\d.]+折(?:优惠|结算|计价)|买.{0,4}赠|另(?:行)?(?:加收|计收)|(?:另计|另付)(?:运费|税费)|换算系数|阶梯计价|作废|仅作历史|以.{0,8}(?:变更单|新清单|补充清单).{0,3}为准"
)

DISCOUNT = re.compile(
    r"(?:本次逐项计价[，,]\s*)?(?:本表|清单|报价表|明细表)第([一二三四五六七八九]|[1-9]\d?)"
    r"(?:项|行)(?:商品|产品|货物)?(?:享受?|按)([一二三四五六七八九]|[1-9](?:\.\d+)?)折(?:优惠|结算|计价)?[。；;]?"
)


def discount_terms(pp):
    hits = []
    for pid, text in pp.items():
        match = DISCOUNT.fullmatch(text.strip())
        if match:
            numbers = str.maketrans("一二三四五六七八九", "123456789")
            hits.append(
                (
                    pid,
                    int(match[1].translate(numbers)),
                    Decimal(match[2].translate(numbers)) / 10,
                )
            )
        elif BLOCK.search(text):
            return None
    if hits and any(
        re.search(
            r"(?:优惠|折让).{0,18}(?:未生效|未获|撤销|取消|不再|有待|须经)|(?:取消|撤销|不适用).{0,8}(?:优惠|折让)",
            s,
        )
        for s in pp.values()
    ):
        return None
    return hits if len(hits) <= 1 else None


def value(text):
    if not re.fullmatch(NUM + r"万?", text):
        return None
    return Decimal(text.rstrip("万").replace(",", "")) * (10000 if text.endswith("万") else 1)


@dataclass(frozen=True)
class Cell:
    pid: int
    start: int
    end: int
    text: str

    def number(self):
        return value(self.text)


@dataclass(frozen=True)
class Item:
    qty: Cell
    price: Cell
    amount: Cell

    def product(self):
        q, u = self.qty.number(), self.price.number()
        if q is None or u is None or min(q, u) <= 0:
            return None
        ans = q * u
        # A rounding rule is required for sub-cent amounts.
        return ans if ans == ans.quantize(Decimal(".01")) else None


@dataclass
class Schedule:
    items: list
    summary: int
    mode: str


def token(p, m, g="v", offset=0):
    a, b = m.span(g)
    return Cell(p, offset + a, offset + b, m[g])


def inline(p, s):
    matches = list(LINE.finditer(s))
    if len(matches) != 1:
        return None
    m = matches[0]
    if m["per"] and m["unit"] != m["per"]:
        return None
    return Item(*(token(p, m, x) for x in ("q", "u", "a")))


def columns(cells):
    if any(re.search(r"折扣|税率|调整|另计|汇率|折让|优惠|扣减", s) for s in cells):
        return None
    groups = []
    for pat in (
        r"^(?:暂定|采购|计划)?数量",
        r"^(?:含税)?单价|^报酬[（(]单价",
        r"^(?:金额|小计|合价|合计|总金额|总价)|^报酬[（(]金额",
    ):
        idx = [i for i, s in enumerate(cells) if re.search(pat, s.strip())]
        if len(idx) != 1:
            return None
        groups.append(idx[0])
    return groups


def fields(s):
    cuts = [m.start() for m in re.finditer(r"[|│]", s)]
    if len(cuts) < 2:
        return []
    return [(lo + 1, s[lo + 1 : hi]) for lo, hi in pairwise(cuts)]


def table_item(pids, vals, idx, head):
    matched = []
    for k in idx:
        if k >= len(vals):
            return None
        offset, txt = vals[k]
        m = CELL.fullmatch(txt)
        if k == idx[2] and not txt.strip():
            matched.append(Cell(pids[k], offset + len(txt), offset + len(txt), ""))
            continue
        if not m:
            return None
        matched.append(token(pids[k], m, offset=offset))
    # Quantities expressed in kilograms cannot be multiplied by a per-box price.
    units = set()
    q, u, _ = idx
    for candidate in (vals[q][1], head[q]):
        units.update(re.findall(rf"({UNITS})(?:[）)]|\s*$)", candidate))
    for candidate in (vals[u][1], head[u]):
        units.update(re.findall(rf"/\s*({UNITS})", candidate))
    for k, h in enumerate(head):
        if h.strip() in ("单位", "计量单位") and re.fullmatch(UNITS, vals[k][1].strip()):
            units.add(vals[k][1].strip())
    canonical = {"公斤": "千克"}
    if len({canonical.get(unit, unit) for unit in units}) > 1:
        return None
    return Item(*matched)


def summary_after(ps, pp, i):
    if i >= len(ps):
        return None
    if re.fullmatch(r"\s*(?:报价已含税|以下为含税金额)[。；]?\s*", pp[ps[i]]):
        i += 1
    if i >= len(ps):
        return None
    p = ps[i]
    s = pp[p].strip(" \t|│")
    if not TOTAL.match(s):
        return None
    if any(totals(p, pp[p])):
        return p
    if re.fullmatch(r"(?:合计|总计|总价|金额合计)(?:[（(]元[）)])?[：:]?", s) and i + 1 < len(ps):
        next_text = pp[ps[i + 1]].strip()
        if CELL.fullmatch(next_text) or CAP.match(next_text):
            return ps[i + 1]
    return None


def schedules(pp):
    ps = sorted(pp)
    out = []
    i = 0
    while i < len(ps):
        p = ps[i]
        s = pp[p]
        cursor = i
        items = []
        mode = ""
        row = inline(p, s)
        if row:
            mode = "inline"
            while cursor < len(ps) and (row := inline(ps[cursor], pp[ps[cursor]])):
                items.append(row)
                cursor += 1
        elif "|" in s and (idx := columns([v for _, v in fields(s)])):
            mode = "markdown"
            width = len(fields(s))
            cursor += 1
            if cursor < len(ps) and re.fullmatch(r"[|│\s\-:]+", pp[ps[cursor]]):
                cursor += 1
            while cursor < len(ps) and "|" in pp[ps[cursor]]:
                k = ps[cursor]
                vs = fields(pp[k])
                if len(vs) != width:
                    break
                row = table_item([k] * width, vs, idx, [v for _, v in fields(s)])
                if row is None:
                    break
                items.append(row)
                cursor += 1
        elif s.strip() == "序号":
            mode = "vertical"
            h = i + 1
            while h < min(i + 18, len(ps)) and pp[ps[h]].strip() not in ("1", "01"):
                h += 1
            names = [pp[q].strip() for q in ps[i:h]]
            idx = columns(names)
            width = len(names)
            if h == len(ps) or not idx or width < 4:
                i += 1
                continue
            cursor = h
            while cursor + width <= len(ps) and pp[ps[cursor]].strip() in (
                str(len(items) + 1),
                f"{len(items) + 1:02d}",
            ):
                sub = ps[cursor : cursor + width]
                row = table_item(sub, [(0, pp[k]) for k in sub], idx, names)
                if row is None:
                    break
                items.append(row)
                cursor += width
        if len(items) >= 2 and (summary := summary_after(ps, pp, cursor)) is not None:
            out.append(Schedule(items, summary, mode))
        i = max(i + 1, cursor)
    return out


def totals(p, s):
    # Breakdowns and later sentences may quote freight, tax or individual items.
    s = re.split(r"其中|[。；;\n]|另行|另含|不含|另计|运费|税额|预付款|分期款", s, maxsplit=1)[0]
    cells = [token(p, m) for m in CASH.finditer(s)]
    if not cells and "|" in s:
        parts = [(start, t) for start, t in fields(s) if t.strip()]
        if (
            len(parts) == 2
            and TOTAL.match(parts[0][1].strip())
            and (m := CELL.fullmatch(parts[1][1]))
        ):
            cells = [token(p, m, offset=parts[1][0])]
    if not cells and (m := CELL.fullmatch(s)):
        cells = [token(p, m)]
    caps = [token(p, m, 0) for m in CAP.finditer(s)]
    if (
        len(cells) > 1
        or len(caps) > 1
        or any(v.number() is None and re.search(r"大写[）)\s：:]*$", s[: v.start]) for v in cells)
    ):
        return [], []
    return cells, caps


def upper(t):
    return parse_chinese_amount(t.replace("萬", "万") + "元")


def contract_totals(pp, summary):
    result = []
    for p, s in pp.items():
        if p == summary:
            continue
        for clause in re.split(r"[。；;\n]", s):
            if not re.match(r"\s*(?:本)?合同(?:总金额|总价款|金额|总价)\s*(?:为|[：:])", clause):
                continue
            cash, cap = totals(p, clause)
            for c in cash:
                if c.number() is not None:
                    result.append((p, c.text, c.number()))
            result.extend((p, c.text, upper(c.text)) for c in cap)
    return result


def rendered(n, old):
    ten_thousands = old.endswith("万")
    if ten_thousands:
        n = n / 10000
    decimals = len(old.rstrip("万").partition(".")[2]) if value(old) is not None else 0
    needed = max(0, -n.normalize().as_tuple().exponent)
    return format(n, ("," if "," in old else "") + "." + str(max(decimals, needed)) + "f") + (
        "万" if ten_thousands else ""
    )


def outcome(pp, cur):
    changes = {}
    evidence = []
    # Near-duplicate lists, price amendments and signed discount riders can change which total is operative.
    discounts = discount_terms(pp)
    if discounts is None:
        return changes, evidence
    originals = schedules(pp)
    new = {(a.summary, a.mode): a for a in schedules(cur)}
    for a in originals:
        b = new.get((a.summary, a.mode))
        if b is None or len(a.items) != len(b.items):
            continue
        products = [r.product() for r in a.items]
        if any(v is None for v in products):
            continue
        if discounts:
            _, line, rate = discounts[0]
            if len(originals) != 1 or line > len(products) or not (0 < rate < 1):
                continue
            reduced = products[line - 1] * rate
            if a.items[line - 1].amount.number() != reduced or reduced != reduced.quantize(
                Decimal(".01")
            ):
                continue
            products[line - 1] = reduced
        total = sum(products)
        p = a.summary
        original, caps = totals(p, pp[p])
        draft, dcaps = totals(p, cur[p])
        if not (original or caps) or len(draft) != len(original) or len(dcaps) != len(caps):
            continue
        official_values = {v.number() for v in original if v.number() is not None} | {
            upper(v.text) for v in caps
        }
        amounts = [r.amount.number() for r in a.items]
        elsewhere = contract_totals(pp, p) if len(originals) == 1 else []
        support = {v for _, _, v in elsewhere}
        if support and total not in support and total not in official_values:
            continue
        if (
            total not in official_values
            and support != {total}
            and not (not official_values and amounts == products)
        ):
            continue
        # Two compensating factor errors can preserve the total. Do not move money between such rows.
        ambiguous_allocation = None not in amounts and sum(amounts) == total and amounts != products
        if ambiguous_allocation:
            continue
        if any(
            o.qty.pid != n.qty.pid
            or o.amount.pid != n.amount.pid
            or o.price.pid != n.price.pid
            or o.qty.number() != n.qty.number()
            or o.price.number() != n.price.number()
            for o, n in zip(a.items, b.items)
        ):
            continue
        actions = []
        for src, r, v in zip(a.items, b.items, products):
            if r.amount.number() != v:
                text = src.amount.text if src.amount.number() == v else rendered(v, r.amount.text)
                actions.append((r.amount, text))
        for src, q in zip(original, draft):
            if q.number() != total:
                text = src.text if src.number() == total else rendered(total, q.text)
                actions.append((q, text))
        # Reuse the spelling of the independently verified amount from the original contract.
        source_caps = [v.text for v in caps if upper(v.text) == total]
        if any(upper(v.text) != total for v in dcaps) and len(set(source_caps)) != 1:
            continue
        actions.extend((v, source_caps[0]) for v in dcaps if upper(v.text) != total)
        for cell, to in actions:
            changes.setdefault(cell.pid, []).append((cell.start, cell.end, to))
        if actions:
            evidence.append(
                {
                    "method": a.mode,
                    "summary": p,
                    "rows": [
                        [
                            r.qty.pid,
                            r.qty.text,
                            r.price.pid,
                            r.price.text,
                            r.amount.pid,
                            str(v),
                        ]
                        for r, v in zip(a.items, products)
                    ],
                    "total": str(total),
                    "verified_discounts": [[pid, idx, str(rate)] for pid, idx, rate in discounts],
                    "independent_quotes": [c.text for c in original + caps],
                    "contract_totals": [[q, text, str(v)] for q, text, v in elsewhere],
                    "affected": sorted({x.pid for x, _ in actions}),
                    "issue_types": [
                        [
                            x.pid,
                            "missing_element"
                            if not x.text or re.fullmatch(BLANK, x.text)
                            else "inconsistency",
                        ]
                        for x, _ in actions
                    ],
                }
            )
    result = {}
    for pid, edits in changes.items():
        text = cur[pid]
        right = len(text)
        for lo, hi, v in sorted(edits, reverse=True):
            if hi > right:
                raise ValueError("Overlapping price fields")
            text = text[:lo] + v + text[hi:]
            right = lo
        if text != cur[pid]:
            result[pid] = text
    return result, evidence


def plan(pp, current):
    _, raw = outcome(pp, pp)
    edits, proofs = outcome(pp, current)
    labels = {(p, kind) for proof in raw for p, kind in proof["issue_types"]}
    return edits, labels, proofs
