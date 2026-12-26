from __future__ import annotations

import re
from collections import defaultdict

from cail_review.rules.paired_terms import tight
from cail_review.rules.remaining_terms import CLOCK
from cail_review.rules.rematch import apply_form_changes, indices

PARTY = r"(?:(?:出|承)租(?:人|方)[（(]?)?([甲乙]方)[）)]?[：:][^、，；。：:]{2,58}(?:公司|企业)(?:[（(]以下简称\1[）)])?"

FIRST = re.compile(PARTY)

MERGED = re.compile(r"统一社会信用代码[：:][0-9A-Za-z*]{8,20}" + PARTY)

CONTACT = re.compile(
    r"([供需甲乙]方)联系人[：:][^，。；]{2,18}，(?:联系)?电话[：:][^，。；]{5,23}，(?:联系)?地址[：:][^，。；]{4,70}，"
)

PAIRS = ({"甲方", "乙方"}, {"供方", "需方"})

RATE = r"(?:[0-9]+(?:\.[0-9]+)?[%％‰]|[万千百]分之[一二三四五六七八九十0-9]+)"

RATE_SLOT = re.compile(r"应向([甲乙]方)偿付(不能交货|退货)部分货款的违约金")

LATE = re.compile(
    r"([甲乙]方)(逾期交货|逾期付款)的，应按(?:逾期交付部分|全部)货款金额计算，?向([甲乙]方)偿付\2的违约金"
)

BOUNDARY = re.compile(
    r"另行约定|另有约定|适用第|见附件|另行协商|以附件|分批履行|其他约定优先|按附件"
)


def field_repairs(raw, draft):
    # One company's filled code shares a line with the other company's name.
    for p in raw:
        if raw[p] or draft[p] or p not in list(raw)[:12]:
            continue
        if not re.match(r"第[一1]条|根据|为明确|为保护|依据|本着", raw.get(p + 1, "")):
            continue
        actors = []
        for doc in (raw, draft):
            a = FIRST.fullmatch(doc.get(p - 2, ""))
            b = MERGED.fullmatch(doc.get(p - 1, ""))
            if not a or not b or a[1] == b[1]:
                break
            if sum(s.count("信用代码") for s in doc.values()) != 1:
                break
            # Ignore only the explicitly opposite party's invoicing tax ID.
            if any(
                re.search(
                    "注册号|机构代码|证件号码|税号|识别号|代码另",
                    re.sub(
                        a[1] + r"开票信息：名称：[^；，。]{2,48}；纳税人识别号：[A-Za-z0-9*]+；",
                        "",
                        s,
                    ),
                )
                for s in doc.values()
            ):
                break
            actors.append(b[1])
        if len(actors) == 2 and actors[0] == actors[1]:
            yield p, "identity", "统一社会信用代码：以签约时核验的登记证照为准"
    # Require the actual service method, both parties and both unfinished
    # rows. Do not derive an email address from an unrelated contact.
    if any(
        "@" in s
        or re.search(
            r"电(?:子)?邮箱|邮箱地址|另行指定|不适用电子|不采用电子|不得.{0,6}电子邮件",
            s,
        )
        for doc in (raw, draft)
        for s in doc.values()
    ):
        return
    for p, s in raw.items():
        if not re.search(r"送达信息[：:]$", s):
            continue
        if not all(
            "电子邮件" in doc.get(p - 1, "")
            and "电子邮件" in doc.get(p + 3, "")
            and "送达日" in doc[p + 3]
            for doc in (raw, draft)
        ):
            continue
        roles = [CONTACT.fullmatch(raw.get(i, "")) for i in (p + 1, p + 2)]
        if (
            not all(roles)
            or {m[1] for m in roles} not in PAIRS
            or any(raw[i] != draft[i] for i in (p + 1, p + 2))
        ):
            continue
        for i, m in zip((p + 1, p + 2), roles):
            yield i, "email", f"电子邮箱：以{m[1]}在首次电子送达前书面确认的邮箱为准。"


def confirmed_rate(s, t, others):
    if s == t or BOUNDARY.search(s) or re.search(RATE, s):
        return False
    for pattern in (RATE_SLOT, LATE):
        if not (m := pattern.search(s)):
            continue
        event = m[2]
        if any(event in x and "违约金" in x and re.search(RATE, x) for x in others):
            continue
        if pattern == RATE_SLOT:
            actor = "甲方" if m[1] == "乙方" else "乙方"
            if not re.search(actor + r"(?:中途)?" + event, s[: m.start()]) or not t.startswith(
                s[: m.start()]
            ):
                continue
            repair = re.escape(m[0][:-4]) + r"的?" + RATE + r"的?违约金"
            if re.search(repair, t):
                return True
        elif m[1] != m[3] and re.search(
            m[1]
            + event
            + r"的，应按(?:逾期交付部分货款|全部货款|逾期付款|逾期交付)金额每日"
            + RATE
            + r"计算，?向"
            + m[3]
            + r"偿付"
            + event
            + "的违约金",
            t,
        ):
            return True
    return False


def accepted(versions, action):
    for doc in versions:
        for v in doc.values():
            for part in re.split(r"[；;。]", v):
                if re.search(action, part) and (CLOCK.search(part) or BOUNDARY.search(part)):
                    return True
    return False


def periods(p, raw, draft):
    s, t = raw[p], draft[p]
    if BOUNDARY.search(s + t):
        return
    for pattern, condition, check, old, new, key in [
        (
            r"[甲乙]方收到验收资料完成核验",
            "逾期未提出书面异议",
            r"完成核验|验收资料|核验期限|异议期限|验收期",
            "收到验收资料完成核验",
            "收到验收资料后5个工作日内完成核验",
            "verify",
        ),
        (
            r"[甲乙]方收到交付材料出具验收意见",
            "逾期无书面异议",
            r"验收意见|书面异议|异议期限|验收期",
            "收到交付材料出具验收意见",
            "收到交付材料后5个工作日内出具验收意见",
            "opinion",
        ),
        (
            r"全部服务周期结束后开展整体终验",
            "验收通过",
            r"终验|最终验收|整体验收",
            "全部服务周期结束后开展整体终验",
            "全部服务周期结束后10个工作日内开展整体终验",
            "final_check",
        ),
    ]:
        if (
            condition not in s
            or not (m := re.search(pattern, s))
            or s.count(old) != 1
            or t.count(m[0]) != 1
        ):
            continue
        if key == "final_check" and not ("当期服务验收" in raw.get(p - 1, "") and "最终结算" in s):
            continue
        if key != "final_check" and "视为" not in s:
            continue
        if key == "verify":
            # The time for the other party to remedy a rejected service is
            # not the time allowed to verify the materials in the first place.
            docs = tuple(
                {**x, p: re.sub(r"告知[甲乙]方\d+日内整改", "告知对方整改", x[p])}
                for x in (raw, draft)
            )
        else:
            docs = (raw, draft)
        if accepted(docs, check):
            continue
        yield key, old, new


def apply_implicit(cid, pars, result, *, audit=None):
    labels, rev = indices(result["localization"], result["revision"])
    current = {p: rev.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    raw, draft = [{p: tight(s) for p, s in v.items()} for v in (pars, current)]
    wanted = {}
    additions = set()
    proof = defaultdict(list)

    def record(p, key, text):
        new = "missing_element" not in labels.get((cid, p), ())
        if new:
            additions.add(p)
        if text != current[p]:
            wanted[p] = text
        proof[key].append(dict(p=p, added=new, edited=text != current[p]))

    for p, key, fragment in field_repairs(raw, draft):
        record(p, key, current[p].rstrip() + fragment)
    for p, s in raw.items():
        if (
            "违约金" in s
            and "missing_element" not in labels.get((cid, p), ())
            and confirmed_rate(
                s,
                draft[p],
                [v for d in (raw, draft) for q, v in d.items() if q != p and "违约金" in v],
            )
        ):
            record(p, "rate", current[p])
        for key, old, new in periods(p, raw, draft):
            if current[p].count(old) == 1 and p not in wanted:
                record(p, key, current[p].replace(old, new))
                break
    if audit is not None:
        audit.update(proof)
    return apply_form_changes(cid, pars, result, additions, wanted)
