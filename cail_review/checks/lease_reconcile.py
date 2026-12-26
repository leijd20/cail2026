from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from cail_review.checks.lease_rates import (
    PAIR,
    SEPARATE,
    splice,
    upper_parts,
    upper_value,
)
from cail_review.checks.price_schedule import NUM, rendered, value

RISK = re.compile(
    r"另行计价|调整后|暂估|假设|例如|示例|仅供|作废|优惠后|折扣|最高|不超过|不足一月|单独计价|按日折算|另计|递增后的|上述费用包括|以实测|实测为准|计费面积另|不计费|上限|分段计价|另加|含管理费|保底|另付"
)

AREA = re.compile(
    rf"(?P<unit>{NUM})\s*元\s*/\s*(?:平方米|㎡|平米)\s*/\s*月\s*[（(]\s*按(?:建筑|计租|实际使用|使用|租赁)?面积\s*(?P<area>{NUM})\s*(?:平方米|㎡|平米)\s*计算[）)]"
)

FEE = re.compile(
    rf"(?:每月费用|月费用合计|月服务费|每月管理费|月物业费)(?:为|[:：])\s*(?:人民币)?\s*(?P<amount>{NUM})\s*元"
)

PARTS = re.compile(
    rf"(?:增值税)?税率(?:为|[:：])?\s*(?P<rate>{NUM})\s*[%％][^；;]{{0,90}}?不含税(?:年|月)?租金(?:为|[:：])?\s*(?:人民币)?\s*(?P<net>{NUM})\s*元[，,、]\s*(?:增值税(?:税金|税额)?|税金)(?:为|[:：])?\s*(?:人民币)?\s*(?P<vat>{NUM})\s*元"
)

WHOLE = rf"(?:为|共计|合计|为人民币|[:：])?\s*(?:人民币)?\s*(?P<amount>{NUM})\s*元\s*[（(]\s*大写[：:]\s*(?P<cn>[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+)[元圆](?P<frac>整|正)[）)]"

ANNUAL = re.compile(r"年租金" + WHOLE)

MONTH = re.compile(
    rf"(?:折合|拆合|合计|相当于)?月租金(?:为|[:：])?\s*(?:人民币)?\s*(?P<amount>{NUM})\s*元"
)

YEARS = re.compile(r"(?:在|共|为|计)?(?P<years>[1-9][0-9]?)年租赁期内[，,]\s*租金总额" + WHOLE)

REPEAT = re.compile(
    r"(?P<condition>[甲乙]方未经[甲乙]方同意[，,]中途擅自退租的[，,][甲乙]方应按)(?P<rule>相当于\s*\d+\s*个月租金[（(]即人民币[\d,. ]+元[）)]的标准|合同总租金的\s*\d+(?:\.\d+)?[%％])(?P<end>向[甲乙]方支付违约金)"
)


def unique(pattern, s):
    found = list(pattern.finditer(s))
    return found[0] if len(found) == 1 else None


def money(n):
    return n.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def valid_split(m, gross):
    if not m or not 0 < value(m["rate"]) < 100:
        return False
    net = value(m["net"])
    return net + value(m["vat"]) == gross and net == money(gross / (1 + value(m["rate"]) / 100))


def replace_pair(m, n):
    if n <= 0 or n >= 100000000 or n != int(n) or m["frac"] not in ("整", "正"):
        return []
    return [
        (*m.span("amount"), rendered(n, m["amount"])),
        (*m.span("cn"), upper_parts(n)[0]),
    ]


def split_edits(raw, now, n):
    if not (raw and now and value(raw["rate"]) == value(now["rate"]) and valid_split(raw, n)):
        return []
    return [(*now.span(k), raw[k]) for k in ("net", "vat")]


def area_rate(src, draft):
    if re.search(r"(?:\d,?){16}", src + draft):
        return None
    one = unique(AREA, src)
    two = unique(AREA, draft)
    if not (one and two) or one.groups() != two.groups() or RISK.search(src + draft):
        return None
    rate, size = value(one["unit"]), value(one["area"])
    n = rate * size
    if min(rate, size) <= 0 or n != money(n):
        return None
    raw_fee, fee = unique(FEE, src), unique(FEE, draft)
    if (
        raw_fee
        and fee
        and re.fullmatch(r"[\s，,：:。]*", src[one.end() : raw_fee.start()])
        and raw_fee.start() >= one.end()
        and fee.start() >= two.end()
        and "租金" not in src
        and "不含税" not in src + draft
    ):
        if value(raw_fee["amount"]) == n or raw_fee["amount"] != fee["amount"]:
            return None
        return (
            splice(draft, [(*fee.span("amount"), rendered(n, fee["amount"]))]),
            "monthly_fee",
            str(n),
        )
    # A per-area price alone is not enough for revising the tax section.
    # Demand both a correct numeric/written pair AND an independent tax breakdown in the source.
    raw = list(PAIR.finditer(src))
    cur = list(PAIR.finditer(draft))
    if not (
        len(cur) == len(raw) == 2
        and all(i.start() > one.end() for i in raw)
        and all(i.start() > two.end() for i in cur)
    ):
        return None
    if not any(value(i["amount"]) == upper_value(i) == n for i in raw):
        return None
    ra, ca = unique(PARTS, src), unique(PARTS, draft)
    parts = split_edits(ra, ca, n)
    if not parts:
        return None
    for i in cur:
        repl = replace_pair(i, n)
        if not repl:
            return None
        parts.extend(repl)
    result = splice(draft, parts)
    if not valid_split(unique(PARTS, result), n):
        return None
    return result, "monthly_rent", str(n)


def annual_rate(src, draft, total, total_now):
    if re.search(r"(?:\d,?){16}", src + draft + total + total_now):
        return None
    if RISK.search(src + draft + total + total_now) or re.search(
        "免租|租金递增|分段|浮动|不含税包干", src + draft + total + total_now
    ):
        return None
    yr, mo, end = unique(ANNUAL, src), unique(MONTH, src), unique(YEARS, total)
    yr2, mo2, end2 = (
        unique(ANNUAL, draft),
        unique(MONTH, draft),
        unique(YEARS, total_now),
    )
    if not all([yr, mo, end, yr2, mo2, end2]) or end["years"] != end2["years"]:
        return None
    n = value(mo["amount"]) * 12
    full = n * int(end["years"])
    if upper_value(yr) != n or value(end["amount"]) != full or upper_value(end) != full:
        return None
    edits = split_edits(unique(PARTS, src), unique(PARTS, draft), n)
    year_patch = replace_pair(yr2, n)
    full_patch = replace_pair(end2, full)
    if not all([edits, year_patch, full_patch]):
        return None
    if value(mo2["amount"]) * 12 != n:
        # A prior reviewer can rederive the monthly price from the erroneous
        # annual figure. Restore the original monthly amount only after checking
        # the original written amount, tax split and both multi-year totals.
        if re.match(r"\s*[（(]\s*大写", draft[mo2.end() :]):
            return None
        edits.append((*mo2.span("amount"), mo["amount"]))
    return splice(draft, edits + year_patch), splice(total_now, full_patch), str(n)


def plan(pp, draft):
    global_text = "\n".join(pp.values())
    if SEPARATE.search(global_text) or re.search(
        "分档计价|分期涨租|阶梯(?:式)?租金|多套房屋|多个租赁物|作废的价目", global_text
    ):
        return [], {}, []
    groups = []
    edits = {}
    log = []

    def save(kind, rows, updates, amount):
        actual = {p: s for p, s in updates.items() if draft[p] != s}
        if not actual or edits.keys() & actual.keys():
            return
        edits.update(actual)
        groups.append(sorted(set(rows)))
        log.append(
            {
                "kind": kind,
                "pids": sorted(set(rows)),
                "value": amount,
                "changed": sorted(actual),
            }
        )

    for p, s in pp.items():
        if "面积" in s:
            ans = area_rate(s, draft[p])
            if ans:
                save(ans[1], [p], {p: ans[0]}, ans[2])
        if "年租金" in s and p + 1 in pp:
            ans = annual_rate(s, draft[p], pp[p + 1], draft[p + 1])
            if ans:
                save("annual_rent", [p, p + 1], {p: ans[0], p + 1: ans[1]}, ans[2])
    return groups, edits, log
