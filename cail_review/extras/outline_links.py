from __future__ import annotations

import re
from collections import Counter

from cail_review.checks import clause_numbers as cn
from cail_review.rules.clause_numbers import apply_conflicts

EXEMPT = re.compile(
    r"重号|同号条文|编号不变|条号不变|保留原(?:有)?(?:编号|序号|条号)|无需重编|沿用.*原编号|前版条号|参照摘录|按照原编号|并列方案|示例合同|跳号|另册|条目各自编号"
)

NESTED = re.compile(r"^一、有下列情形之一的，.{0,55}解除本合同：.*二、.{0,80}解除.*三、合同解除后")


def majors(view):
    """An inner enumerated list can occupy a whole paragraph under a short heading."""
    heads = []
    for p, s in sorted(view.items()):
        if cn.BOUNDARY.match(s) or EXEMPT.search(s):
            return []
        h = cn.heading(p, s)
        if not h or h.kind != "major":
            continue
        if (
            h.n == 1
            and NESTED.search(s.strip())
            and re.search(r"、解除权条款\s*$", view.get(p - 1, ""))
        ):
            continue
        if s[h.span[1] :].lstrip()[:1] != "、":
            return []
        heads.append(h)
    return heads


def choose(pp, body):
    original, rows = majors(pp), majors(body)
    if not 7 <= len(rows) <= 24 or [h.p for h in rows] != [h.p for h in original]:
        return []
    ids = {h.p: i for i, h in enumerate(rows, 1)}
    if rows[-1].n != len(rows) or not any(h.n == ids[h.p] for h in rows[:2]):
        return []
    delta = [i for i, h in enumerate(rows, 1) if i != h.n]
    if not 1 <= len(delta) <= 2 or (len(delta) == 2 and delta[1] - delta[0] < 3):
        return []
    if any(src.n != cur.n and ids[cur.p] != cur.n for src, cur in zip(original, rows, strict=True)):
        return []
    counts = Counter(h.n for h in rows)
    found = []
    for i in delta:
        h = rows[i - 1]
        if counts[i] or counts[h.n] != 2 or not 1 <= h.n <= len(rows):
            continue
        peer = rows[h.n - 1]
        if peer.n != h.n or original[h.n - 1].n != h.n:
            continue
        if any(
            cn.recognized_exception(view, {"p": p, "part": 0})
            for view in (pp, body)
            for p in [h.p, peer.p]
        ):
            continue
        anchors = [q.p for j, q in enumerate(rows, 1) if q.n == j and abs(j - i) <= 5]
        if len(anchors) < 4:
            continue
        if i > 1 and rows[i - 2].n != i - 1 or i < len(rows) and rows[i].n != i + 1:
            continue
        # Do not interpret the decimals of a separate numbered list as direct children.
        child = []
        for j in [i, h.n]:
            p = rows[j - 1].p
            end = rows[j].p if j < len(rows) else max(body) + 1
            lists = []
            for view in (pp, body):
                ls = []
                items = []
                for q in range(p + 1, end):
                    d = cn.heading(q, view.get(q, ""))
                    if not d:
                        continue
                    if d.kind == "item":
                        items.append(d.n)
                    if d.kind == "decimal":
                        if (
                            len(items) >= 2
                            and items == list(range(1, len(items) + 1))
                            and items[-1] == d.parent
                        ):
                            continue
                        ls.append((d.parent, d.n))
                lists.append(ls)
            if lists[0] != lists[1] or any(a and a != j for a, b in lists[0]):
                return []
            child.append(lists[0][:2] == [(j, 1), (j, 2)])
        if i == 1 and not all(child):
            continue
        if not any(child) and (len(anchors) < 5 or i == 1 or i == len(rows)):
            continue
        if not any(child) and len(body[h.p].strip()) > 42:
            continue
        if any(
            re.search(
                "第"
                + cn.chinese(h.n)
                + r"(?:部分|章|条)[^。；]{0,10}"
                + re.escape(body[h.p].split("、", 1)[-1][:4]),
                v,
            )
            for v in body.values()
        ):
            continue
        found.append((h.p, peer.p, i))
    return found if len(found) == len(delta) else []


def delivery(raw, draft, pp, p):
    # A separately specified posting method does not cure a contradictory courier sentence.
    fragment = "无论是否签收、拒收或被退回，均以"
    tail = "签收之日视为送达；拒收或被退回的，以退回之日视为送达；"
    if "快递送达" not in draft or not draft.endswith(fragment + tail):
        return
    if not re.fullmatch(re.escape(draft[: -len(tail)]) + r"发出之日起第[1-9]日视为送达；", raw):
        return
    if any(
        q != p
        and re.search(r"退回之日|以投邮之日|拒收", s)
        and not ("张贴送达" in s and "快递" not in s)
        for q, s in pp.items()
    ):
        return
    return draft.replace(fragment + tail, "收件人签收的，以" + tail)


def review(doc, pp, packet):
    cid = doc["contract_id"]
    if any(r.get("contract_id") != cid for r in packet["localization"] + packet["revision"]):
        return packet, {}
    body = dict(pp)
    events = {}
    fixes = {}
    for r in packet["revision"]:
        if not r["location"] or not r["correct_answer"]:
            continue
        p = r["location"][0][0]
        if r["location"] != [[p, p]] or r["original_text"] != pp[p]:
            return packet, {}
        body[p] = r["correct_answer"]
    for r in packet["revision"]:
        if not r["location"] or not r["correct_answer"] or r["error_types"] != ["stance"]:
            continue
        p = r["location"][0][0]
        t = delivery(pp[p], body[p], pp, p)
        if t and t == delivery(pp[p], body[p], body, p):
            fixes[p] = t
            events[p] = {"kind": "delivery"}
    pairs = []
    for p, q, n in choose(pp, body):
        pairs.append((p, q))
        h = cn.heading(p, body[p])
        fixes[p] = cn.change(body[p], h, n)
        events[p] = {"kind": "major", "peer": q, "want": n, "old": h.n}
    if not fixes:
        return packet, {}
    return apply_conflicts(cid, pp, packet, pairs, fixes), events
