from __future__ import annotations

import re
from decimal import Decimal

from cail_review.checks.term_integrity import (
    BALANCE,
    DEPOSIT,
    HISTORY,
    NUMBER,
    single,
    value,
)

NUM = r"(?:\d+|[一二三四五六七八九十百两壹贰叁肆伍陆柒捌玖拾]+)"

SPAN = rf"{NUM}(?:个)?(?:工作|自然)?(?:日|天|小时|周|月|年)"

TIME = rf"(?:{SPAN}|同日|当天|当日|次日|当场|立即|同步|同时|即刻|之时|届满前|起租日|【[^】]{{0,14}}(?:日数|期限|天数|时间)[^】]*】)"

BOUND = re.compile(TIME + r"|另有约定|另行约定|依附件|详见|以.{1,12}为准|按第.{1,6}条|在合理期限内")

CONTACT = (
    r"(?:送达(?:地址|方式|信息)|通知地址|通讯地址|联系(?:人|信息|方式|地址)|电子邮箱|电话或地址)"
)

CHANGE = rf"(?:变更[^，。；]{{0,16}}{CONTACT}|{CONTACT}[^，。；]{{0,16}}(?:变更|变动|变化))"

NOTICE = re.compile(
    rf"{CHANGE}[^。；，]{{0,14}}，?(?:变更方)?应(?:当)?(?P<when>在变更后|提前|)"
    r"(?P<action>通过EMS特快专递[^。；，]{0,32}书面通知|(?:以书面形式|书面)通知)(?:对方|另一方)"
)

BANK = re.compile(
    r"收款(?:信息|账户)发生变更的，(?:[甲乙]方)?应(?:由[甲乙]方)?(?P<action>书面告知)[甲乙]方，否则"
)

CURE = re.compile(
    r"(?:经|且在)(?:[甲乙供需]方|另一方|守约方)?(?:书面催告|催告|书面通知)后(?P<action>仍(?:未(?:履行|纠正|改正|支付)|不履行))的"
)

TOPUP = re.compile(
    r"(?:保证金|押金)[^；。]{0,45}?[方](?:应|须)在(?:收到|接到)?(?:[甲乙]方)?(?:书面)?通知(?:后|之日起)(?P<action>补足)(?:保证金|押金|[。；，])"
)

CLOSE = re.compile(
    r"(?:合同|协议)(?:解除|终止)后(?P<action>，(?:双方应完成(?:设备归还|费用结算)|[甲乙]方应(?:返还房屋|退还[甲乙]方已付款项)))"
)

INSPECT = re.compile(
    r"(?P<event>货到仓库|安装结束|安装完成|货物送达)后，(?:[甲乙]方|采购方|买方|需方)应在(?P<action>对[^；。，]{2,35}进行(?:核对|检查))(?=[；。，])"
)

HANDOVER = re.compile(
    r"交付时间[：:][甲乙]方应(?P<action>将该房屋)[^，。；]{0,24}交付给[甲乙]方使用[。；]"
)

CHECKS = {
    "notice": (
        NOTICE,
        CHANGE
        + r"|(?:通知|告知).{0,16}变更.{0,12}(?:地址|联系|送达)|地址.{0,10}变更|变更.{0,8}地址",
    ),
    "bank": (
        BANK,
        r"(?:收款|银行|账户).{0,16}(?:变更|更换)|变更.{0,12}(?:收款|银行|账户)",
    ),
    "cure": (
        CURE,
        r"催告|改正期限|宽限期|纠正期限|违约整改|限期履行|书面通知后.{0,12}仍",
    ),
    "top_up": (TOPUP, r"补足|补齐|补缴|补交"),
    "closing": (
        CLOSE,
        r"解除后|解除之日|终止后|终止之日|解除.{0,12}(?:返还|归还|结算|退还)|解除.{0,5}清算",
    ),
    "inspection": (INSPECT, r"初检|核对|进行检查|完成检查|到货检查|检查期限"),
    "handover": (HANDOVER, r"交房|交付(?:时间|日期)|交付房屋|房屋交付|应.{0,18}交付给"),
    "packaging": (
        re.compile(r"入仓标准[^；。]{0,28}由[甲乙]方于合同签订后(?P<action>的约定期限内)提供给"),
        r"入仓标准|包装标准",
    ),
    "grace": (
        re.compile(r"租赁期[（(]含(?P<action>宽限期)[)）]届满后仍未(?:还船|返还|归还)"),
        r"宽限期",
    ),
    "repair": (
        re.compile(
            r"出现故障的，由(?:出租方|出租人|[甲乙]方)(?P<action>完成维修)。[^。]{0,5}未按期完成维修"
        ),
        r"完成维修|修复期限|维修期限|修复完毕|修复故障|维修完成",
    ),
    "refund": (
        re.compile(r"(?:之日起|当日)终止。[甲乙]方应(?P<action>，按)[^；。]{0,15}退还"),
        r"未履行的.{0,6}费|剩余天数|退款期限",
    ),
    "acceptance": (
        re.compile(r"在收到(?:货品|货物|产品|设备)后(?P<action>进行验收)，验收内容"),
        r"验收期限|验收期为|完成验收|进行验收|内未验收|内验收",
    ),
    "objection": (
        re.compile(r"书面异议应(?P<action>提出)，逾期未提出的视为验收合格"),
        r"异议期限|异议期为|提出.{0,6}异议|异议应.{1,18}提出",
    ),
    "remedy": (
        re.compile(
            r"(?:检测|验收)不合格[^。；]{1,55}由[甲乙]方(?P<action>限期)整改、退换并重新检测"
        ),
        r"完成整改|内整改|整改期限|整改期为|重新检测",
    ),
    "early_return": (
        re.compile(
            r"提前收回(?:车辆|房屋|租赁物|设备)的，应(?P<action>按照[甲乙]方实际租赁的时间向[甲乙]方退还)"
        ),
        r"提前收回|退租金|租金退还期限|退还(?:相应的|剩余|多收的)?租金",
    ),
    "reimburse": (
        re.compile(
            r"自行组织维修的，(?:[甲乙]方应完成维修，)?[甲乙]方应(?P<action>支付[甲乙]方维修费用或折抵租金)"
        ),
        r"支付.{0,6}维修费|维修费.{0,8}支付|折抵租金",
    ),
    "proof": (
        re.compile(
            r"(?:受影响方|本合同义务时，)应当?(?P<action>通知(?:另一方|对方)并(?:提供|提交)证明)"
        ),
        r"(?:不可抗力|不可抗拒|受影响方).{0,28}通知|通知(?:另一方|对方)并(?:提供|提交)证明|不可抗力通知期限",
    ),
}

CLAUSE = re.compile(r"[。；;\n]")


def parts(pp):
    return [(p, v) for p, s in pp.items() for v in CLAUSE.split(re.sub(r"\s+", "", s)) if v]


def covered(clauses, mode, key):
    # Test proximity inside a clause, so an unrelated shipping period in
    # another sentence cannot supply a warranty / notice deadline.
    topic = re.compile(CHECKS[mode][1])
    for _, text in clauses:
        for m in topic.finditer(text):
            nearby = text[max(m.start() - 17, 0) : m.end() + 22]
            if mode == "cure":
                # A delay threshold before the demand is not the cure period.
                nearby = text[m.start() : m.end() + 18]
                if "催告" in m[0] and "后仍" in nearby:
                    continue
                kinds = r"维修|租金|房租|货款|服务费|交货|交付|规格|质量|主要义务|严重违约|其他应付费用|逾期付款"
                a = set(re.findall(kinds, key.replace("严重违反", "严重违约")))
                b = set(re.findall(kinds, text.replace("严重违反", "严重违约")))
                if a and b and not a & b:
                    continue
            if mode == "closing":
                # Other survival duties (secrecy, stop-use) are distinct.
                obj = re.search(r"设备归还|费用结算|返还房屋|已付款项", key)
                if obj and not re.search(
                    {
                        "设备归还": r"设备归还|归还设备|返还设备|结算",
                        "费用结算": r"费用结算|结清费用|结算|返还资料|资料返还",
                        "返还房屋": r"返还房屋|退还房屋|腾退|搬离|交还房屋",
                        "已付款项": r"已付|退还款项|退款|退回货款",
                    }[obj[0]],
                    text,
                ):
                    continue
                nearby = text[m.start() : m.end() + 26]
            if mode == "early_return":
                nearby = re.split("，并向|违约金", text[max(0, m.start() - 14) : m.end() + 25])[0]
            if mode == "handover":
                nearby = nearby.replace("交房当日", "交房")
            if mode == "top_up":
                nearby = re.split("通知(?:后|之日起)", nearby)[-1]
            if mode == "acceptance" and "上述验收期限" in nearby and "异议" in nearby:
                continue
            if mode == "objection":
                if "异议后" in nearby and "处理" in nearby:
                    continue
                nearby = nearby.replace("同时附上", "附上")
            if BOUND.search(nearby):
                return True
    return False


def propose(mode, m, source, whole):
    if mode == "proof" and not re.search("不可抗力|不可抗拒", source):
        return
    if mode == "reimburse" and "提供有效凭证" not in source:
        return
    if mode == "notice":
        if not (
            "EMS" in m[0]
            or re.search(
                "否则|未(?:及时|履行)?通知|仍视为|原地址",
                source[m.end() : m.end() + 70],
            )
        ):
            return
        timing = m["when"]
        if timing == "在变更后":
            return "3日内"
        return "3个工作日" if timing else "提前3个工作日"
    if mode == "cure":
        if "书面通知" in m[0] and "守约方" not in m[0]:
            return
        return "15日内" if "严重违" in source[max(0, m.start() - 22) : m.start()] else "7日内"
    if mode == "inspection":
        return "在到货当日" if "货到" in m[0] else "在3日内"
    if mode == "handover" and not (
        "租赁期" in whole
        and re.search("逾期交付|迟延交付|未按.{0,8}交付", whole)
        and len(re.findall(r"自\d{4}年\d{1,2}月\d{1,2}日起至\d{4}年", whole)) == 1
    ):
        return
    if mode == "acceptance" and not re.search(r"逾期未验收.{0,18}视为验收合格", whole):
        return
    if mode == "objection" and not re.search(SPAN + r"内完成验收", source):
        return
    return {
        "top_up": "3日内",
        "closing": "5个工作日内",
        "bank": "提前3个工作日",
        "packaging": "3日内",
        "grace": "3日",
        "handover": "于起租日",
        "repair": "在接到报修后3日内",
        "refund": "于终止之日起10日内",
        "acceptance": "7日内",
        "objection": "在验收期内",
        "remedy": "在收到通知后5日内",
        "early_return": "于3日内",
        "reimburse": "于收到有效凭证后3日内",
        "proof": "在事件发生后3日内",
    }[mode]


def timeline(pars, draft, missing):
    whole = "\n".join(pars.values())
    clauses = parts(pars)
    prepared = parts(draft) if draft != pars else clauses
    for p, s in pars.items():
        if p in missing:
            continue
        t = draft[p]
        for mode, (pattern, _) in CHECKS.items():
            m = pattern.search(s)
            if not m or s.count(m[0]) != 1:
                continue
            term = propose(mode, m, s, whole)
            if not term:
                continue
            key = re.split(r"[。；]", s[: m.end()])[-1]
            if covered(clauses, mode, key):
                continue
            left = s[m.start() : m.start("action")]
            if mode == "remedy":
                left = left[-3:]
            right = m["action"]
            if mode == "inspection":
                left = left[:-1]
            token = left + ("在" if mode == "inspection" else "") + right
            if mode == "inspection" and token not in t:
                token = left + right
            if mode in ("packaging", "remedy"):
                right = ""
            if (
                mode == "acceptance"
                and t.count(token) == 1
                and (
                    implied := re.search(
                        re.escape(re.search(r"收到(?:货品|货物|产品|设备)后", left)[0])
                        + r"("
                        + SPAN
                        + r"内)(?:未验收|完成验收)",
                        "\n".join(draft.values()),
                    )
                )
            ):
                yield p, mode, t.replace(token, left + implied[1] + right), implied[1]
                break
            if t.count(token) == 1:
                if covered(prepared, mode, key):
                    continue
                yield p, mode, t.replace(token, left + term + right), term
                break
            # Keep upstream timing intact, including an equivalent term elsewhere.
            if (
                left
                and right
                and (
                    kept := re.search(
                        re.escape(left)
                        + rf"(?P<kept>[^。；，]{{0,16}}(?:{SPAN}内|在验收期内|于起租日))"
                        + re.escape(right),
                        t,
                    )
                )
            ):
                yield p, mode, t, kept["kept"]
                break


def separate_tax(pars, draft, missing):
    """Remove spurious tax qualifiers only from an exact two-instalment split."""
    money = r"人民币\s*([0-9,]+(?:\.\d{1,2})?)\s*元"
    totals = [
        (p, re.search(r"租金总额[：:]\s*" + money, t))
        for p, t in draft.items()
        if all(
            "不含税" in text and re.search(r"不含税租金之外另行支付.{0,18}税款", text)
            for text in (t, pars[p])
        )
    ]
    if len(totals) != 1 or not totals[0][1]:
        return
    summary, total = totals[0]

    def amount(match):
        return Decimal(match[1].replace(",", ""))

    pair = []
    for stage, pattern in (
        ("预付款", r"预付款：(?P<payer>[甲乙]方)向[甲乙]方支付租金总额的50[%％]，即"),
        (
            "尾款",
            r"尾款：[^。；]{1,32}经(?P<payer>[甲乙]方)确认无误后，(?P=payer)向[甲乙]方支付剩余50[%％]租金，即",
        ),
    ):
        hits = [(p, m) for p, s in pars.items() if (m := re.search(pattern, s))]
        if len(hits) != 1:
            return
        p, m = hits[0]
        s = pars[p]
        paid = re.search(money + r"[；。]$", s)
        if not paid or amount(paid) <= 0 or amount(paid) * 2 != amount(total):
            return
        qualifier = s[:-1] + "（含税）" + s[-1]
        if draft[p] not in {s, qualifier}:
            note = re.fullmatch(
                re.escape(s[:-1])
                + r"（按租金总额([0-9,]+(?:\.\d{1,2})?)元计算）"
                + re.escape(s[-1]),
                draft[p],
            )
            if not note or amount(note) != amount(total):
                return
        pair.append((stage, p, m["payer"], draft[p] == qualifier))
    if pair[0][1] == pair[1][1] or pair[0][2] != pair[1][2]:
        return
    for stage, p, payer, contradicted in pair:
        s = pars[p] if contradicted else draft[p]
        if contradicted:
            yield p, "separate_tax", s, None
        if p in missing or not any("未按约定时间支付租金" in v for v in pars.values()):
            continue
        other = [t for pp in (pars, draft) for q, t in pp.items() if q not in (summary, p)]
        if any(
            re.search(r"(?:付款时间|付款期限|付款日|支付时间|租金支付期限|" + stage + r")", t)
            for t in other
        ):
            continue
        if stage == "预付款":
            anchor = payer + "向"
            term = "应于本合同生效当日"
            updated = s.replace(anchor, payer + term + "向", 1)
        else:
            term = "3日内"
            updated = s.replace("确认无误后，", "确认无误后" + term + "，", 1)
        yield p, "payment", updated, term


def repair_time_unit(source, drafted):
    # A completion can have supplied the unit that was already outside the slot.
    # Require the exact right context, a duration and an original placeholder.
    text = drafted
    for m in re.finditer(
        r"【[^【】\n]{1,35}】(?P<unit>个工作日内|日内|天内|内)(?P<tail>[^。；，\s]{2,6})",
        source,
    ):
        suffix = m["unit"]
        if suffix + suffix in source:
            continue
        rx = re.compile(
            r"(?P<single>(?:"
            + SPAN
            + r"内|质保期内|保修期内|有效期内|验收期内|异议期内|租赁期内))"
            + suffix
            + "(?="
            + re.escape(m["tail"])
            + ")"
        )
        matches = list(rx.finditer(text))
        if len(matches) == 1 and matches[0]["single"].endswith(suffix):
            text = rx.sub(r"\g<single>", text, count=1)
    return text


def deposit_anchor(pars, draft, p):
    """Only restore explicit, repeated amounts with matching parties and instruments."""
    s, t = pars[p], draft[p]
    owed, limit = single(DEPOSIT, s), single(BALANCE, s)
    edited, floor = single(DEPOSIT, t), single(BALANCE, t)
    if not (owed and limit and edited and floor) or HISTORY.search(s + t):
        return
    original = owed["number"]
    changed = edited["number"]
    if (
        original != limit["number"]
        or changed != floor["number"]
        or value(original) <= 0
        or value(original) == value(changed)
    ):
        return
    if owed[0].replace(original + "元", "") != edited[0].replace(changed + "元", ""):
        return
    guard = r"(?:调整|减免|减为|增加|降低|另行确定|变更|减至|分期|补充协议|另有约定|无需支付|不再收取|按月|折抵)"
    for rows in (pars, draft):
        for q, text in rows.items():
            if "保证金" not in text:
                continue
            if re.search(
                r"保证金[^。；]{0,20}" + guard + "|" + guard + r"[^。；]{0,20}保证金",
                text,
            ):
                return
            if q != p and re.search(
                r"保证金[^。；]{0,12}" + NUMBER + r"万?元|" + NUMBER + r"万?元的?(?:租赁)?保证金",
                text,
            ):
                return
    target = re.compile(rf"补足(?:租赁)?保证金至(?P<number>{NUMBER}万?)元")
    if target.search(s) or "补足保证金至原约定足额标准" not in s:
        return
    extra = single(target, t)
    if target.search(t) and (not extra or extra["number"] != changed):
        return
    if not extra and "补足保证金至原约定足额标准" not in t:
        return
    for m in sorted(
        [x for x in (edited, floor, extra) if x], key=lambda x: x.start(), reverse=True
    ):
        t = t[: m.start("number")] + original + t[m.end("number") :]
    return t


def plan(pars, draft, missing):
    adds = set()
    edits = {}
    proof = []
    for p, s in pars.items():
        if "保证金余额低于" in s and draft[p] != s and (fixed := deposit_anchor(pars, draft, p)):
            edits[p] = fixed
            proof.append(dict(p=p, mode="deposit_anchor", term=None, edited=True))
    draft = {**draft, **edits}
    for p, mode, text, period in separate_tax(pars, draft, missing):
        if period is not None:
            adds.add(p)
        edits[p] = text
        proof.append(dict(p=p, mode=mode, term=period, edited=True))
    for p, mode, text, period in timeline(pars, draft, missing):
        adds.add(p)
        if draft[p] != text:
            edits[p] = text
        proof.append(dict(p=p, mode=mode, term=period, edited=p in edits))
    for p in sorted(missing | adds):
        old = edits.get(p, draft[p])
        if "【" in pars[p] and (fixed := repair_time_unit(pars[p], old)) != old:
            edits[p] = fixed
            proof.append(dict(p=p, mode="duplicate_unit", term=None, edited=True))
    return adds, edits, proof
