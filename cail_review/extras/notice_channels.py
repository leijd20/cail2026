from __future__ import annotations

import re

from cail_review.rules.rematch import add_field_locations, indices, replace_draft_texts

PHONE = re.compile(r"(?:手机号码?|联系电话|电话|手机)[：:]\s*(1[3-9][0-9]{9})(?!\d)")

CHAT = re.compile(r"微信号[：:]\s*【([甲乙]方)微信号】")

PAIR = re.compile(r"【(甲方|乙方|供货方|采购方)送达邮箱】")

EXCEPT = re.compile(
    r"示例|例如|非必填|选填|可选|不用|无需|未启用|暂不|不使用|不得使用|不适用|取消|另行约定|作废|废止|不接受|不采用|备选|仅限|以下任选"
)

BOUND = re.compile(
    r"同号|号码相同|微信.{0,12}(?:一致|同手机|同电话|手机号|电话号码|[为:：]\s*[a-zA-Z0-9_-])|(?:电话|手机).{0,12}(?:即|亦为|也是|同时为|兼作)微信"
)


def copied_pair(source, current, pp):
    # Recognize only two exact same-party copies. If anything else was
    # edited in the paragraph its attribution must be reviewed separately.
    if source == current or "送达" not in source or EXCEPT.search(source):
        return
    if any(BOUND.search(text) for text in pp.values()):
        return
    if len(CHAT.findall(source)) != 2:
        return
    echoed = source
    repaired = source
    numbers = set()
    for party in ("甲方", "乙方"):
        marker = f"【{party}微信号】"
        if source.count(marker) != 1 or source.count(party + "联系人") != 1:
            return
        left = source.split(marker)[0].rsplit(party + "联系人", 1)
        if len(left) != 2 or re.search("[甲乙]方", left[1]):
            return
        numbers_in_block = PHONE.findall(left[1])
        if len(numbers_in_block) != 1 or numbers_in_block[0] in numbers:
            return
        numbers.add(numbers_in_block[0])
        echoed = echoed.replace(marker, numbers_in_block[0])
        repaired = repaired.replace(marker, f"由{party}在签约时书面确认")
    if echoed == current:
        return repaired


def direct_party(pp, p, party):
    text = re.sub(r"\s+", "", pp[p])
    key = f"【{party}送达邮箱】"
    prefix = text.split(key)[0]
    if re.search(party + r"(?:邮箱)?[:：]$", prefix) and re.search(
        r"电子邮箱|电子邮件|邮箱[:：]", prefix
    ):
        return True
    if re.search(party + r"送达信息[:：](?:电子)?邮箱[:：]?$", prefix):
        return True
    if not re.search(r"电子邮箱[:：]$", prefix):
        return False
    for q in range(p - 1, p - 5, -1):
        prior = re.sub(r"\s+", "", pp.get(q, ""))
        m = re.fullmatch(
            r"(?:[（(]\d[）)])?(甲方|乙方)(?:本合同项下联系方式|送达信息|送达方式)[:：]?",
            prior,
        )
        if m:
            return m[1] == party
        if re.search("甲方|乙方|供货方|采购方", prior):
            return False
    return False


def paired_mail(pp, draft):
    slots = [(p, party) for p, text in pp.items() for party in PAIR.findall(text)]
    if len(slots) != 2 or {a for _, a in slots} not in (
        {"甲方", "乙方"},
        {"供货方", "采购方"},
    ):
        return {}
    if abs(slots[0][0] - slots[1][0]) > 6:
        return {}
    if any(
        re.search(r"[@＠]|电子邮箱[:：]\s*(?:无|不填|同上|另见|见附件)", s)
        for doc in (pp, draft)
        for s in doc.values()
    ):
        return {}
    changed = {}
    for p, party in slots:
        for doc in (pp, draft):
            if not direct_party(doc, p, party) or doc[p].count(f"【{party}送达邮箱】") != 1:
                return {}
            nearby = "".join(doc.get(q, "") for q in range(p - 3, p + 1))
            if not re.search("送达|通知|联系方式", nearby) or EXCEPT.search(nearby):
                return {}
        s = changed.get(p, draft[p])
        s = s.replace(f"【{party}送达邮箱】", f"以{party}在首次电子送达前书面确认的邮箱为准")
        extra = f"【{party}微信号】"
        if (
            extra in pp[p]
            and extra in s
            and not any(BOUND.search(v) for v in pp.values())
            and re.search("微信号[:：]" + re.escape(extra), s)
            and s.count(extra) == 1
        ):
            s = s.replace(extra, f"由{party}在签约时书面确认")
        changed[p] = s
    return changed


def review(cid, pp, packet, *, audit=None):
    flags, previous = indices(packet["localization"], packet["revision"])
    draft = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pp.items()}
    fixes = paired_mail(pp, draft)
    for p, s in pp.items():
        if "微信号】" in s and (t := copied_pair(s, draft[p], pp)):
            fixes[p] = t
    if not fixes:
        return packet
    if audit is not None:
        for p in fixes:
            audit[p] = {
                "rule": "mail_pair" if PAIR.search(pp[p]) else "wechat_pair",
                "added": "missing_element" not in flags.get((cid, p), set()),
            }
    labeled = add_field_locations(cid, set(fixes), packet, scored_order=True)
    return replace_draft_texts(cid, pp, labeled, fixes)
