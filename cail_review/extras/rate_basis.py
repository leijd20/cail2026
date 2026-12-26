from __future__ import annotations

import re

from cail_review.extras import local_edits as editor

RATE = re.compile(r"每日(?:0\.\d{1,5}[%％]|[0-9](?:\.\d{1,4})?‰|万分之[一二三四五六七八九十])")


def merge(source, proposal, pair, party):
    if not proposal or not party or party not in pair or source.count("违约金") != 1:
        return
    if re.search(
        "最高|上限|另有约定|足额|全额|不予|豁免|放弃|抵扣|有权|不得|已支付|不应|无须|拒绝|不需|例外|免除|即使|无论|保证金|由第三|代为|代付|连带|选择|全部逾期|除非|不论|超过|不足|退货|余额|尚欠",
        source,
    ):
        return
    other = pair[1 - pair.index(party)]
    if source.count(party) != 1 or source.count(other) != 1:
        return
    if not re.search(
        party
        + r"逾期(?:付款|支付(?:合同)?(?:价款|货款|款项))的，应按照?(?:全部货款金额|货款总额|货款总金额|合同总价款|合同总金额)计算向"
        + other
        + r"(?:偿付|支付)(?:逾期付款的)?违约金。$",
        source,
    ):
        return
    matches = [
        e
        for who, e in editor.debtor_options(source, pair, editor.weights())
        if who == party and e.action == "base"
    ]
    if len(matches) != 1:
        return
    e = matches[0]
    width = len(proposal) - len(source)
    if width <= 0:
        return
    added = proposal[e.end : e.end + width]
    if not RATE.fullmatch(added) or not re.search(r"[1-9一二三四五六七八九十]", added):
        return
    if proposal != source[: e.end] + added + source[e.end :]:
        return
    after = e.apply(proposal)
    if editor.DIGITS.findall(proposal) != editor.DIGITS.findall(after):
        return
    return after


def review(doc, pp, packet):
    party = doc.get("review_party")
    pair = next((p for p in editor.PAIRS if party in p), None)
    if not pair:
        return packet, {}
    revisions = list(packet["revision"])
    events = {}
    for j, r in enumerate(revisions):
        if set(r["error_types"]) != {"missing_element", "stance"}:
            continue
        p = r["location"][0][0]
        if r["location"] != [[p, p]] or pp[p] != r["original_text"]:
            continue
        if any(
            q != p
            and re.search(
                "逾期付款.{0,22}(?:全部货款金额|货款总金额|货款总额|合同总金额|合同总价款)",
                text,
            )
            for q, text in pp.items()
        ):
            continue
        draft = r["correct_answer"]
        final = merge(pp[p], draft, pair, party)
        if final:
            revisions[j] = {**r, "correct_answer": final}
            events[p] = {"action": "base", "from": draft, "to": final}
    return ({**packet, "revision": revisions}, events) if events else (packet, {})
