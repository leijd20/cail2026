from __future__ import annotations

import re
from difflib import SequenceMatcher

from cail_review.checks.remedy_roles import PAIRS

MATE = {x: y for a, b in PAIRS for x, y in ((a, b), (b, a))}

PARTY = re.compile(
    "|".join(
        r"[\s*]{0,5}".join(map(re.escape, n)) for n in sorted(MATE, key=lambda n: (-len(n), n))
    )
)

EVENT = re.compile(
    r"验收|签收|签署|签发|出具|开具|发票|提交|代收|收款|账户|支付|付款|付清|交付|提供|交货|接收|提供|维修|维保|退还|返还|结算|保管费|工资|转入|承担|转交|通知|书面同意|领回|领取|采购"
)


def tokens(text):
    groups = []
    pos = 0
    for m in PARTY.finditer(text):
        for j in range(pos, m.start()):
            if text[j] != "*" and not text[j].isspace():
                groups.append((text[j], j, j + 1, False))
        groups.append((re.sub(r"[\s*]", "", m.group()), m.start(), m.end(), True))
        pos = m.end()
    for j in range(pos, len(text)):
        if text[j] != "*" and not text[j].isspace():
            groups.append((text[j], j, j + 1, False))
    return groups


def align_roles(src, draft):
    a, b = tokens(src), tokens(draft)
    ka = ["\0" if x[3] else x[0] for x in a]
    kb = ["\0" if x[3] else x[0] for x in b]
    slots = []
    for i, j, n in SequenceMatcher(None, ka, kb, autojunk=False).get_matching_blocks():
        for step in range(n):
            x, y = a[i + step], b[j + step]
            if not (x[3] and y[3] and MATE.get(x[0]) == y[0]):
                continue
            if len(x[0]) != len(y[0]) and draft[y[1] : y[2]] != y[0]:
                continue
            left = max(0, step - 10)
            right = min(n, step + 11)
            ctx = kb[j + left : j + right]
            # Reject roles aligned by a common character or party token alone.
            if sum(t.isalnum() for t in ctx) < 5:
                continue
            if not EVENT.search(draft[max(0, y[1] - 27) : y[2] + 42]):
                continue
            slots.append(
                {
                    "i": len(slots) + 1,
                    "start": y[1],
                    "end": y[2],
                    "original_start": x[1],
                    "original": x[0],
                    "current": y[0],
                }
            )
    return slots


def fill(draft, slots, replacements):
    out = draft
    for s in reversed(slots):
        if s["i"] not in replacements:
            continue
        a, b = s["start"], s["end"]
        v = replacements[s["i"]]
        if v == s["original"] and len(s["current"]) == len(v):
            chars = iter(v)
            v = "".join(c if c == "*" or c.isspace() else next(chars) for c in draft[a:b])
        out = out[:a] + v + out[b:]
    return out


def evidence(row, pp, p):
    q = row.get("p")
    w = row.get("quote")
    return (
        type(q) is int
        and q != p
        and q in pp
        and isinstance(w, str)
        and len(w.strip()) >= 5
        and w in pp[q]
    )
