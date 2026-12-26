from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal

from cail_review.rules.rematch import indices

NUMBER = re.compile(r"^\s*(?:[（(]\d{1,2}[）)]|\d{1,2}[.、．](?!\d))?\s*")

OTHER = {"甲方": "乙方", "乙方": "甲方"}

RENT = re.compile(
    r"(?P<who>甲方|乙方)逾期归还[，,]则每逾期一日应向(?P<recipient>甲方|乙方)支付原日租金(?P<rate>\d{1,2}(?:\.\d{1,2})?)倍的滞纳金。"
)

VETO = re.compile(
    r"变更|另行|另有|以.+为准|示例|除外|特别约定|优先适用|丙方|【|待定|免除|不承担|补充协议"
)


def strip_number(text):
    return NUMBER.sub("", text, count=1).rstrip()


def plan(pp, current, party, flags, nulls):
    pairs = defaultdict(list)
    for p, text in pp.items():
        if "逾期归还" in text:
            pairs[strip_number(text)].append(p)
    drop = {}
    fill = {}
    for body, ids in pairs.items():
        matches = list(RENT.finditer(body))
        if len(ids) != 2 or len(matches) != 1 or VETO.search(body):
            continue
        m = matches[0]
        payer, receiver = m["who"], m["recipient"]
        if OTHER[payer] != receiver:
            continue
        ending = f"{payer}还应承担因逾期归还给{receiver}造成的损失。"
        if body[m.end() :] != ending:
            continue
        if any(
            "逾期归还" in t and ("滞纳金" in t or VETO.search(t))
            for p in pp
            if p not in ids
            for t in (pp[p], current[p])
        ):
            continue
        for p, q in (ids, ids[::-1]):
            if (
                not flags.get(p)
                or flags[p] - {"inconsistency", "stance"}
                or "stance" not in flags[p]
            ):
                continue
            if flags.get(q, set()) - {"inconsistency", "stance"} or current[q] != pp[q]:
                continue
            if (
                party == receiver
                and current[p] == pp[p].rstrip()[: -len(ending)] + pp[p][len(pp[p].rstrip()) :]
            ):
                drop[p] = q
            if party != payer or q not in nulls:
                continue
            alt = strip_number(current[p])
            n = RENT.search(alt)
            if not n or not 0 < Decimal(n["rate"]) < Decimal(m["rate"]):
                continue
            if alt != body[: m.start("rate")] + n["rate"] + body[m.end("rate") :]:
                continue
            if current[p] != pp[p].replace(body, alt):
                continue
            fill[q] = (p, pp[q].replace(body, alt))
    return drop, fill


def review(doc, pp, packet):
    party = doc.get("review_party")
    if party not in OTHER:
        return packet, {}
    cid = doc["contract_id"]
    flags, rows = indices(packet["localization"], packet["revision"])
    types = {p: set(f) for (c, p), f in flags.items() if c == cid}
    nulls = {p for (c, p), r in rows.items() if c == cid and r["correct_answer"] is None}
    current = {p: rows.get((cid, p), {}).get("correct_answer") or s for p, s in pp.items()}
    for r in packet["localization"]:
        if r["contract_id"] != cid:
            return packet, {}
        if r["error_type"] == "stance":
            members = [p for a, b in r["location"] for p in range(a, b + 1)]
            if len(members) > 1:
                for p in members:
                    types.setdefault(p, set()).add("group")
    drop, fill = plan(pp, current, party, types, nulls)
    if not drop and not fill:
        return packet, {}
    loc = [
        r
        for r in packet["localization"]
        if not (r["error_type"] == "stance" and r["location"][0][0] in drop)
    ]
    rev = []
    for r in packet["revision"]:
        p = r["location"][0][0]
        if p in drop:
            continue
        rev.append({**r, "correct_answer": fill[p][1]} if p in fill else r)
    if not loc:
        loc = [{"contract_id": cid, "location": [], "error_type": None}]
    events = {p: {"action": "restore", "other": q} for p, q in drop.items()}
    events.update({p: {"action": "copy", "other": q} for p, (q, _) in fill.items()})
    return {**packet, "localization": loc, "revision": rev}, events
