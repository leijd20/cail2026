from __future__ import annotations

import re

from cail_review.checks.lease_rates import upper_parts
from cail_review.checks.price_schedule import upper

MONEY = (
    r"(?P<number>[1-9][0-9]{0,7})(?P<scale>万?)(?P<unit>美元|欧元|元)"
    r"[（(]大写[：:](?P<words>[零壹贰叁肆伍陆柒捌玖拾佰仟]{1,15})"
    r"(?P=scale)(?P=unit)整[）)]"
)

ANNUAL = re.compile(r"年度(?P<fee>服务费用?|租金|维护费|货款)为(?:人民币)?" + MONEY)

DUE = re.compile(
    r"(?P<payer>[甲乙供需]方)应于每(?P<period>季度|月)(?:最后一个工作日|末|底|初|[0-9]{1,2}日)?"
    r"支付当期(?P<fee>服务费用?|租金|维护费|货款)(?:人民币)?" + MONEY
)

ADJUSTMENT = re.compile(
    r"不等额|另计|另行支付|另付|暂定|浮动|折扣|优惠价|折让|预付|尾款|首付|首期|末期|最后一期|作废|仅供参考|示例|"
    r"首季|末季|阶梯|按实|抵扣|减免|折算|汇率|封顶|免租|另有约定|"
    r"(?:价款|单价|费用?|金额|租金).{0,6}(?:以.{0,8}为准|调整|另议|变更)|"
    r"以(?:合同)?(?:小写|数字|阿拉伯数字).{0,8}为准|(?:优惠|调整|变更)(?:本合同|年度|维护|服务|后|的){0,3}(?:货款|价款|单价|费用?|金额|租金)"
)


def unique(pattern, pp):
    matches = [(p, m) for p, s in pp.items() for m in pattern.finditer(s)]
    return matches[0] if len(matches) == 1 else (None, None)


def money(m):
    n = int(m["number"])
    parsed = upper(m["words"])
    if not parsed or upper_parts(parsed) != (m["words"], "整"):
        return n, None
    return n, parsed


def replace_cash(text, m, number, words):
    indexes = [i for i, c in enumerate(text) if not c.isspace()]
    for key, new in [("words", words), ("number", str(number))]:
        if m[key] != new:
            text = text[: indexes[m.start(key)]] + new + text[indexes[m.end(key) - 1] + 1 :]
    return text


def reconcile(pars, current, flagged):
    """Only edit the two conflicting amounts. Preserve the separately chosen due date."""
    raw = {p: re.sub(r"\s+", "", s) for p, s in pars.items()}
    a, yearly = unique(ANNUAL, raw)
    if a is None or a not in flagged:
        return {}, {}
    b, periodic = unique(DUE, raw)
    if b is None or b not in flagged or a == b:
        return {}, {}
    draft = {p: re.sub(r"\s+", "", s) for p, s in current.items()}
    x, annual_now = unique(ANNUAL, draft)
    y, due_now = unique(DUE, draft)
    if (a, b) != (x, y) or any(ADJUSTMENT.search(s) for s in (*raw.values(), *draft.values())):
        return {}, {}
    for key in ("fee", "scale", "unit"):
        if len({m[key] for m in (yearly, periodic, annual_now, due_now)}) != 1:
            return {}, {}
    if any(periodic[k] != due_now[k] for k in ("payer", "period")):
        return {}, {}
    n = 4 if periodic["period"] == "季度" else 12
    amount, written = money(periodic)
    old, documented = money(yearly)
    expected = amount * n
    if amount != written or expected != documented or old == expected:
        return {}, {}
    # A third amount in the draft or elsewhere may reflect a separately agreed term.
    allowed = {old, expected}
    if not set(money(annual_now)) <= allowed or any(
        v is None or n * v not in allowed for v in money(due_now)
    ):
        return {}, {}
    summary = re.compile(
        r"(?:全年合计|年费合计|每年合计|全年共计)"
        + str(expected)
        + yearly["scale"]
        + yearly["unit"]
    )
    for s in (*raw.values(), *draft.values()):
        remainder = summary.sub("", DUE.sub("", ANNUAL.sub("", s)))
        if re.search(r"[0-9零壹贰叁肆伍陆柒捌玖拾佰仟]万?(?:美|欧)?元", remainder):
            return {}, {}
    revised = {
        a: replace_cash(current[a], annual_now, expected, yearly["words"]),
        b: replace_cash(current[b], due_now, amount, periodic["words"]),
    }
    edits = {p: v for p, v in revised.items() if v != current[p]}
    return edits, dict(
        annual=a,
        installment=b,
        periods=n,
        rate=amount,
        total=expected,
        unit=yearly["scale"] + yearly["unit"],
    )
