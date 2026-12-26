from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from cail_review.base.textutil import parse_chinese_amount
from cail_review.checks.price_schedule import NUM, rendered, value

DIGITS = "零壹贰叁肆伍陆柒捌玖"

MONTHLY = r"(?:每月(?:含税)?租金(?:总额|合计)?|(?:含税)?月租金(?:总额|合计)?|租金标准为每月)"

MONEY = rf"(?P<amount>{NUM}万?)"

CASH_RATE = re.compile(
    MONTHLY + r"\s*(?:为|是|[：:])?\s*(?:人民币)?[\s【￥]*" + MONEY + r"[】\s]*元"
)

PAIR = re.compile(
    MONTHLY
    + r"\s*(?:为|是|[：:])?\s*(?:人民币)?[\s【￥]*"
    + MONEY
    + r"[】\s]*元(?:整)?\s*[（(]\s*大写[：:\s]*(?:人民币)?[【\s]*"
    + r"(?P<cn>[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+)(?P<gap>】?\s*)[元圆]"
    + r"(?P<frac>(?:[零壹贰叁肆伍陆柒捌玖]角)?零?(?:[壹贰叁肆伍陆柒捌玖]分)?(?:整|正)?)"
)

MONTHS = r"(?P<n>\d+(?:\.\d+)?|[一二两三四五六七八九十])"

COLLATERAL = re.compile(
    MONTHS
    + r"\s*个?月(?:的)?租金\s*(?:的(?:违约金|保证金|押金))?[\s，,（(]*(?:即|计|等于|共计)?\s*(?:人民币)?\s*"
    + MONEY
    + r"\s*元"
)

PERCENT = re.compile(
    r"月租金的\s*(?P<n>\d+(?:\.\d+)?)\s*[%％]\s*(?:即|计|等于|共计)\s*(?:人民币)?\s*"
    + MONEY
    + r"\s*元"
)

TOTAL = re.compile(
    r"(?:合同期内|租赁期内)[（(]\s*(?P<n>\d+)\s*个月\s*[）)]\s*(?:预计)?(?:含税)?租金总额\s*(?:为|[：:])?\s*(?:人民币)?\s*"
    + MONEY
    + r"\s*元"
)

FOLLOW = re.compile(
    r"(?:保证金余额低于|补足保证金至|押金余额低于|补足押金至)\s*(?:人民币)?\s*" + MONEY + r"\s*元"
)

SEPARATE = re.compile(
    r"另(?:租|一处|一物业|一场地)|分别计租|分别计价|独立结算|单独结算|分开计租|不同租赁物|新旧租约|另一合同|不同合同|上一租约|前一租约|以往合同|押金.{0,24}(?:固定金额|与.{0,8}脱钩)|原(?:月)?租金(?:改为|作废)|原.{0,12}(?:报价|租金表|合计表).{0,8}作废|补充协议.{0,16}(?:生效|变更|调整)|改按.{0,12}(?:租金|元/月)|以.{0,12}(?:新租金|变更单)为准"
)

VARIABLE = re.compile(
    r"免租|免收租金|递增|递减|租金自动调整|分段计租|阶梯|首月半价|折扣|装修优惠|上调|下调|每平方米.{0,6}(?:月租|计价)|按面积计价|(?:总额|合计).{0,16}(?:包含|包括|含有).{0,20}(?:服务费|杂费|物业|税外费用)|融资租赁"
)

OTHER_SCOPE = re.compile(
    r"(?:首年|首月|上一|下一|上年|当年|同期|上期|次年|另一|另行|其他(?:房|商|仓)|车位|仓库在|不含税|美元|港币|上限|最高|至多|不超过|不低于|不少于|至少|最低|举例|示例|假设|例如|假定|拟议|旧标准|调整后)"
)

CN_COUNTS = dict(zip("一二两三四五六七八九十", (1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10), strict=True))


def upper_value(m):
    whole = parse_chinese_amount(m["cn"] + "元")
    frac = sum(
        Decimal(DIGITS.index(d)) / (10 if unit == "角" else 100)
        for d, unit in re.findall(r"([零壹贰叁肆伍陆柒捌玖])([角分])", m["frac"])
    )
    return Decimal(whole) + frac


def upper_parts(n):
    # Render conventional RMB with the same four-digit grouping as the source.
    whole, cents = divmod(int(n * 100), 100)
    if not 0 < whole < 100000000:
        return None
    sections = []
    for group in (whole // 10000, whole % 10000):
        s = str(group)
        chars = []
        for i, c in enumerate(s):
            if c != "0":
                chars.append(DIGITS[int(c)] + ("", "拾", "佰", "仟")[len(s) - i - 1])
            elif chars and chars[-1] != "零":
                chars.append("零")
        sections.append("".join(chars).rstrip("零"))
    big, small = sections
    digits = big + "万" if big else ""
    if big and 0 < whole % 10000 < 1000:
        digits += "零"
    digits += small
    if not cents:
        return digits, "整"
    jiao, fen = divmod(cents, 10)
    return digits, (DIGITS[jiao] + "角" if jiao else "零") + (DIGITS[fen] + "分" if fen else "")


@dataclass(frozen=True)
class Quote:
    kind: str
    factor: Decimal
    amount: Decimal
    pid: int
    span: tuple[int, int]
    text: str


def quotes(pars, permit_total):
    found = []
    for pid, text in pars.items():
        for kind, pattern in (
            ("months", COLLATERAL),
            ("percent", PERCENT),
            ("total", TOTAL),
        ):
            if kind == "total" and not permit_total:
                continue
            for m in pattern.finditer(text):
                start = max(text.rfind(c, 0, m.start()) for c in "；;。") + 1
                prefix = text[max(start, m.start() - 24) : m.start()]
                tail = text[m.end() : m.end() + 15]
                if re.search(r"(?:加上?|另加|以及|连同|与|及)(?:相当于)?$", prefix.rstrip()):
                    continue
                if OTHER_SCOPE.search(prefix) or re.match(
                    r"\s*(?:/\s*平方|/㎡|至|[-~]|起|以上|以下)", tail
                ):
                    continue
                factor = Decimal(CN_COUNTS.get(m["n"], m["n"]))
                if factor <= 0:
                    continue
                if kind == "percent":
                    factor /= 100
                found.append(
                    Quote(
                        kind,
                        factor,
                        value(m["amount"]),
                        pid,
                        m.span("amount"),
                        m["amount"],
                    )
                )
    return found


def splice(text, edits):
    for lo, hi, v in sorted(edits, reverse=True):
        text = text[:lo] + v + text[hi:]
    return text


def plan(pars, current):
    matches = [(p, m) for p, s in pars.items() for m in PAIR.finditer(s)]
    if len(matches) != 1:
        return {}, set(), []
    p, seed = matches[0]
    a, b = value(seed["amount"]), upper_value(seed)
    if a == b or min(a, b) <= 0:
        return {}, set(), []
    raw = "\n".join(pars.values())
    draft_doc = "\n".join(current.values())
    if SEPARATE.search(raw) or SEPARATE.search(draft_doc):
        return {}, set(), []
    if sum(len(CASH_RATE.findall(s)) for s in pars.values()) != 1:
        return {}, set(), []
    if re.search(
        r"(?:月租金|租价|租金)(?:自动|逐年|每年)?(?:递增|递减)|分阶段计租|前.{0,5}个月.{0,25}第.{0,5}个月起",
        raw,
    ):
        return {}, set(), []
    has_adjustment = VARIABLE.search(raw) or VARIABLE.search(draft_doc)
    source = quotes(pars, not has_adjustment)
    if not source:
        return {}, set(), []
    possible = [v for v in (a, b) if all(q.factor * v == q.amount for q in source)]
    if len(possible) != 1:
        return {}, set(), []
    good = possible[0]
    other = b if good == a else a
    # A whole-yuan deposit may have been rounded when the monthly rate has cents.
    # If every witness is also within its displayed precision of the other candidate,
    # exact division does not distinguish the two underlying rent quotations.
    if all(
        abs(other * q.factor - q.amount) < Decimal(1).scaleb(-len(q.text.partition(".")[2]))
        for q in source
    ):
        return {}, set(), []
    proof = [
        {
            "pid": q.pid,
            "evidence": q.kind,
            "amount": str(q.amount),
            "factor": str(q.factor),
        }
        for q in source
    ]
    # Process only a draft which still refers to the same rental rate and constraints.
    pairs = list(PAIR.finditer(current[p]))
    if len(pairs) != 1:
        return {}, {p}, proof
    m = pairs[0]
    if not {value(m["amount"]), upper_value(m)} <= {a, b}:
        return {}, {p}, proof
    edits = {}
    rate_edits = []
    if value(m["amount"]) != good:
        rate_edits.append(
            (
                *m.span("amount"),
                seed["amount"] if a == good else rendered(good, m["amount"]),
            )
        )
    if upper_value(m) != good:
        cap = (seed["cn"], seed["frac"]) if b == good else upper_parts(good)
        if not cap:
            return {}, {p}, proof
        rate_edits.extend([(*m.span("cn"), cap[0]), (*m.span("frac"), cap[1])])
    if rate_edits:
        edits[p] = rate_edits
    draft_quotes = quotes(current, not has_adjustment)
    for q in source:
        # A repeated, indistinguishable expression may refer to another payment.
        def matches(seq, q=q):
            return [v for v in seq if (v.pid, v.kind, v.factor) == (q.pid, q.kind, q.factor)]

        current_refs = matches(draft_quotes)
        if len(matches(source)) != 1 or len(current_refs) != 1:
            continue
        [ref] = current_refs
        expected = q.amount
        wrong = other * q.factor
        if ref.amount not in (expected, wrong):
            continue
        replacements = []
        if ref.amount != expected:
            replacements.append((*ref.span, q.text))
        # Follow a balance only when its paragraph documents the same base deposit.
        if q.kind != "total" and ("保证金" in pars[q.pid] or "押金" in pars[q.pid]):
            balances = [value(t["amount"]) for t in FOLLOW.finditer(pars[q.pid])]
            if balances and set(balances) == {expected}:
                for t in FOLLOW.finditer(current[q.pid]):
                    if value(t["amount"]) == wrong:
                        replacements.append((*t.span("amount"), rendered(expected, t["amount"])))
        if replacements:
            edits.setdefault(q.pid, []).extend(replacements)
    changes = {pid: splice(current[pid], set(spans)) for pid, spans in edits.items()}
    return changes, {p}, proof
