from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal

from cail_review.rules.inline_terms import tight
from cail_review.rules.rematch import apply_form_changes, indices

CONFLICT = "inconsistency"

SPECIAL = re.compile(r"另有约定|优先适用|优先于|以.{0,10}为准|特殊情形|例外|仅作示例|仅供参考")

YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?=款)")

MODEL = re.compile(
    r"(型号[:：]|本(?:合同|协议)(?:项下)?车辆为)([\w.·-]{2,32}?)(20\d{2}|19\d{2})款([\w.·-]{2,26})(?=[,，；;。)）]|$)"
)

TRIGGER = re.compile(
    r"([甲乙供需]方)逾期(交货|交付|付款)超过([1-9]\d{0,2})(日|天)的?[，,]([甲乙供需]方)(?:方可|有权)解除(?:本)?合同"
)

BREACH = re.compile(
    r"([甲乙供需]方)未按(?:照)?(?:本)?合同约定的?时间(交货|交付|付款)的?[，,]每逾期[^。；;]{1,72}?违约金[；;，,]逾期超过([1-9]\d{0,2})(日|天)的?[，,]([甲乙供需]方)(?:方可|有权)解除(?:本)?合同"
)

INSTALMENT = re.compile(
    r"(?<![0-9.])(\d{1,2}(?:\.\d{1,2})?)[％%](?:作定金[，,]|货款)?计(?:RMB|人民币)?([0-9]{1,12}(?:\.\d{1,2})?)元"
)


def unique(values):
    seq = list(values)
    return seq[0] if len(seq) == 1 else None


def replace_span(text, match, group, new):
    """Map a match on compact text back to the exact non-whitespace span."""
    i, j = match.span(group)
    pos = [k for k, ch in enumerate(text) if not ch.isspace()]
    return text[: pos[i]] + new + text[pos[j - 1] + 1 :]


def year_pair(original, final, links):
    def extract(data):
        if sum(len(YEAR.findall(s)) for s in data.values()) != 2:
            return
        if sum(s.count("车牌号") for s in data.values()) > 1:
            return
        if any(
            re.search(
                r"备用车辆|替换车辆|另[一1]辆|旧型号|原型号|车型以|型号以|以.{0,8}(?:型号|款式|行驶证)为准",
                s,
            )
            for s in data.values()
        ):
            return
        hits = [(p, m) for p, s in data.items() for m in MODEL.finditer(s)]
        if len(hits) != 2:
            return
        hits.sort(key=lambda x: not x[1][1].startswith("型号"))
        (p, a), (q, b) = hits
        if (
            p == q
            or (p, q) not in links
            or not a[1].startswith("型号")
            or not b[1].startswith("本")
        ):
            return
        if not re.search(r"车辆|车牌号", data[p]) or not re.search(r"数量[:：](?:1|一)辆", data[p]):
            return
        if any(SPECIAL.search(data[k]) for k in (p, q)) or (a[2], a[4]) != (b[2], b[4]):
            return
        return p, q, a, b

    x, y = extract(original), extract(final)
    if x and y and x[:2] == y[:2]:
        p, q, a, b = x
        c, d = y[2:]
        if a[3] != b[3] and (a[2], a[4], a[3], b[3]) == (c[2], c[4], d[3], c[3]):
            yield "model_year", p, q, c, 3, a[3]


def termination_pair(original, final, links):
    def all_events(data):
        items = defaultdict(list)
        for p, s in data.items():
            for kind, pattern in enumerate((TRIGGER, BREACH)):
                for m in pattern.finditer(s):
                    items[m[1], m[2], m[4], m[5]].append((kind, p, m))
        return items

    base = all_events(original)
    for key, events in all_events(final).items():
        if len(events) != 2 or len(base[key]) != 2:
            continue
        ((a, p, x), (b, q, y)) = sorted(events, key=lambda e: e[0])
        if (a, b) != (0, 1) or p == q or (p, q) not in links or key[0] == key[3]:
            continue
        old = sorted(base[key], key=lambda e: e[0])
        if [(t, k) for t, k, _ in old] != [(0, p), (1, q)]:
            continue
        u, v = [m[3] for _, _, m in old]
        if u == v or (x[3], y[3]) != (v, u):
            continue
        if any(SPECIAL.search(d[k]) for k in (p, q) for d in (original, final)):
            continue
        subject, act, unit, other = key
        # Source explicitly denies termination through the same threshold.
        denial = f"逾期{u}{unit}以内，{other}不得因逾期{act}解除合同"
        if denial not in original[p][old[0][2].end() :][: len(denial) + 2]:
            continue
        if any(
            re.search(
                f"{subject}.{{0,10}}逾期{act}.{{0,22}}解除|逾期{act}.{{0,10}}{other}.{{0,5}}解除",
                s,
            )
            for d in (original, final)
            for k, s in d.items()
            if k not in (p, q)
        ):
            continue
        if re.search(
            r"分批|累计|催告|首批|末批",
            "".join(
                d[k][max(0, m.start() - 8) : m.end()]
                for d, first, second in (
                    (original, old[0][2], old[1][2]),
                    (final, x, y),
                )
                for k, m in ((p, first), (q, second))
            ),
        ):
            continue
        yield "termination_days", p, q, x, 3, u


def instalments(original, final, groups, marked):
    """Trust source quantity x unit only when independently confirmed twice."""
    if not any("合同总金额余款的" in s for s in final.values()):
        return
    from cail_review.checks import settlement_amounts as cash

    _, proof = cash.audit(original)
    if not proof or any(
        cash.RISK.search(s) or cash.SPECIAL.search(s) or cash.prices.BLOCK.search(s)
        for s in final.values()
    ):
        return
    cap, number = proof["capital_pid"], proof["numeric_pid"]
    total = Decimal(proof["total"])
    if any(v != total for _, _, v in cash.prices.contract_totals(final, cap)):
        return
    # Reject changes to quantity, unit price, table headings, or supporting text.
    table_start = next(k for k, s in original.items() if s == "序号")
    editable = {cap, number}
    for q, u, a, v in proof["rows"]:
        if not cash.figure(final[a]):
            return
        editable.add(a)
    if any(
        final[k] != original[k] for k in original if table_start <= k < number and k not in editable
    ):
        return
    if not cash.CAP_TOTAL.fullmatch(final[cap]) or not cash.figure(final[number]):
        return
    fields = {
        k: unique(INSTALMENT.finditer(s))
        for k, s in final.items()
        if k > number and "计" in s and "元" in s
    }
    amounts = sorted(k for k, v in fields.items() if v)
    if len(amounts) != 3:
        return
    first, p, _ = amounts
    if amounts != [p - 1, p, p + 1] or not any(set(amounts) <= g for g in groups):
        return
    if (
        "合同总金额的" not in final[first]
        or "定金" not in final[first]
        or "合同总金额余款的" not in original[p]
        or final[p].count("合同总金额余款的") != 1
        or not final[p][: fields[p].start()].endswith("合同总金额余款的")
    ):
        return
    edits = {}
    for k in (cap, number):
        if final[k] != original[k]:
            edits[k] = (
                "table_total",
                k,
                number if k == cap else cap,
                re.fullmatch(".+", final[k]),
                0,
                original[k],
            )
    for q, u, a, value in proof["rows"]:
        cell = cash.figure(final[a])
        if cash.prices.value(cell[1]) != Decimal(value):
            edits[a] = (
                "table_product",
                a,
                u,
                cell,
                1,
                cash.prices.rendered(Decimal(value), cell[1]),
            )
    shares = []
    for k in amounts:
        if any(
            cash.EXCEPT_PAYMENT.search(d[k])
            or SPECIAL.search(d[k])
            or len(re.findall(r"\d[%％]", d[k])) != 1
            for d in (original, final)
        ):
            return
        m = fields[k]
        old = unique(INSTALMENT.finditer(original[k]))
        if not old or old[1] != m[1]:
            return
        value = total * Decimal(m[1]) / 100
        if not 0 < value < total or value != value.quantize(Decimal("0.01")):
            return
        shares.append(value)
        if k == p:
            span = re.search(
                r"合同总金额余款的" + re.escape(final[k][m.start() : m.end(2)]),
                final[k],
            )
            fixed = (
                "合同总金额的"
                + final[k][m.start() : m.start(2)]
                + cash.prices.rendered(value, m[2])
            )
            edits[k] = ("price_basis", k, number, span, 0, fixed)
        elif Decimal(m[2]) != value:
            edits[k] = (
                "table_payment",
                k,
                number,
                m,
                2,
                cash.prices.rendered(value, m[2]),
            )
    if sum(shares) == total and set(edits) <= marked:
        yield from edits.values()


def expenses(original, final, marked):
    # An inserted premium transfer must not override an unchanged allocation.
    def allocation(s):
        return re.search(
            r"交强险保费[^。；]{0,18}由甲方承担，除[^。；]{0,60}外，所有费用（[^。；）]{0,50}、保险费、[^。；）]{1,50}）由乙方承担",
            s,
        )

    ref = unique(k for k, s in final.items() if allocation(s) and allocation(original[k]))
    if ref is not None and not any(
        re.search(
            "另行投保|商业(?:险|保险)(?!保单)|另有约定.{0,6}保费|(?:保费|保险费用?)由甲方|甲方.{0,8}承担.{0,8}保费",
            s,
        )
        for k, s in original.items()
        if k != ref
    ):
        for p in marked:
            if (
                p == ref
                or "乙方负责" not in original[p]
                or "第三者责任险" not in original[p]
                or re.search(r"保险费|保费|垫付", original[p])
            ):
                continue
            m = re.search(
                r"乙方负责[^，。；]{1,40}投保[^，。；]{1,32}第三者责任险，(保险费用?由甲方承担，)",
                final[p],
            )
            if m and not SPECIAL.search(final[p]) and "另有约定" not in final[ref]:
                yield "insurance_scope", p, ref, m, 1, ""
    for p in marked:
        s = final[p]
        m = re.search(
            r"日常维修、养护，由乙方负责；但[^。；]{2,60}由甲方负责维修并承担费用。若甲方(因此)垫付费用的，有权要求乙方支付。双方应[^。；]{1,40}(并由乙方在)(\d+日内完成维修)",
            s,
        )
        if (
            not m
            or "由乙方负责，若甲方因此垫付费用的" not in original[p]
            or "由甲方负责维修" in original[p]
        ):
            continue
        if "若乙方未按期完成维修" in s and not SPECIAL.search(s):
            # One edit spanning both references to avoid changing only half of the scope.
            span = re.search(r"因此垫付费用的，有权要求乙方支付。双方应[^。；]{1,40}并由乙方在", s)
            if span and span.start() == m.start(1):
                yield (
                    "repair_scope",
                    p,
                    p,
                    span,
                    0,
                    span[0]
                    .replace("因此", "为乙方应负担的维修事项")
                    .replace("并由乙方在", "其中属于乙方维修范围的，由乙方在"),
                )


def parallel_fees(original, final, marked):
    rate = re.compile(r"甲方逾期交付的，每逾期一日[，,]?(?:应)?按(日租金的1倍)向乙方支付违约金")
    ref = unique(
        (k, m)
        for k in marked
        for m in rate.finditer(final[k])
        if "交付时间" in original[k] and "交付给乙方" in original[k] and "违约金" not in original[k]
    )
    if ref and not any(
        re.search(
            "分批交付|分期交付|部分交付|另有约定.{0,8}违约金|逾期交付.{0,30}违约金|每逾期.{0,8}日租金",
            s,
        )
        for s in original.values()
    ):
        q, rate_match = ref
        for p in marked:
            if (
                "出租人（甲方）违约责任" not in original[p]
                or "未按时间提供租赁物资，应向承租人赔偿违约金" not in original[p]
            ):
                continue
            m = re.search(
                r"未按时间提供租赁物资，每逾期一日，应按(未交付物资日租金的[千百萬万]分之[一二三四五六七八九十]+)向承租人支付违约金",
                final[p],
            )
            if (
                m
                and "出租人（甲方）" in final[p]
                and "承租人（乙方）" in "".join(original.values())
                and not any(SPECIAL.search(final[k]) for k in (p, q))
            ):
                yield "late_delivery", p, q, m, 1, "未交付物资" + rate_match[1]

    # Keep the existing special rate for serious incidents separate.
    def warned(s):
        return re.search(
            r"乙方[^。；]{0,12}未达到[^。；]{0,9}质量标准[^。；]{0,40}经甲方([一二三四五两\d]+)次(?:书面)?警告[^。；]{0,22}仍未达",
            s,
        )

    penalty = re.compile(
        r"甲方可扣除(?:乙方)?当月([\u4e00-\u9fff]{2,8}服务费)的(\d+(?:\.\d+)?%(?:-\d+(?:\.\d+)?%)?)，累计扣(?:除|款)不超过当月服务费的(\d+%)。"
    )
    items = [
        (p, w, m)
        for p in marked
        if (w := warned(final[p]))
        and warned(original[p])
        and (m := penalty.search(final[p]))
        and not SPECIAL.search(final[p])
    ]
    if len(items) == 2:
        items.sort(key=lambda x: "每发出一次书面整改通知" not in final[x[0]])
        (q, a, x), (p, b, y) = items
        if (
            a[1] != b[1]
            or x[1] != y[1]
            or "每发出一次书面整改通知" not in original[q]
            or "每发出一次书面整改通知" not in final[q]
        ):
            return
        if (
            x[1] + "的" + x[2].split("-")[0] + "-" not in original[q]
            or ("-" in x[2] and x[2] not in original[q])
            or "扣除当月全部" + y[1] not in original[p]
        ):
            return
        if (
            "严重" in final[p]
            or "每发出" in final[p]
            or "整改期" not in final[p]
            or (x[2], x[3]) == (y[2], y[3])
        ):
            return
        yield (
            "quality_penalty",
            p,
            q,
            y,
            0,
            "甲方可按本合同书面整改通知条款约定的标准及累计上限扣减当月"
            + y[1]
            + "，同一事项不重复扣减。",
        )


def local_checks(original, final, edited, links):
    for p in edited:
        s, raw = final[p], original[p]
        if "保密期限" in raw and (p, p + 1) in links:
            m = re.fullmatch(r"(?:\d+[、.])?(保密期限将?不受本(?:协议|合同)期限的?限制。)", raw)
            n = re.fullmatch(
                r"(?:\d+[、.])?本合同保密期限为合同终止后([一二三四五六七八九十\d]+年)。",
                original[p + 1],
            )
            stub = bool(
                n
                and re.fullmatch(r"\d+[、.]", final[p + 1])
                and original[p + 1].startswith(final[p + 1])
                and re.fullmatch(r"(?:\d+[、.])?保密期限为自?(?:本)?合同终止后" + n[1] + "。", s)
            )
            if (
                m
                and n
                and (
                    stub
                    or (
                        s == raw
                        and re.sub(r"终止后[一二三四五六七八九十\d]+年", "终止后", final[p + 1])
                        == original[p + 1].replace("终止后" + n[1], "终止后")
                    )
                )
                and not any(
                    re.search(r"永久保密|保密期.{0,6}年|保密义务.{0,8}年|无限期保密", v)
                    for k, v in final.items()
                    if k not in (p, p + 1)
                )
            ):
                yield (
                    "survival_period",
                    p,
                    p + 1,
                    re.fullmatch(r"(?:\d+[、.])?(保密期限.+)", s),
                    1,
                    "保密义务在本协议终止后按下款约定的期限继续有效。",
                )
                if original[p + 1] != final[p + 1]:
                    yield (
                        "survival_period",
                        p + 1,
                        p,
                        re.fullmatch(".+", final[p + 1]),
                        0,
                        original[p + 1],
                    )
        if "搬迁" in s and "搬离" in s:
            deadline = "乙方不得迟于期满日或合同解除之日搬迁"
            m = re.search(
                r"租赁期满或合同解除后，乙方应于(\d+日)内搬离并清空个人物品；逾期未搬离的，甲方有权催告乙方在合理期限内搬离",
                s,
            )
            ref = unique(
                k
                for k, v in final.items()
                if "合同解除或终止当日，乙方应清理个人物品并退还钥匙" in v
                and "合同解除或终止当日" in original[k]
            )
            if (
                m
                and ref is not None
                and deadline in raw
                and deadline in s
                and "租期后" + m[1] + "内" in raw
                and not SPECIAL.search(s)
            ):
                yield (
                    "vacate",
                    p,
                    ref,
                    m,
                    0,
                    "租赁期满或合同解除当日，乙方应搬离并清空个人物品；逾期未搬离的，甲方有权催告乙方在"
                    + m[1]
                    + "内搬离",
                )
        if "首付款比例为" in s and "【首付款比例】" in raw:
            m = re.search(r"；(首付款比例为(\d+%)；)", s)
            if (
                m
                and raw.count("首付款比例为") == 1
                and s.count("首付款比例为") == 2
                and "；首付款比例为" + m[2] + "，质保金比例为100%减去首付款比例" in s
                and s.count("首付款比例为" + m[2]) == 2
                and "本款后文约定支付；" in s[: m.start(1)]
            ):
                yield "repeated_share", p, p, m, 1, ""
        if "组织验收" in s:
            m = re.search(
                r"(([\u4e00-\u9fff]{2,12}完毕后)，([甲乙需供]方)应组织验收；)\3应在\2\d+(?:个工作日|日|天)内组织验收；",
                s,
            )
            if m and m[1] in raw and raw.count("组织验收") == 1 and s.count("组织验收") == 2:
                yield "inspection_window", p, p, m, 1, ""


def apply_pairs(cid, pars, result, *, audit=None):
    flags, rev = indices(result["localization"], result["revision"])
    current = {p: rev.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    original = {p: tight(s) for p, s in pars.items()}
    final = {p: tight(s) for p, s in current.items()}
    groups = [
        {p for a, b in row["location"] for p in range(a, b + 1) if p in pars}
        for row in result["localization"]
        if row["error_type"] == CONFLICT
    ]
    links = {(p, q) for g in groups if len(g) <= 12 for p in g for q in g if p != q}
    marked = {p for p in pars if flags.get((cid, p))}
    stance = {p for p in marked if "stance" in flags[cid, p] and final[p] != original[p]}
    candidates = defaultdict(list)
    for step in (
        year_pair(original, final, links),
        termination_pair(original, final, links),
        instalments(original, final, groups, marked),
        expenses(original, final, stance),
        parallel_fees(original, final, stance),
        local_checks(original, final, marked, links),
    ):
        for name, p, q, m, i, value in step:
            if p not in marked:
                continue
            text = replace_span(current[p], m, i, value)
            if tight(text) == original[p]:
                text = pars[p]
            if text != current[p]:
                candidates[p].append((name, q, text))
    edits = {}
    for p, items in sorted(candidates.items()):
        if len(items) != 1:
            continue
        name, q, text = items[0]
        edits[p] = text
        if audit is not None:
            audit.setdefault(name, []).append(dict(p=p, anchor=q, restored=text == pars[p]))
    return apply_form_changes(cid, pars, result, set(), edits) if edits else result
