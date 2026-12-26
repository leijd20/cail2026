from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

from cail_review.checks.price_schedule import BLOCK, CAP, NUM, rendered, upper
from cail_review.rules.clause_numbers import apply_conflicts
from cail_review.rules.rematch import indices


def compact(text):
    return re.sub(r"\s+", "", text)


def value(text):
    return Decimal(text.replace(",", ""))


def splice(text, start, end, replacement):
    """Replace compact-text offsets without rewriting surrounding whitespace."""
    offsets = [i for i, c in enumerate(text) if not c.isspace()]
    return text[: offsets[start]] + replacement + text[offsets[end - 1] + 1 :]


def calendar_date(text):
    try:
        return date(*map(int, re.findall(r"\d+", text)))
    except (ValueError, TypeError):
        return None


def whole_months(start, end):
    if start and end and start.day == 1 and end.day == monthrange(end.year, end.month)[1]:
        return 12 * (end.year - start.year) + end.month - start.month + 1
    return 0


DATE = r"[12]\d{3}年\d{1,2}月\d{1,2}日"

FREE = re.compile(
    rf"自({DATE})起至({DATE})止[，,]共计(\d{{1,2}})年(\d{{1,2}})个月[；;，,]其中免租期为自({DATE})起至({DATE})(?:止)?[。；;]"
)

DAILY = re.compile(rf"租赁期(?:限)?(?:（有效期）)?为(\d{{1,4}})天[，,]自({DATE})起至({DATE})止")

ANNUAL = re.compile(
    rf"租赁期(?:限)?(?:定)?为(\d{{1,2}})年[。，]自({DATE})(?:[01]\d:[0-5]\d)?起至({DATE})24:00止"
)

PER_DAY = re.compile(
    rf"单价(?:为|：)(?:人民币)?({NUM})元/([\u4e00-\u9fa5]{{1,3}})/天(?:（含税）)?[，,]预计(?:含税)?总租金为(?:人民币)?({NUM})元"
)

PER_MONTH = re.compile(
    rf"月租金为(?:人民币)?({NUM})元[^。]{{0,50}}。[^。]{{0,8}}合同期内（(\d{{1,3}})个月）预计租金总额为(?:人民币)?({NUM})元"
)


def evidence(pattern, corpus):
    return [(p, m.groups()) for p, s in corpus.items() for m in pattern.finditer(s)]


def pricing(raw, draft, duration, yearly):
    pattern = PER_MONTH if yearly else PER_DAY
    source = evidence(pattern, raw)
    candidate = evidence(pattern, draft)
    if len(source) != 1 or len(candidate) != 1:
        return None
    p, (unit, scale, total) = candidate[0]
    q, (old_unit, old_scale, old_total) = source[0]
    if q != p or old_scale != scale or value(old_total) != value(total) or value(total) <= 0:
        return None
    if yearly:
        if int(scale) != duration * 12:
            return None
        if value(unit) != value(old_unit):
            caps = CAP.findall(raw[p].split("合同期内")[0])
            if len(caps) != 1 or upper(caps[0]) != value(unit):
                return None
        multiplier = int(scale)
    else:
        if value(unit) != value(old_unit):
            return None
        quantity = re.compile(rf"数量(?:为)?[：:]?(\d{{1,7}}){scale}")
        original = evidence(quantity, raw)
        if len(original) != 1 or original != evidence(quantity, draft):
            return None
        multiplier = int(original[0][1][0]) * duration
    if value(unit) * multiplier == value(total):
        return p, {"rate": unit, "multiplier": multiplier, "total": total}
    return None


def dates(raw, draft, text, put):
    # Date/month conventions apply only when both endpoints are in the source.
    if any(
        re.search(r"租期另计|不含免租|免租期不计入|租期顺延|另行补充租期", s)
        for s in [*raw.values(), *draft.values()]
    ):
        return
    for p, s in draft.items():
        for found in FREE.finditer(s):
            if found[0] not in raw[p] or re.search(r"另计|不含免租|计租期|另加|顺延租期", s):
                continue
            start = calendar_date(found[1])
            actual = whole_months(start, calendar_date(found[2]))
            free = whole_months(calendar_date(found[5]), calendar_date(found[6]))
            stated = int(found[3]) * 12 + int(found[4])
            if (
                start != calendar_date(found[5])
                or min(free, stated) <= 0
                or actual != stated + free
                or actual // 12 != int(found[3])
            ):
                continue
            put(
                "included_free_months",
                p,
                splice(text[p], *found.span(4), str(actual % 12)),
                [p],
                months=actual,
                free=free,
            )
    if any(
        re.search(r"免租|赠租|工作日计租|起租日不计|不计首日|顺延租期|另有约定的起租", s)
        for s in [*raw.values(), *draft.values()]
    ):
        return
    for pattern, yearly in [(DAILY, False), (ANNUAL, True)]:
        matches = [(p, m) for p, s in draft.items() for m in pattern.finditer(s)]
        if len(matches) != 1:
            continue
        p, m = matches[0]
        length = int(m[1])
        start, end = map(calendar_date, m.groups()[1:])
        if not length or not start or not end or end <= start or m[0] not in raw[p]:
            continue
        if yearly:
            if not whole_months(start, end) or start.year + length > 2999:
                continue
            target = start.replace(year=start.year + length) - timedelta(days=1)
        else:
            target = start + timedelta(days=length - 1)
        if target == end or abs((target - end).days) <= 1:
            continue
        if any(m[3] in s for corpus in (raw, draft) for q, s in corpus.items() if q != p):
            continue
        anchor = re.compile(rf"(?:交付时间|交船勘验|交付日期|起租日)[^。；]{{0,22}}{m[2]}")
        anchors = {q for q in raw if q != p and anchor.search(raw[q]) and anchor.search(draft[q])}
        prices = pricing(raw, draft, length, yearly)
        if not anchors or not prices:
            continue
        q, proof = prices
        updated = text[p]
        for part, v in reversed(
            list(zip(re.finditer(r"\d+", m[3]), (target.year, target.month, target.day)))
        ):
            a, b = part.span()
            padded = part[0].startswith("0") or re.search(r"[年月]0\d[月日]", m[3])
            digits = str(v).zfill(len(part[0])) if padded else str(v)
            updated = splice(updated, m.start(3) + a, m.start(3) + b, digits)
        put(
            "annual_term" if yearly else "daily_term",
            p,
            updated,
            [p, q],
            start=str(start),
            end=str(end),
            corrected=str(target),
            anchors=sorted(anchors),
            **proof,
        )


HEAD = re.compile(r"(?:产品|货物|商品)名称")

AMOUNT = re.compile(rf"本合同(?:结算金额|价款|总价款|总金额)为(?:人民币)?({NUM})(万?)元")

SUMMARY = re.compile(r"合计(?:人民币)?(?:金额)?[（(]大写[）)][:：]?")


def table_rows(pp):
    # Merged text columns (e.g. trademarks) may be omitted in subsequent rows.
    ids = sorted(pp)
    starts = [i for i, p in enumerate(ids) if HEAD.fullmatch(pp[p])]
    ends = [i for i, p in enumerate(ids) if SUMMARY.fullmatch(pp[p])]
    if len(starts) != 1 or len(ends) != 1:
        return
    start, end = starts[0], ends[0]
    if end <= start or end + 1 >= len(ids):
        return
    names = [pp[p] for p in ids[start : min(start + 14, end)]]
    if "计量单位" not in names:
        return
    first = names.index("计量单位")
    if names[first : first + 4] != ["计量单位", "数量", "单价", "总金额"]:
        return
    pos = start + first + 4
    rows = []
    while pos < end:
        s = pp[ids[pos]]
        if re.fullmatch(NUM, s):
            return
        if (
            pos + 3 < end
            and re.fullmatch(r"[\u4e00-\u9fa5]{1,3}", s)
            and all(re.fullmatch(NUM, pp[x]) for x in ids[pos + 1 : pos + 4])
        ):
            if pos <= start + first + 4 or (rows and pos <= ids.index(rows[-1][-1]) + 1):
                return
            rows.append(ids[pos : pos + 4])
            pos += 4
        else:
            pos += 1
    cap = ids[end + 1]
    m = CAP.match(pp[cap])
    if len(rows) >= 2 and m and pp[cap][m.end() :] in {"元整", "元正", "元"}:
        return rows, cap, m[0]


def prices(raw, draft, text, put):
    table = table_rows(raw)
    if not table or table != table_rows(draft):
        return
    if any(
        BLOCK.search(t) or re.search(r"另计|差价|附加费|另行收取|另行支付运费", t)
        for t in [*raw.values(), *draft.values()]
    ):
        return
    rows, summary, cap = table
    if any(raw[p] != draft[p] for row in rows for p in row[:3]):
        return
    products = {a: value(raw[q]) * value(raw[u]) for _, q, u, a in rows}
    total = sum(products.values())
    original = sum(value(raw[p]) for p in products)
    if (
        min(products.values()) <= 0
        or total != upper(cap)
        or original == total
        or any(v.adjusted() > 18 or v != v.quantize(Decimal(".01")) for v in products.values())
        or sum(value(raw[p]) != v for p, v in products.items()) != 1
    ):
        return
    # An independent settlement clause must repeat the computed total in both forms.
    witnesses = []
    work = {}
    for p, s in raw.items():
        old = list(AMOUNT.finditer(s))
        if not old:
            continue
        new = list(AMOUNT.finditer(draft[p]))
        if len(new) != 1 or len(old) != 1 or value(old[0][1]) != total:
            return
        a, b = old[0], new[0]
        if value(b[1]) not in {total, original} or b[2]:
            return
        oc = (
            CAP.match(s, a.end() + len("（大写：")) if s[a.end() :].startswith("（大写：") else None
        )
        changes = []
        if oc:
            nc = (
                CAP.match(draft[p], b.end() + len("（大写："))
                if draft[p][b.end() :].startswith("（大写：")
                else None
            )
            if a[2] or oc[0] != cap or not nc or upper(nc[0]) not in {total, original}:
                return
            witnesses.append(p)
            changes.append((*nc.span(), cap))
        elif CAP.search(draft[p][b.end() : b.end() + 24]):
            return
        changes.append((*b.span(1), rendered(total, b[1])))
        updated = text[p]
        for lo, hi, v in sorted(changes, reverse=True):
            updated = splice(updated, lo, hi, v)
        work[p] = updated
    if not witnesses:
        return
    for p, v in products.items():
        if value(draft[p]) not in {value(raw[p]), v}:
            return
        if value(draft[p]) != v:
            work[p] = splice(text[p], 0, len(draft[p]), rendered(v, draft[p]))
    group = [
        summary,
        *witnesses,
        *[p for p, v in products.items() if value(raw[p]) != v],
    ]
    for p, v in work.items():
        put(
            "merged_columns",
            p,
            v,
            group + [p],
            total=str(total),
            listed=str(original),
            rows=rows,
        )


COMPANY = r"[\w（）()]{2,45}公司"

ROLE = re.compile(rf"[^：:]{{1,10}}单位[：:]({COMPANY})（简称([甲乙]方)）")

SEAL = re.compile(rf"([甲乙]方)（盖章）[：:]({COMPANY})")

PAYEE = re.compile(rf"户名[：:]({COMPANY})")

TENANT = re.compile(rf"承租人（乙方）[：:]({COMPANY})")


def identities(raw, draft, text, put):
    body = "".join(raw.values())
    if re.search(r"丙方|更名|代收款|主体变更|委托收款|代为签署|联合体", body):
        return
    roles = {
        role: (p, name)
        for p, s in raw.items()
        if (m := ROLE.fullmatch(s))
        for name, role in [m.groups()]
    }
    accounts = [m[1] for s in raw.values() if (m := PAYEE.fullmatch(s))]
    seals = [(p, m) for p, s in raw.items() if (m := SEAL.fullmatch(s))]
    if (
        len(roles) == 2
        and len(evidence(ROLE, raw)) == 2
        and len(seals) >= 2
        and roles["甲方"][1] != roles["乙方"][1]
        and all(raw[p] == draft[p] for p, _ in roles.values())
        and accounts == [roles["乙方"][1]]
        and "唯一有效收款账户" in "".join(draft.values())
        and {m[1] for _, m in seals} == set(roles)
        and any(m[1] == "乙方" and m[2] == accounts[0] for _, m in seals)
    ):
        for p, m in seals:
            a, name = roles[m[1]]
            if p < a or m[2] == name or body.count(m[2]) != 1 or not SEAL.fullmatch(draft[p]):
                continue
            put(
                "original_seal_role",
                p,
                splice(text[p], *SEAL.fullmatch(draft[p]).span(2), name)
                if draft[p][: m.start(2)] == raw[p][: m.start(2)]
                else splice(text[p], 0, len(draft[p]), raw[p][: m.start(2)] + name),
                [a, p],
                header=a,
            )
    # A notice contact does not identify a corporate counterparty.
    ps = sorted(raw)
    for i, p in enumerate(ps[:-1]):
        m = TENANT.fullmatch(raw[p])
        if not m or not re.fullmatch(r"统一社会信用代码[：:][\dA-Z]{8,20}", raw[ps[i + 1]]):
            continue
        if not re.fullmatch(r"承租人（乙方）[：:][\u4e00-\u9fa5]{2,4}", draft[p]):
            continue
        contact = draft[p][m.start(1) :]
        if not any(t == "姓名：" + contact for t in raw.values()):
            continue
        refs = [q for q, s in raw.items() if s == "出租人（甲方）：" + m[1]]
        if len(refs) == 1 and re.search("X{2,}", m[1]) and "自然人" not in body:
            put(
                "corporate_contact",
                p,
                raw[p][: m.start(1)] + "以乙方统一社会信用代码对应的登记名称为准",
                [refs[0], p],
                registration=ps[i + 1],
            )


SPECIAL = re.compile(
    r"擅自将车辆转租、转借[^。；]{0,44}按(?:照)?(合同总金额的\d+%)向甲方支付违约金"
)

REFERENCE = re.compile(
    r"擅自转租、转借行为，按本合同有关该行为的专项约定，以(合同总金额的\d+%|相当于[一二三四五六七八九十\d]+个月租金的金额)计付违约金，不再按本款"
)


def duties(raw, draft, text, put):
    # Do not add an inconsistency label for a conflict introduced by a rewrite.
    old = evidence(SPECIAL, raw)
    old_ref = evidence(REFERENCE, raw)
    new = evidence(SPECIAL, draft)
    ref = evidence(REFERENCE, draft)
    if len(old) == len(old_ref) == len(new) == len(ref) == 1:
        p, (amount,) = new[0]
        q, (cross,) = ref[0]
        if (
            amount != cross
            and p != q
            and old[0][0] == p
            and old_ref[0][0] == q
            and old[0][1] == old_ref[0][1]
            and "重复计收" in draft[q]
        ):
            m = REFERENCE.search(draft[q])
            put("special_rate", q, splice(text[q], *m.span(1), amount), [], special=p)
    for p, s in draft.items():
        # Distinguish administrative responsibility from the allocation of its cost.
        if "年检费" not in s or "年审费" not in s:
            continue
        m = re.search(
            r"年检费[^。；]{0,45}年审费[^。；]{0,18}由([甲乙]方)承担，[^。；]{0,70}。上述费用由([甲乙]方)承担",
            s,
        )
        if not m or m[1] == m[2]:
            continue
        updated = splice(text[p], *m.span(1), m[2])
        if compact(updated) == raw[p]:
            put("inspection_cost", p, updated, [], original_allocation=True)


def plan(pars, current):
    raw = {p: compact(s) for p, s in pars.items()}
    draft = {p: compact(s) for p, s in current.items()}
    audit = {}
    edits = {}
    groups = []

    def put(key, p, t, group, **proof):
        if p in edits or t == current[p]:
            return
        edits[p] = t
        if group:
            groups.append(sorted(set(group)))
        item = audit.setdefault(key, {"changed": [], "checks": []})
        item["changed"].append(p)
        item["checks"].append(dict(p=p, **proof))

    for check in (dates, prices, identities, duties):
        check(raw, draft, current, put)
    return edits, groups, audit


def apply_closing(cid, pars, result, *, audit=None):
    labels, records = indices(result["localization"], result["revision"])
    current = {p: records.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    edits, groups, checks = plan(pars, current)
    # An intact cross-reference may not have a localization in a partial draft.
    # Do not turn a drafting error into a new accusation against the source.
    if "special_rate" in checks:
        q = checks["special_rate"]["changed"][0]
        if not labels.get((cid, q)):
            del edits[q], checks["special_rate"]
    if audit is not None:
        audit.update(checks)
    return apply_conflicts(cid, pars, result, groups, edits)
