from __future__ import annotations

import re
from collections import Counter

from cail_review.extras.rent_preconditions import PAIR, compact

DAYS = r"([1-9]\d{0,2})(日|天)"


def restore(party, payer, raw, edited):
    first = r"(\d+)[、.]" + payer + r"迟延支付(?:房租|租金)超过"
    second = r"(\d+)[、.](?:严重欠费：)?" + payer + r"逾期支付租金、物业费或其他应付费用累计超过"
    demand = "，经" + party + "书面催告后"
    single = first + DAYS + demand
    repeated = second + DAYS + demand + DAYS + "内仍未付清的。"
    a, b = raw
    m = re.fullmatch(single + "仍未履行的。", a)
    n = re.fullmatch(repeated, b)
    if not m or not n or int(n[1]) != int(m[1]) + 1:
        return
    u = re.fullmatch(single + DAYS + "内仍未履行的。", edited[0])
    v = re.fullmatch(repeated, edited[1])
    if not u or not v:
        return
    if not (
        int(m[2]) < int(n[2]) < int(v[2])
        and u[2] == v[2]
        and int(n[4]) < int(v[4])
        and u[4] == v[4]
    ):
        return
    # Reject all other edits, including shifted units and changed list numbers.
    replacement = u[4] + n[5] + "内"
    grace = n[4] + n[5] + "内"
    if a[: m.start(2)] + u[2] + a[m.end(2) :].replace(demand, demand + replacement) != edited[0]:
        return
    if b[: n.start(2)] + v[2] + b[n.end(2) :].replace(grace, replacement) != edited[1]:
        return
    return a.replace(demand, demand + grace)


def authorized(pp, p, party, payer):
    for i in range(p - 1, max(-1, p - 10), -1):
        if i not in pp:
            return False
        s = compact(pp[i])
        if re.search(
            r"第[\d一二三四五六七八九十]+条|催告|丙方|" + payer + r"(?:亦)?有权.{0,4}解除",
            s,
        ):
            return False
        if re.search(r"发生下列情形(?:的)?，" + party + r"有权单方解除[：:]$", s):
            return True
    return False


def review(doc, pp, packet):
    party = doc.get("review_party")
    if party not in PAIR:
        return packet, {}
    payer = PAIR[party]
    loc, rev = packet["localization"], packet["revision"]
    if any(r.get("contract_id") != doc["contract_id"] for r in [*loc, *rev]):
        return packet, {}
    hits = []
    for p, s in pp.items():
        q = p + 1
        if payer + "迟延支付" not in s or q not in pp or not authorized(pp, p, party, payer):
            continue
        if any(
            "丙方" in t or (i not in (p, q) and "催告" in t and re.search(r"租金|房租|欠费", t))
            for i, t in pp.items()
        ):
            continue

        def touches(row, lo=p, hi=q):
            return any(a <= hi and b >= lo for a, b in row["location"])

        pair = sorted((r for r in rev if touches(r)), key=lambda r: r["location"])
        flags = Counter([(p, "missing_element"), (p, "stance"), (q, "stance")])
        matched = [r for r in loc if touches(r)]
        if (
            len(pair) != 2
            or len(matched) != 3
            or any(r["location"] not in ([[p, p]], [[q, q]]) for r in matched)
        ):
            continue
        if Counter((r["location"][0][0], r["error_type"]) for r in matched) != flags:
            continue
        if any(
            r["location"] != [[i, i]]
            or r["original_text"] != pp[i]
            or Counter(r["error_types"]) != Counter(t for j, t in flags if i == j)
            or not r["correct_answer"]
            for i, r in zip([p, q], pair)
        ):
            continue
        text = restore(party, payer, (s, pp[q]), [r["correct_answer"] for r in pair])
        if text:
            hits.append((p, q, text))
    if len(hits) != 1:
        return packet, {}
    p, q, text = hits[0]
    locations = [
        r for r in loc if r["error_type"] != "stance" or r["location"] not in ([[p, p]], [[q, q]])
    ]
    rows = [
        {**r, "error_types": ["missing_element"], "correct_answer": text}
        if r["location"] == [[p, p]]
        else r
        for r in rev
        if r["location"] != [[q, q]]
    ]
    return {**packet, "localization": locations, "revision": rows}, {
        p: "separate_cure",
        q: "cumulative",
    }
