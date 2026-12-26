from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from cail_review.checks import price_schedule as prices

INDEX = re.compile(r"(\d{1,3})[.．、]")

QUANTITY = re.compile(rf"({prices.NUM})\s*({prices.UNITS})")

CAP_TOTAL = re.compile(
    r"(?:合计|总计|合同总金额|合同总价款)[：:\s]*(?:大写[：:\s]*)?(?:人民币)?([零壹贰叁肆伍陆柒捌玖拾佰仟万萬亿]+)[元圆](?:正|整)"
)

PAYMENT = re.compile(
    r"(?:支付|付|按|为|占)\s*(?:本)?合同(?:总金额|总价款|总价)(?:的)?\s*"
    rf"(?P<rate>{prices.NUM})\s*[%％]\s*(?:作(?:为)?|支付|缴付|的)?\s*(?:预付款|定金|首期款|首付款|进度款|货款|尾款)?"
    rf"\s*[（(，,]?\s*(?:合计|共计|即|计|折合)\s*(?:人民币|RMB|[￥¥])?\s*(?P<amount>{prices.NUM})\s*元"
)

RISK = re.compile(
    r"折扣|折让|优惠价|价款变更|调整(?:后的?)?(?:总价|价款|付款金额)|(?:以|按)实际.{0,10}(?:结算|计价)|暂定(?:总价|总额)|最高限价|抵扣|减免|四舍五入至|取整至|外币|汇率|含税.{0,6}不含税|价外|另计(?:运费|税费)|固定定金|定金(?:封顶|上限)|封顶金额"
)

TABLE_NOTE = re.compile(
    r"^(?:上述|以上|各项)?(?:产品|商品|货物|设备)(?:的)?(?:具体)?(?:材质|规格|尺寸|技术|型号)"
)

EXCEPT_PAYMENT = re.compile(
    r"违约金|举例|例如|假设|最高|最低|不得超过|不超过|抵扣|扣除|冲抵|另行|上限|下限|以.{0,12}为准|草案|作废|取消|[美欧]元"
)

SPECIAL = re.compile(
    r"(?:本期|定金|预付款|首付款).{0,20}(?:固定为|取整|另计|封顶|减免|不参与|以[^。；;]{0,36}为准)|(?:其他|另一|另附)(?:合同|项目)的结算|(?:本表|本清单).{0,12}(?:作废|仅供|仅列|部分价款)|(?:合同总价|合同价款)以.{0,12}为准|(?:分别|各自|独立)结算|(?:独立|单独|另行签订的)[^。；;]{0,12}合同|(?:替代|取代|废止).{0,8}(?:价目表|清单)|(?:总额|总价|报价表).{0,8}(?:失效|作废)|折后|[美欧]元|港币"
)


@dataclass(frozen=True)
class Field:
    pid: int
    start: int
    end: int
    written: str
    expected: Decimal
    kind: str


def figure(s):
    m = re.fullmatch(rf"\s*(?:[￥¥]|人民币)?\s*({prices.NUM})\s*(?:元)?\s*", s)
    return m


def schedule(pars):
    ids = sorted(pars)
    heads = [i for i, p in enumerate(ids) if pars[p].strip() == "序号"]
    if len(heads) != 1:
        return None
    start = heads[0]
    first = next(
        (
            i
            for i in range(start + 1, min(start + 16, len(ids)))
            if INDEX.fullmatch(pars[ids[i]].strip())
        ),
        None,
    )
    if first is None:
        return None
    header = [pars[p].strip() for p in ids[start:first]]
    if prices.columns(header) != [len(header) - 3, len(header) - 2, len(header) - 1]:
        return None
    # Each numbered row must end in a quantity with a unit, a bare unit price and a line amount.
    # Descriptive model/specification cells may be absent in individual rows.
    qty_header = re.fullmatch(rf"(?:采购|计划)?数量(?:[（(]({prices.UNITS})[)）])?", header[-3])
    if not qty_header or not all(
        re.fullmatch(r"(?:含税)?(?:单价|金额|合价|小计)(?:[（(](?:人民币)?元[)）])?", s)
        for s in header[-2:]
    ):
        return None
    i = first
    items = []
    while i < len(ids) and (m := INDEX.fullmatch(pars[ids[i]].strip())):
        if int(m[1]) != len(items) + 1:
            return None
        qidx = next(
            (
                j
                for j in range(i + 2, min(len(ids), i + len(header) - 2))
                if QUANTITY.fullmatch(pars[ids[j]].strip())
            ),
            None,
        )
        if qidx is None or qidx + 2 >= len(ids):
            return None
        q, u, a = ids[qidx : qidx + 3]
        quantity = QUANTITY.fullmatch(pars[q].strip())
        unit, amount = figure(pars[u]), figure(pars[a])
        if not unit or not amount or (qty_header[1] and qty_header[1] != quantity[2]):
            return None
        product = prices.value(quantity[1]) * prices.value(unit[1])
        if product <= 0 or product.adjusted() > 15 or product != product.quantize(Decimal(".01")):
            return None
        items.append((q, u, a, product, amount))
        i = qidx + 3
    if len(items) < 2 or i >= len(ids):
        return None
    if TABLE_NOTE.match(pars[ids[i]].strip()) and not re.search(
        r"价[格款]|(?:单|总)价|费用|折扣|税费", pars[ids[i]]
    ):
        i += 1
    if i + 1 >= len(ids):
        return None
    total_pid, numeric_pid = ids[i : i + 2]
    cn = CAP_TOTAL.fullmatch(pars[total_pid].strip())
    arabic = figure(pars[numeric_pid])
    if not (cn and arabic):
        return None
    total = sum(v for _, _, _, v, _ in items)
    if total != prices.upper(cn[1]) or total != prices.value(arabic[1]):
        return None
    return items, total, total_pid, numeric_pid


def audit(pars):
    tab = schedule(pars)
    if not tab or any(
        RISK.search(s) or SPECIAL.search(s) or prices.BLOCK.search(s) for s in pars.values()
    ):
        return {}, {}
    rows, total, p, n = tab
    if any(amount != total for _, _, amount in prices.contract_totals(pars, p)):
        return {}, {}
    bad = [
        Field(a, *m.span(1), m[1], v, "line") for _, _, a, v, m in rows if prices.value(m[1]) != v
    ]
    if len(bad) > 1:
        return {}, {}
    proof = {
        "capital_pid": p,
        "numeric_pid": n,
        "total": str(total),
        "rows": [[q, u, a, str(v)] for q, u, a, v, _ in rows],
    }
    for pid, s in pars.items():
        if pid <= n or EXCEPT_PAYMENT.search(s):
            continue
        matches = list(PAYMENT.finditer(s))
        if len(matches) != 1 or re.search(
            r"(?:不含税|本批|单项|另案|另一合同|补充协议|其他项目|情形下)", s
        ):
            continue
        m = matches[0]
        rate = prices.value(m["rate"])
        if not 0 < rate < 100:
            continue
        value = total * rate / 100
        if (
            0 < rate < 100
            and value == value.quantize(Decimal(".01"))
            and value != prices.value(m["amount"])
        ):
            bad.append(Field(pid, *m.span("amount"), m["amount"], value, "payment"))
    return {b.pid: b for b in bad}, proof


def plan(pars, current):
    original, source = audit(pars)
    if not original:
        return {}, set(), {}
    live, proof = audit(current)
    edits = {}
    if proof == source:
        for pid in original.keys() & live.keys():
            a, b = original[pid], live[pid]
            if a.kind == b.kind and a.expected == b.expected:
                s = current[pid]
                edits[pid] = s[: b.start] + prices.rendered(b.expected, b.written) + s[b.end :]
    return (
        edits,
        set(original),
        {
            **source,
            "discrepancies": {p: [v.kind, v.written, str(v.expected)] for p, v in original.items()},
        },
    )
