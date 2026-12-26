from __future__ import annotations

import re
from collections import Counter

PAIR = {"甲方": "乙方", "乙方": "甲方"}

AMOUNT = r"(?:人民币)?[\d,，.]+万?元"

NUMBER = r"[\d一二三四五六七八九十两]+"

PERIOD = NUMBER + r"(?:个工作日|日|天)内"

UNSAFE = re.compile(
    "丙方|三方另行|另有约定的除外|变更为|以补充协议为准|免缴|无需缴纳|无需支付|免交|无须支付|不得收取|不收取|无需提供|暂缓|同意延期"
)


def compact(s):
    return re.sub(r"\s+", "", s)


def is_owner(body, client, tenant):
    def stated(x, y):
        return bool(
            re.search(
                r"出租[方人][（(]"
                + x
                + r"[）)]|"
                + x
                + r"[（(]出租[方人][）)]|"
                + x
                + r"将其(?:合法)?(?:拥有|所有)的[^，。；]{1,12}出租给"
                + y
                + "|"
                + y
                + "向"
                + x
                + "承租",
                body,
            )
        )

    return stated(client, tenant) and not stated(tenant, client)


def deposit(raw, draft, party, other):
    prefix = r"^(?P<index>\s*(?:第[一二三四五六七八九十百\d]+条[：:]?|\d+[、.．])?\s*自)"
    m = re.match(prefix + r"(?P<before>本(?:合同|协议)签[订署](?:之日起|后)?)", raw)
    n = re.match(
        prefix
        + r"(?P<after>(?:设备|房屋|厂房|车辆)交付并签署《[^》\n]{2,18}交付确认书》后|"
        + party
        + r"完成(?:房屋|厂房)产权交接并向"
        + other
        + r"交付(?:房屋|厂房)之日起)",
        draft,
    )
    if not m or not n or m["index"] != n["index"]:
        return
    tail = raw[m.end() :]
    if not re.match(
        PERIOD
        + "，"
        + other
        + "(?:需|应|须)向"
        + party
        + r"(?:提供|支付|缴纳)"
        + AMOUNT
        + r"的?租赁保证金",
        compact(tail),
    ):
        return
    # Permit the separate top-up duration as the only other edit.
    addition = r"(?P<anchor>(?:接到通知后|书面通知之日起))(?P<span>" + PERIOD + r")(?=补足)"
    remainder = draft[n.end() :]
    hits = list(re.finditer(addition, remainder))
    if len(hits) != 1 or re.sub(addition, r"\g<anchor>", remainder) != tail:
        return
    if UNSAFE.search(raw + draft):
        return
    return raw[: m.end()] + remainder


def rent(raw, draft, client, other):
    if UNSAFE.search(raw + draft):
        return
    if client + "收款信息如下" not in compact(raw) or not re.search(
        r"开户行[：:][^；。]{2,35}；", compact(draft)
    ):
        return
    pattern = (
        r"支付时间[：:](?:本)?合同签订后\s*(?P<first>"
        + NUMBER
        + r")\s*日内支付首月租金；后续租金"
        + other
        + r"应在每月\s*(?P<day>"
        + NUMBER
        + r")\s*日前支付下月租金。$"
    )
    changed = (
        r"支付时间[：:]首月租金于(?:设备|房屋|厂房)交付后\s*(?P<first>"
        + NUMBER
        + r")\s*日内支付；后续租金"
        + other
        + r"应在每月\s*(?P<day>"
        + NUMBER
        + r")\s*日前支付当月租金。$"
    )
    m = re.search(pattern, raw)
    n = re.search(changed, draft)
    if not m or not n or n.groupdict() != m.groupdict():
        return
    before = draft[: n.start()]
    field = r"开户行[：:][^；。]{2,35}；"
    if len(re.findall(field, before)) != 1 or not any(
        re.sub(prefix + field, "", before, count=1) == raw[: m.start()] for prefix in ("", r"[；;]")
    ):
        return
    return before + raw[m.start() :]


def condition(raw, draft, client, tenant):
    clause = "并在" + client + "收到" + tenant + "月租或预付定金"
    return (
        not UNSAFE.search(raw + draft)
        and raw.count(clause) == 1
        and ("双方签字盖章" + clause + "后生效。") in raw
        and raw.replace(clause, "") == draft
    )


def renovation(raw, draft, client, tenant):
    if UNSAFE.search(raw + draft):
        return False
    common = "租赁期满后如" + tenant + "不再承租，" + tenant + "进行的装修"
    tail = "由" + client + "获得，" + client + "也不作任何补偿。"
    replacement = (
        r"中可移动部分由"
        + tenant
        + "自行带走，不可移动部分由"
        + client
        + "按(?:届时)?评估残值向"
        + tenant
        + "补偿后取得。"
    )
    if not compact(raw).endswith(common + tail) or "装修费用由" + tenant + "自负" not in compact(
        raw
    ):
        return False
    return (
        re.fullmatch(re.escape(compact(raw)[: -len(tail)]) + replacement, compact(draft))
        is not None
    )


def review(doc, pp, packet):
    client = doc.get("review_party")
    if client not in PAIR:
        return packet, {}
    tenant = PAIR[client]
    loc = packet["localization"]
    rows = packet["revision"]
    cid = doc["contract_id"]
    if any(r.get("contract_id") != cid for r in [*loc, *rows]):
        return packet, {}
    coverage = Counter()
    all_types = Counter()
    revised = Counter(i for r in rows for a, b in r["location"] for i in range(a, b + 1))
    singles = {}
    for j, r in enumerate(loc):
        points = [p for a, b in r["location"] for p in range(a, b + 1)]
        all_types.update((i, r["error_type"]) for i in points)
        if r["error_type"] != "stance":
            continue
        coverage.update(points)
        if len(points) == 1:
            singles[points[0]] = j
    if not singles:
        return packet, {}
    body = {p: s for p, s in pp.items()}
    for r in rows:
        if r["location"] and r["correct_answer"]:
            body[r["location"][0][0]] = r["correct_answer"]
    if not all(
        is_owner(compact("\n".join(list(view.values())[:15])), client, tenant)
        for view in (pp, body)
    ):
        return packet, {}
    if any(
        re.search("丙方|保证金另行约定|免缴保证金|保证金暂缓缴纳", t)
        for view in (pp, body)
        for t in view.values()
    ):
        return packet, {}
    events = {}
    changes = {}
    rents = {}
    effects = []
    for r in rows:
        if not r["location"]:
            continue
        p = r["location"][0][0]
        flags = set(r["error_types"])
        if not (
            "stance" in flags
            and p in singles
            and coverage[p] == 1
            and revised[p] == 1
            and len(r["error_types"]) == len(flags)
            and flags == {k for i, k in all_types if i == p}
            and r["location"] == [[p, p]]
            and pp[p] == r["original_text"]
        ):
            continue
        s = pp[p]
        t = r["correct_answer"]
        if not t or t == s:
            continue
        if flags == {"stance", "missing_element"}:
            fixed = deposit(s, t, client, tenant)
            if not fixed:
                continue
            if any(
                q != p
                and "保证金" in z
                and re.search(
                    r"(?:签订|交付|验收|生效)[^，；。]{0,16}(?:缴纳|交纳|支付|提供)[^，；。]{0,18}保证金|保证金(?:应|须|需)?(?:于|在)[^，；。]{0,18}(?:缴纳|交纳|支付|提供)",
                    compact(z),
                )
                for view in (pp, body)
                for q, z in view.items()
            ):
                continue
            changes[p] = fixed
            events[p] = "deposit"
        if flags in (
            {"missing_element", "stance"},
            {"stance", "inconsistency", "missing_element"},
        ):
            fixed = rent(s, t, client, tenant)
            if fixed:
                rents[p] = fixed
        if flags == {"stance"} and condition(s, t, client, tenant):
            effects.append(p)
        if flags == {"stance"} and renovation(s, t, client, tenant):
            if any(
                q != p and re.search(r"装修.{0,16}(?:评估|残值|折价)|期满.{0,12}装修.{0,10}补偿", z)
                for view in (pp, body)
                for q, z in view.items()
            ):
                continue
            changes[p] = None
            events[p] = "renovation"
    if len(rents) == len(effects) == 1:
        (q,) = rents
        (i,) = effects
        if not any(
            p not in (q, i)
            and re.search(r"首月租金|支付(?:本|当|下)月租金|合同自.{1,18}生效", compact(s))
            for view in (pp, body)
            for p, s in view.items()
        ):
            changes.update(rents)
            changes[i] = None
            events[q] = "prepayment"
            events[i] = "effectiveness"
    if not changes:
        return packet, {}
    skip = {singles[p] for p in events}
    locations = [r for j, r in enumerate(loc) if j not in skip]
    out = []
    for r in rows:
        p = r["location"][0][0] if r["location"] else None
        if p not in changes:
            out.append(r)
        elif changes[p] is not None:
            out.append(
                {
                    **r,
                    "correct_answer": changes[p],
                    "error_types": [k for k in r["error_types"] if k != "stance"],
                }
            )
    if not locations:
        locations = [{"contract_id": cid, "location": [], "error_type": None}]
    return {**packet, "localization": locations, "revision": out}, events
