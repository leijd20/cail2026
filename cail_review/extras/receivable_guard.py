from __future__ import annotations

import re
from decimal import Decimal

from cail_review.checks.stance_gate import apply_review
from cail_review.rules.duty_alignment import ACTORS
from cail_review.rules.rematch import indices

VETO = re.compile(
    r"另有约定|另行约定|相反约定|另行协商|另有规定|例外|除外|有权选择|备选|举例|示例|例如|特别约定|优先适用|另行结算|不适用|补充协议|除非|双方互|任何一方|均应|丙方|丁方|_{2}|【|如下之一"
)

RATE = r"(?:\d+(?:\.\d+)?[%‰]|[万千]分之[一二三四五六七八九])"

NUMBER = re.compile(RATE)

BOUND = re.compile(r"上限|封顶|累计不超过|不得超过|最高不超过|不高于|至多|最低|不低于|减免|限额")


def number(value):
    if "分之" in value:
        return Decimal("一二三四五六七八九".index(value[-1]) + 1) / (
            10000 if value.startswith("万") else 1000
        )
    return Decimal(value[:-1]) / (100 if value.endswith("%") else 1000)


def tight(text):
    return re.sub(r"\s+", "", text).replace("％", "%").replace(",", "，").replace(";", "；")


def reduced_rate(s, t, you, other):
    """One change to an explicit rate immediately before a directed payment."""
    if BOUND.search(s + t) or s.count("支付违约金") != 1 or s.count("违约金") > 3:
        return
    if len(NUMBER.findall(s)) != 1 or len(NUMBER.findall(t)) != 1:
        return
    m = NUMBER.search(s)
    a = m[0]
    b = NUMBER.search(t)[0]
    if s.replace(a, b) != t or not 0 < number(b) < number(a) <= 1:
        return
    before, after = s[: m.start()], s[m.end() :]
    if not re.match(r"(?:的标准)?向" + you + r"支付违约金[。；，]", after):
        return
    if not re.search(
        r"(?:金额|价款|造价|货款|款额|总额|应付款|服务费用)(?:的)?(?:每日|每天|按日)?$",
        before,
    ):
        return
    if not re.search(other + r"(?:应|须|需|未|违|逾期|不能|迟延|擅自|无故|不履行)", before):
        return
    if re.search(
        r"无需|无须|不应|不必|免于|不再|不得|免除|不向|不支付|不按以下|无权|不承担|不适用|取消|仅供|违约方|守约方|(?<!不)可不|"
        + you
        + r"(?:逾期|违约|应当?向|须向|应按|应支付)",
        s,
    ):
        return
    return a, b


def expenses(s, t, you, other):
    # A strict subset of enumerated costs with the same payer and payee.
    m = re.fullmatch(
        r"(?:\d+[.、])?"
        + other
        + r"违反本合同约定，除应按照本合同约定赔偿损失外，还应赔偿"
        + you
        + r"由此产生的([一-龥、]+?)等一切费用。",
        s,
    )
    if not m:
        return False
    prefix = s[: m.start(1)]
    n = re.fullmatch(
        re.escape(prefix) + r"合理([一-龥、]+?)等直接费用(?:，但以实际发生且合理必要者为限)?。",
        t,
    )
    if not n:
        return False
    costs = set(m[1].split("、"))
    keep = set(n[1].split("、"))
    return (
        len(keep) >= 2
        and keep < costs
        and all(x.endswith(("费", "款")) and len(x) <= 7 for x in costs)
    )


def changed_fee(s, t, you, other):
    # A single positive parenthetical allocation. Check uniqueness of the charge separately.
    m = re.search(
        r"(施工用水|现场用水|施工用电|运输|装卸|安装|仓储)[（(]费用由" + other + r"承担[）)]",
        s,
    )
    if (
        m
        and s.count("费用由") == 1
        and s.replace("费用由" + other + "承担", "费用由" + you + "承担") == t
    ):
        return m[1][-4:]


def transferred_bill(s, t, you, other):
    m = re.search(
        other
        + r"应按[^。，；：]{2,24}(?:挂牌价|市场价|单价|结算价)向"
        + you
        + r"支付(该部分(?:燃油|燃料|材料|运输|仓储|装卸)费用)。",
        s,
    )
    if m and s.count(m[0]) == 1:
        sale = m[1] + "由" + you + "承担，" + other + "无需支付。"
        if s.replace(m[0], sale) == t:
            return m[1]


def new_cap(s, t, you, other):
    if (
        BOUND.search(s)
        or s.count("支付违约金") != 1
        or not re.search(other + r"(?:未|违|逾期|迟延|应|不履行)", s)
    ):
        return False
    pattern = (
        r"(?:每逾期一日，|每日|每天)?按(?:照)?(?:本)?(工程预算造价|合同总金额|逾期金额|未付金额|合同总价款|逾期应付款|货款总额)的?("
        + RATE
        + ")向"
        + you
        + "支付违约金"
    )
    m = re.search(pattern, s)
    if not m or not 0 < number(m[2]) <= 1:
        return False
    if re.search(
        r"无须|无需|免于|不应|不承担|不得|可不|不再|" + you + r"(?:未|违约|逾期|应按|应向)",
        s,
    ):
        return False
    match = re.fullmatch(
        re.escape(s[: m.end()])
        + r"，累计不超过"
        + m[1]
        + r"的("
        + RATE
        + r")"
        + re.escape(s[m.end() :]),
        t,
    )
    return bool(
        match
        and 0 < number(match[1]) <= 1
        and (number(match[1]) < number(m[2]) or re.search("逾期一日|每日|每天|按日", s))
    )


def refit(s, t, you, other):
    a = other + "进行的装修由" + you + "获得，" + you + "也不作任何补偿。"
    if not s.endswith(a) or "装修费用由" + other + "自负" not in s:
        return False
    b = (
        other
        + "进行的装修中可移动部分由"
        + other
        + "自行带走，不可移动部分由"
        + you
        + "按届时评估残值向"
        + other
        + "补偿后取得。"
    )
    return s[: -len(a)] + b == t


def linked(s, t, rate, after, you, other):
    a = "专项约定，以合同总金额的" + rate + "计付违约金，不再按本款"
    return (
        s.count(a) == 1
        and "擅自转租、转借行为" in s
        and "向" + you + "支付违约金" in s
        and other + "应按照合同总金额" in s
        and t == s.replace(a, a.replace(rate, after))
    )


def decide(p, orig, draft, you, other, flags):
    s, t = orig[p], draft[p]
    if (
        s == t
        or VETO.search(s + t)
        or re.search(
            r"不包括|不得按|不适用|以下无效|已作废|无效条款|仅供|取代|不含|不属于|废止|免予|取消|条件不成就|不用支付|无义务|不要求|另附|不得理解|负数|[-−]\d",
            s,
        )
    ):
        return

    def elsewhere(pattern, skip=()):
        return any(
            re.search(pattern, x[q])
            for q in orig
            if q != p and q not in skip
            for x in (orig, draft)
        )

    item = changed_fee(s, t, you, other)
    if item and not elsewhere(item):
        return "shift_cost", None
    bill = transferred_bill(s, t, you, other)
    if bill and not elsewhere(r"(?:存油|交船时|交接时).{0,24}(?:费用|承担|支付)|" + bill):
        return "shift_bill", None
    if expenses(s, t, you, other) and not elsewhere(r"赔偿" + you + r".{0,22}律师费"):
        return "narrow_expenses", None
    if new_cap(s, t, you, other) and not elsewhere(
        r"违约金.{0,18}(?:上限|累计不超过|最高不超过|封顶)"
    ):
        return "new_cap", None
    if refit(s, t, you, other) and not elsewhere(r"装修.{0,24}(?:折价|补偿|残值|所有权|无偿)"):
        return "add_fitout_cost", None
    rates = reduced_rate(s, t, you, other)
    if not rates:
        return
    a, b = rates
    if "转租" in s and "转借" in s:
        refs = [q for q in orig if q != p and "转租" in orig[q] and "违约金" in orig[q]]
        if len(refs) != 1 or "擅自将" not in s or "合同总金额的" + a not in s:
            return
        q = refs[0]
        if (
            flags.get(q) == {"inconsistency"}
            and not VETO.search(orig[q] + draft[q])
            and linked(orig[q], draft[q], a, b, you, other)
            and not elsewhere("专项约定|转租.{0,28}违约金", (q,))
        ):
            return "mirrored_rate", q
        return
    if not elsewhere(
        r"专项约定|(?:违约金|逾期).{0,40}(?:"
        + re.escape(a)
        + "|"
        + re.escape(b)
        + r")|(?:"
        + re.escape(a)
        + "|"
        + re.escape(b)
        + r").{0,20}违约金"
    ):
        return "decrease_rate", None


def review(cid, pars, packet, *, party, audit=None):
    if not isinstance(party, str) or party not in ACTORS:
        return packet
    flags, rows = indices(packet["localization"], packet["revision"])
    labels = {p: f for (c, p), f in flags.items() if c == cid}
    skip = set()
    for row in packet["localization"]:
        if row["contract_id"] != cid:
            return packet
        if row["error_type"] == "stance":
            positions = [p for a, b in row["location"] for p in range(a, b + 1)]
            if len(positions) != 1:
                skip.update(positions)
    # A rollback removes the entire revision. Even unrelated changes to spacing
    # or punctuation are grounds to skip the paragraph and its linked citation.
    raw = {p: rows.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    orig = {p: tight(s) for p, s in pars.items()}
    draft = {p: tight(t) for p, t in raw.items()}

    def unchanged_format(k):
        return re.findall(r"[\s,;％]", raw[k]) == re.findall(r"[\s,;％]", pars[k])

    events = {}
    related = set()
    for p, types in labels.items():
        if types != {"stance"} or p in skip or p not in orig or not unchanged_format(p):
            continue
        match = decide(p, orig, draft, party, ACTORS[party], labels)
        if match:
            kind, q = match
            if q is not None:
                if not unchanged_format(q):
                    continue
                if q in related:
                    return packet
                related.add(q)
            events[p] = {"rule": kind, "linked": q}
    if not events:
        return packet
    loc, rev = apply_review(
        [{"contract_id": cid}],
        packet["localization"],
        packet["revision"],
        {f"{cid}/{p}" for p in events},
    )
    if related:
        rev = [r for r in rev if not r["location"] or r["location"][0][0] not in related]
    if audit is not None:
        audit.update(events)
    return {**packet, "localization": loc, "revision": rev}
