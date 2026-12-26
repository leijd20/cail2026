from __future__ import annotations

import re
from decimal import Decimal

from cail_review.checks.price_schedule import rendered, value

NUMBER = r"\d{1,9}(?:,\d{3}){0,2}(?:\.\d{1,2})?"

DEPOSIT = re.compile(
    rf"(?P<role>[甲乙]方)(?:应|需|须)向[甲乙]方(?:提供|支付|交纳)(?P<number>{NUMBER}万?)元的?租赁保证金"
)

EMPTY_DEPOSIT = re.compile(
    r"(?P<role>[甲乙]方)(?:应|需|须)向[甲乙]方(?:提供|支付|交纳)(?P<number>【(?:待填写|保证金金额|租赁保证金金额)?】|_+)元?的?租赁保证金"
)

BALANCE = re.compile(rf"保证金余额低于(?P<number>{NUMBER}万?)元")

FIXED_YEAR = re.compile(
    rf"年租金为\s*(?:人民币)?\s*(?P<n>{NUMBER})\s*元[，,]\s*双方约定按月(?:以[^，。]{{1,10}})?支付"
)

MONTHLY = re.compile(
    rf"每月\s*\d{{1,2}}\s*日前向[甲乙]方支付每月租金\s*(?:人民币)?\s*(?P<n>{NUMBER})\s*元"
)

VARIABLE = re.compile(
    "免租|租金优惠|优惠期|递增|浮动租金|淡季|旺季|每年上调|自动调整|阶梯|不同租金|含其他费用|另付租金|年租金含|不足整月|分段|另计|按季|分期涨价|按天计租|价外|实付租金|年付|月付优惠|计费周期不同|非自然月|闰年|另收|租金折扣|另有租金约定|不含税|多套|起租期优惠"
)

HISTORY = re.compile(
    "旧合同|举例|示例|摘录|参考文本|作废|不适用本条|变更前|变更为|已经修改|另有约定优先|新旧对照|假设|例外约定"
)

RANGE = re.compile(
    r"【(?P<who>[甲乙]方)保证金比例[（(](?P<a>\d{1,2})[%％]\s*[-—至~]\s*(?P<b>\d{1,2})[%％]内[）)]】(?=作为)"
)

DAYS = r"(?:\d{1,3}|[一二三四五六七八九十两]{1,4})(?:个)?(?:工作)?[日天]"

PERIOD = rf"(?:{DAYS}|(?:\d{{1,2}}|[一二三四五六七八九十两]{{1,3}})个?[年月])"


def single(rx, s):
    hits = list(rx.finditer(s))
    return hits[0] if len(hits) == 1 else None


def source_deposit(s, t):
    """Recover only a value stated twice, never a disputed or newly negotiated amount."""
    original = single(DEPOSIT, s)
    target = single(EMPTY_DEPOSIT, t)
    floor = single(BALANCE, s)
    if not (
        original
        and target
        and floor
        and original["role"] == target["role"]
        and original["number"] == floor["number"]
    ):
        return None
    if value(original["number"]) <= 0 or re.search(
        "减免|减为|另行确定|调整保证金|降低保证金|分期缴纳|分期支付|不再收取|无需支付",
        s + t,
    ):
        return None
    if BALANCE.search(t) and BALANCE.search(t)["number"] != original["number"]:
        return None
    if original[0].replace(original["number"] + "元", "") != re.sub(
        re.escape(target["number"]) + "元?", "", target[0]
    ):
        return None
    t = t[: target.start()] + original[0] + t[target.end() :]
    other = single(re.compile("保证金余额低于(?:原约定足额标准|前述约定金额|前述金额|上述金额)"), t)
    if other:
        t = t.replace(other[0], floor[0])
    return t


def fixed_rent(pp, draft):
    """Select the expressly payable monthly installment, holding every other term fixed."""
    full = "\n".join(pp.values())
    if VARIABLE.search(full) or HISTORY.search(full) or VARIABLE.search("\n".join(draft.values())):
        return
    if not re.search(r"租赁期\s*[1-9]\d?\s*年", full) or re.search(
        r"租赁期\s*\d+\s*年\s*\d+\s*个月", full
    ):
        return
    pairs = [(p, m) for p, s in pp.items() for m in FIXED_YEAR.finditer(s)]
    rates = [(p, m) for p, s in pp.items() for m in MONTHLY.finditer(s)]
    if len(pairs) != 1 or len(rates) != 1:
        return
    (p, y), (q, mo) = pairs[0], rates[0]
    if q != p + 1 or full.count("年租金") != 1 or full.count("每月租金") != 1:
        return
    if (
        y[0] not in draft[p]
        or mo[0] not in draft[q]
        or re.search("大写|附加|其他费用|另行|除外", pp[p] + pp[q])
    ):
        return
    if "含税" in pp[p] and "含税" not in pp[q]:
        return
    old = value(y["n"])
    expected = value(mo["n"]) * 12
    if (
        min(old, expected) <= 0
        or expected == old
        or abs(expected - old) > Decimal("0.1") * expected
    ):
        return
    # Additional conflicting monetary references require their own adjudication.
    rest = "\n".join(v for i, v in pp.items() if i not in (p, q))
    if y["n"] in rest or re.search(
        r"(?:月租金|年租|租金总额|每月房租)(?:为|：)?\s*(?:人民币)?\s*\d+\s*元", rest
    ):
        return
    t = draft[p].replace(y[0], y[0].replace(y["n"], rendered(expected, y["n"]), 1), 1)
    return p, q, t


def plan(pp, draft, missing, *, proposals=True):
    groups = []
    adds = set()
    edits = {}
    proof = []
    original = "\n".join(pp.values())
    alltext = original + "\n" + "\n".join(draft.values())

    def put(p, t, kind, mode, add=False, links=None):
        if not t or t == edits.get(p, draft[p]):
            return
        edits[p] = t
        if add and p not in missing:
            adds.add(p)
        if links:
            groups.append(links)
        proof.append(dict(p=p, rule=kind, mode=mode, add_missing=add and p not in missing))

    fix = fixed_rent(pp, draft)
    if fix:
        p, q, t = fix
        put(p, t, "fixed_monthly_installment", "calculation", links=[p, q])
    for p, s in pp.items():
        if HISTORY.search(s) or not s.strip():
            continue
        t = edits.get(p, draft[p])
        if "租赁保证金" in s:
            put(p, source_deposit(s, t), "repeated_deposit", "original")
            t = edits.get(p, t)
        if not proposals:
            continue
        # A range is specified but the agreement lacks a selected rate.
        band = single(RANGE, s)
        if (
            band
            and band[0] in t
            and p in missing
            and 0 < int(band["a"]) < int(band["b"]) <= 30
            and band["who"] + "则以" in s
            and not re.search("双方另行|暂不|阶梯|另行通知", s)
        ):
            rate = (Decimal(band["a"]) + Decimal(band["b"])) / 2
            put(
                p,
                t.replace(band[0], format(rate, "f") + "%"),
                "bounded_security_rate",
                "proposed",
            )
        # A deadline is required by the express late-payment provision. A deadline
        # for replenishing or returning the deposit does not settle the initial one.
        owed = single(DEPOSIT, s)
        if (
            owed
            and s.lstrip().startswith(owed[0])
            and owed["role"] + "未按期足额缴纳保证金" in s
            and "逾期" in s
            and "每日" not in s[: owed.end()]
        ):
            other = "\n".join(z for lines in (pp, draft) for i, z in lines.items() if i != p)
            # A forfeiture provision mentioning an amount already paid has no initial due date.
            other = re.sub("没收[甲乙]方交纳的租赁保证金", "", other)
            if not re.search(
                "保证金缴纳|租赁保证金|支付保证金|交付保证金|押金支付|保证金支付|缴付保证金|预付保证金|保证金应|交纳保证金|保证金交纳|(?:日内|当日|日前).{0,20}保证金",
                other,
            ) and not re.search(
                "支付期限|缴纳期限|签订后|生效后|支付时间|按前款|按本合同第|保证金于|最迟应|交付前",
                s,
            ):
                supplied = (
                    re.escape(owed[0][:3])
                    + rf"(?:在|于)(?:本)?(?:合同|协议)(?:签订|生效)(?:之日起|后){DAYS}内"
                    + re.escape(owed[0][3:])
                )
                if t.count(owed[0]) == 1 and not re.search(
                    "支付期限|缴纳期限|签订后|生效后|支付时间|按前款|按本合同第|保证金于|最迟应|交付前",
                    t,
                ):
                    put(
                        p,
                        t.replace(owed[0], owed[0][:3] + "在本合同生效后3日内" + owed[0][3:]),
                        "initial_deposit_due",
                        "proposed",
                        True,
                    )
                elif p not in missing and re.search(supplied, t):
                    # The generated draft may already supply the deadline. The source
                    # still lacks it, so update the label without changing that draft.
                    adds.add(p)
                    proof.append(
                        dict(
                            p=p,
                            rule="initial_deposit_due",
                            mode="already_completed",
                            add_missing=True,
                        )
                    )
        introduced = (
            "货物到达后【验收期限天数】日内提出书面异议" in t
            and "逾期未提出书面异议" in s
            and "到达后安排验收" in s
        )
        if p in missing or introduced:
            t = edits.get(p, draft[p])
            # Known label and unambiguous unit, but no specific previously stated deadline.
            for clue, raw, slot, answer, block in [
                (
                    "balance_return",
                    "期满押金退还日数",
                    r"期满结算完成后(【(?:期满押金退还日数)?】)日内无息退还",
                    "5",
                    rf"(?:结算(?:完成)?后|期满后){DAYS}内[^。]{{0,6}}退还",
                ),
                (
                    "tail_payment",
                    "尾款支付天数",
                    r"验收合格且异议期届满后(【尾款支付天数】)日内",
                    "7",
                    rf"(?:尾款[^。]{{0,20}}{DAYS}|{DAYS}内[^。]{{0,7}}支付尾款|异议期届满后{DAYS})",
                ),
                (
                    "repack",
                    "返修重包装完成天数",
                    r"通知后(【返修重包装完成天数】)日内返修或重新包装",
                    "7",
                    rf"{DAYS}内(?:返修或)?重新包装",
                ),
                (
                    "overpayment",
                    "多余款项退还期限",
                    r"应在(【多余款项退还期限】)内退还已收取的多余款项",
                    "解除合同后7日",
                    rf"{DAYS}内退还(?:已收取的)?多余款项",
                ),
                (
                    "arrival_check",
                    "逾期未提出书面异议",
                    r"货物到达后(【验收期限天数】)日内提出书面异议",
                    "3",
                    rf"(?:到达后|货到后|验收期(?:限)?为){DAYS}",
                ),
            ]:
                m = single(re.compile(slot), t)
                if (
                    m
                    and raw in s
                    and not re.search(block, alltext)
                    and (clue != "overpayment" or "合同解除后" in s)
                ):
                    t = t[: m.start(1)] + answer + t[m.end(1) :]
                    put(p, t, clue, "proposed", introduced and clue == "arrival_check")
        # Explicit lapse consequences without a period or defined external schedule.
        t = edits.get(p, draft[p])

        def complete(key, span, replacement, trigger, veto):
            if (
                s.count(span) == t.count(span) == 1
                and re.search(trigger, s)
                and not re.search(veto, alltext)
            ):
                put(p, t.replace(span, replacement), key, "proposed", True)

        if "异议" in s:
            complete(
                "objection_reply",
                "收到乙方书面异议后负责处理",
                "收到乙方书面异议后7日内负责处理",
                "逾期未处理的，视为认可",
                rf"(?:收到|接到)[^。]{{0,10}}异议后{DAYS}|异议处理期限|异议答复期限",
            )
        if "质保期" in s and "保质期" in original and "包装" in original:
            complete(
                "warranty_duration",
                "自验收合格之日起提供质保期",
                "自验收合格之日起至产品包装标示的保质期届满之日止提供质保",
                "质保范围为本合同项下的全部产品",
                rf"(?:质保期|质量保证期)(?!内|届满)[^。]{{0,22}}(?:{PERIOD}|保质期)|保质期届满之日止提供质保|按附件.{0, 8}质保|质保期限另",
            )
        if "退换或补足" in s:
            complete(
                "replacement_due",
                "在双方约定的期限内负责免费退换或补足",
                "在确认不符合约定之日起7日内负责免费退换或补足",
                "未按前述期限完成退换",
                rf"{DAYS}内[^。]{{0,8}}(?:换货|补足|退换)|退换期限",
            )
        if "逾期交货" in s:
            complete(
                "referenced_penalty",
                "应向甲方偿付逾期交货的违约金",
                "应按逾期交货部分价款的万分之五每日向甲方支付违约金",
                "每延迟一天，应按本条第2项约定的标准向甲方支付逾期交货违约金",
                r"逾期交货[^。]{0,38}(?:%|％|万分之|千分之|元)|逾期交货违约金标准|另有约定的违约金",
            )
    return groups, adds, edits, proof
