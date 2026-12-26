from __future__ import annotations

import re

from cail_review.rules.rematch import indices

OTHER = {"甲方": "乙方", "乙方": "甲方", "供方": "需方", "需方": "供方"}

UNSAFE = re.compile(r"第三方|丙方|【[^】]*】|待定|_{2,}|（\s*）|另有约定|以.*?附件为准")


def insertion(a, b):
    if len(b) <= len(a):
        return
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    j = i + len(b) - len(a)
    if a[i:] == b[j:]:
        return b[i:j]


def decide(text, draft, party, other, context):
    added = insertion(text, draft)
    if not added or UNSAFE.search(text + added):
        return
    if re.fullmatch(
        r"[；，]"
        + party
        + r"逾期退还的[，,]每逾期(?:一|1)日应?按应(?:退还|付未付)金额的(?:日?万分之[一二三四五六七八九十]+|0\.\d+%)向"
        + other
        + "支付违约金",
        added,
    ):
        if not (
            re.search(r"(?:保证金|押金)", text)
            and re.search(party + r"[^；。]{0,36}\d+个?工作日内[^；。]{0,12}退还" + other, text)
        ):
            return
        if re.search(
            r"(?:逾期|迟延|未按.{0,8})退还|(?:押金|保证金)[^。；]{0,20}退还[^。；]{0,15}违约金",
            context + text,
        ):
            return
        return "late_refund_fee"
    if re.fullmatch(
        party
        + r"应在验收合格后\d+个工作日内完成结算审定；逾期未审定的，视为认可"
        + other
        + r"提交的结算资料。",
        added,
    ):
        if "验收合格" not in text or "结算依据" not in text or not draft.startswith(text):
            return
        if not re.search(r"经" + party + "审定", context) or not re.search(
            r"(?:双方|共同)签证", context
        ):
            return
        if re.search(
            r"(?:视为|自动|默认)(?:已|予以)?(?:认可|通过|确认)|未审定|逾期审定",
            context + text,
        ):
            return
        return "deemed_settlement"
    if re.fullmatch(
        r"；(?:若|如)"
        + party
        + "违约导致合同解除，"
        + party
        + "应按实际免租天数及首年租金标准向"
        + other
        + "赔偿免租装修期内的租金损失",
        added,
    ):
        if not re.search(other + r"应按实际免租天数及首年租金标准，?向" + party + "补交", text):
            return
        if "违约方应向守约方支付" not in text or re.search(
            r"免租.{0,30}(?:赔偿|补偿)|(?:赔偿|补偿).{0,30}免租", context
        ):
            return
        return "free_rent_charge"


def review(doc, pp, packet):
    cid = doc["contract_id"]
    party = doc.get("review_party")
    if party not in OTHER:
        return packet, {}
    flags, rows = indices(packet["localization"], packet["revision"])
    singles = {}
    protected = set()
    for i, r in enumerate(packet["localization"]):
        if r["contract_id"] != cid:
            return packet, {}
        if r["error_type"] != "stance":
            continue
        ids = [p for a, b in r["location"] for p in range(a, b + 1)]
        if len(ids) == 1:
            singles[ids[0]] = i
        else:
            protected.update(ids)
    drafts = {p: rows.get((cid, p), {}).get("correct_answer") or t for p, t in pp.items()}
    events = {}
    for p in sorted(singles.keys() - protected):
        if not flags[cid, p] <= {"stance", "inconsistency"} or drafts[p] == pp[p]:
            continue
        context = "\n".join(s for q in pp if p != q for s in (pp[q], drafts[q]))
        reason = decide(pp[p], drafts[p], party, OTHER[party], context)
        if reason:
            events[p] = reason
    if not events:
        return packet, {}
    delete = {singles[p] for p in events}
    loc = [r for i, r in enumerate(packet["localization"]) if i not in delete]
    rev = [r for r in packet["revision"] if not r["location"] or r["location"][0][0] not in events]
    if not loc:
        loc = [{"contract_id": cid, "location": [], "error_type": None}]
    return {**packet, "localization": loc, "revision": rev}, events
