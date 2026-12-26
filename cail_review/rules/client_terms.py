from __future__ import annotations

import re
from decimal import Decimal

from cail_review.rules.duty_alignment import ACTORS
from cail_review.rules.rematch import indices, replace_draft_texts

OVERRIDE = re.compile(
    r"另有约定|另行约定|另有规定|特别约定|专项约定|补充协议|以附件为准|除外|优先适用|"
    r"不适用|示例|原约定作废|变更为|调整为|分别适用|替代原|另行协商"
)

MONTH = r"[一二两三四五六七八九十]|[1-9][0-9]?"

DAY = r"[1-9]\d{0,2}"

DIGITS = dict(zip("一二三四五六七八九十", range(1, 11), strict=True))


def compact(text):
    return "".join(text.split())


def once(pattern, text):
    matches = list(re.finditer(pattern, text))
    return matches[0] if len(matches) == 1 else None


def replace_part(text, match, sub, group=0):
    a, b = match.span(group)
    return text[:a] + sub + text[b:]


def months(s):
    return int(s) if s.isascii() else DIGITS[s]


def early_return(s, t, client, other):
    # A draft may add a refund deadline. Don't increase a separate damages payment.
    clause = (
        client
        + r"违反本合同约定，提前收回(?:房屋|商铺|厂房|车辆)的，应"
        + r"(?P<due>于"
        + DAY
        + r"(?:个工作日|天|日)内)?按照"
        + other
        + r"实际租赁的时间向"
        + other
        + r"退还相应的租金，并向"
        + other
        + r"支付相当于(?P<months>"
        + MONTH
        + r")个月(?:房租|月租|租金)的违约金"
    )
    a = re.fullmatch(r"\s*(?:\d+[、.])?" + clause + r"。\s*", s)
    b = re.fullmatch(
        r"\s*(?:\d+[、.])?"
        + clause
        + r"(?:；违约金不足以弥补"
        + other
        + r"损失的，"
        + client
        + r"还应赔偿差额)?。\s*",
        t,
    )
    if not a or not b or a["due"] or not b["due"] or months(a["months"]) >= months(b["months"]):
        return
    fixed = s[: b.start("due")] + b["due"] + s[b.start("due") :]
    # Only an increased penalty and a new shortfall obligation can differ.
    without_extra = t.split("；违约金不足以弥补")[0].rstrip("。 ") + "。"
    if replace_part(without_extra, b, a["months"], "months") == fixed.rstrip():
        return fixed


def security(s, t, client, other):
    # Isolate the refund slot from three independent, already specified obligations.
    field = r"【保证金(?:退款|退还)工作日数】"
    refund = client + r"于合同权利义务结清后"
    suffix = r"个工作日内无息退回"
    src = once(refund + field + suffix, s)
    new = once(refund + "(" + DAY + ")" + suffix, t)
    if not src or not new or other + "应向" + client + "缴纳保证金" not in s:
        return
    if not once(field, s):
        return
    proposed = replace_part(s, src, new[0])
    charge = (
        other
        + r"须在"
        + client
        + r"书面通知之日起("
        + DAY
        + r")日内补足保证金至原约定足额标准。"
        + other
        + r"未按本条约定缴纳或补足保证金的，每逾期一日应按未缴或未补足金额的"
        + r"(\d+(?:\.\d+)?)%向"
        + client
        + r"支付违约金；逾期超过("
        + DAY
        + r")日的，"
        + client
        + r"有权解除合同"
    )
    a, b = [once(charge, compact(x)) for x in (proposed, t)]
    if not a or not b:
        return
    if replace_part(compact(t), b, a[0]) != compact(proposed):
        return
    if (
        int(a[1]) <= int(b[1])
        and Decimal(a[2]) >= Decimal(b[2])
        and int(a[3]) <= int(b[3])
        and a[0] != b[0]
    ):
        return proposed


def rent_rate(s, t, client, other):
    terms = (
        other
        + r"未按合同约定时间支付租金的，每逾期一日，应按当期应付未付金额的\s*"
        + r"(?P<rate>(?P<n>[1-9])‰（千分之(?P<word>[一二三四五六七八九])）|"
        + r"0\.0(?P<v>[1-9])%（万分之(?P<small>[一二三四五六七八九])）)"
        + r"向"
        + client
        + r"支付违约金。"
    )
    a, b = [once(terms, x) for x in (s, t)]
    if not a or not b or not a["n"] or not b["v"]:
        return
    if int(a["n"]) != DIGITS[a["word"]] or int(b["v"]) != DIGITS[b["small"]]:
        return
    if "含宽限期" not in s or not re.search(r"含" + DAY + r"日宽限期", t):
        return
    fixed = replace_part(t, b, a["rate"], "rate")
    if re.sub("含" + DAY + "日宽限期", "含宽限期", fixed, count=1) == s:
        return fixed


def suspend(s, t, client, other):
    start = client + "有权暂停" + other + "使用，并要求" + other
    before = once(
        start
        + r"支付违约金\s*[1-9][\d,]*(?:\.\d{2})?\s*元及赔偿因此给"
        + client
        + "造成的全部损失。",
        s,
    )
    after = once(start + "赔偿因此给" + client + "造成的损失。", t)
    if not before or not after:
        return
    fixed = replace_part(t, after, before[0])
    if s.count("必需经") == 1 and fixed == s.replace("必需经", "必须经"):
        return fixed


def cure(s, t, client, other):
    clause = (
        client
        + r"查验后如发现[^，。]{2,30}不符合交付标准，应在查验当日书面告知"
        + other
        + "，"
        + other
        + r"需在(?P<days>\s*"
        + DAY
        + r"\s*)日内完成整改并再次通知"
        + client
        + "验收"
    )
    a, b = [once(clause, x) for x in (s, t)]
    if not a or not b or int(a["days"]) >= int(b["days"]):
        return
    if b[0].replace(b["days"] + "日内完成整改", a["days"] + "日内完成整改") != a[0]:
        return
    for text in (s, t):
        if other + "交付通知后" not in text or client + "有权顺延租赁起始日" not in text:
            return
    return replace_part(t, b, a["days"], "days")


def costs(s, t, client, other):
    prefix = "本合同未列明的与本房屋有关的其他费用"
    old = prefix + "均由" + other + "承担。"
    new = prefix + "，由甲乙双方根据费用性质依法合理分担。"
    if s.count(old) != 1 or t.count(new) != 1:
        return
    if (
        "【代垫费用返还日数】" not in s
        or "如" + client + "垫付了应由" + other + "支付的费用" not in s
    ):
        return
    if not re.search(
        client + "出示相关缴费凭据后【?" + DAY + "】?日内向" + client + "支付相应费用",
        t,
    ):
        return
    return t.replace(new, old)


def tax(s, t, client, other):
    # Restore who bears the stated cost, without changing the tax rate, total or recipient.
    pattern = (
        r"本合同价款为含税价，适用税率为\d+(?:\.\d+)?%，税费由([甲乙供需]方)承担。"
        + client
        + "以银行转账方式支付"
    )
    a, b = [once(pattern, x) for x in (s, t)]
    if not a or not b or a[1] != other or b[1] != client:
        return
    if a[0].replace("税费由" + other, "税费由" + client) != b[0]:
        return
    if any(text.count("税费") != 1 or other + "收款信息" not in text for text in (s, t)):
        return
    return replace_part(t, b, other, 1)


def refund_fee(s, t, client, other):
    # An existing deadline for returning a deposit does not itself imply a new penalty.
    deadline = (
        client + r"(?:应在|自)[^。；]{1,20}?" + DAY + r"个工作日内(?:如数、)?无息退还" + other
    )
    charge = (
        r"；"
        + client
        + r"逾期退还的，每逾期一日应?按(?:应退还金额|应付未付金额)的(?:日万分之[一二三四五六七八九]|0\.\d{1,3}%)向"
        + other
        + r"支付违约金"
    )
    a = once(deadline + "。", s)
    b = once("(" + deadline + ")" + charge + "。", t)
    if not a or not b or a[0] != b[1] + "。" or "逾期退还" in s:
        return
    if any("租赁保证金" not in x or "扣除" not in x for x in (s, t)):
        return
    return replace_part(t, b, a[0])


RULES = (
    (
        early_return,
        "提前收回",
        r"提前收回|提前收房|收回房屋的违约金|提前解除.{0,28}个月房租",
    ),
    (security, "保证金至原约定", r"补足保证金|保证金退款|补缴保证金"),
    (rent_rate, "支付租金的，每逾期", r"支付租金.{0,36}违约金|租金逾期违约金"),
    (suspend, "有权暂停", r"暂停.{0,10}使用.{0,20}违约金"),
    (cure, "完成整改并再次通知", r"整改期限|整改时限|日内完成整改"),
    (costs, "未列明的与本房屋", r"未列明.{0,10}费用|其他费用均由"),
    (tax, "税费由", r"税费|税款|含税价.{0,12}承担|税负|税金"),
    (refund_fee, "无息退还", r"逾期退还|延迟退还|迟延返还|逾期返还"),
)


def preserve(cid, pars, result, *, party=None, audit=None):
    if not isinstance(party, str) or party not in ACTORS:
        return result
    flags, prior = indices(result["localization"], result["revision"])
    current = {p: prior.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    raw = {p: compact(s) for p, s in pars.items()}
    draft = {p: compact(s) for p, s in current.items()}
    wanted = {}
    for p, s in pars.items():
        t = current[p]
        if (
            "stance" not in flags.get((cid, p), ())
            or s == t
            or OVERRIDE.search(raw[p])
            or OVERRIDE.search(draft[p])
        ):
            continue
        for step, anchor, conflict in RULES:
            if anchor not in raw[p]:
                continue
            fixed = step(s, t, party, ACTORS[party])
            if not fixed or fixed == t or compact(fixed) == raw[p]:
                continue
            if any(
                q != p and (re.search(conflict, raw[q]) or re.search(conflict, draft[q]))
                for q in pars
            ):
                continue
            if audit is not None:
                audit.setdefault(p, []).append(step.__name__)
            t = fixed
            wanted[p] = fixed
    return replace_draft_texts(cid, pars, result, wanted)
