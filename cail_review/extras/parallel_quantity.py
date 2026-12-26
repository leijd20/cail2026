from __future__ import annotations

import re
from collections import defaultdict

from cail_review.extras.parallel_span import FILLED, GAP, normalized, width
from cail_review.extras.quantity_boundary import legal_units

AUX = re.compile(
    r"^(?:仍未能|仍不能|仍未|尚未|未能|不能|未予|未按约|未|不|必须|应当|应予|应|须|能够|方可|及时|仍应)"
)

MATERIAL = re.compile(r"[\u3400-\u9fff]")


class QuantityIndex:
    def __init__(self, pp):
        self.pp = pp
        self.text = {p: normalized(raw) for p, raw in pp.items()}
        self.keys = defaultdict(list)
        for q, (s, off) in self.text.items():
            for a, b, u, _ in legal_units(s):
                for end in (b, u):
                    left = s[max(0, a - 24) : a]
                    right = s[end : end + 24]
                    variants = {right}
                    aux = AUX.match(right)
                    if aux:
                        variants.add(right[aux.end() :])
                    for r in variants:
                        if (
                            len(left) >= 3
                            and len(r) >= 2
                            and len(MATERIAL.findall(left[-3:] + r[:2])) >= 3
                        ):
                            self.keys[left[-3:], r[:2]].append((q, a, end, left, r))

    def candidates(self, pid):
        t, off = self.text[pid]
        raw = self.pp[pid]
        offset_by_raw = {k: i for i, k in enumerate(off)}
        markers = {
            offset_by_raw[m.start()]: (offset_by_raw[m.end() - 1] + 1, m.end())
            for m in GAP.finditer(raw)
            if not FILLED.fullmatch(m[0])
        }
        out = {}
        for i in range(3, len(t) - 1):
            if t[i - 1].isdigit():
                continue
            for j, end_raw in [(i, off[i])] + ([markers[i]] if i in markers else []):
                for q, a, end, left, right in self.keys.get((t[i - 3 : i], t[j : j + 2]), ()):
                    if q == pid:
                        continue
                    source, so = self.text[q]
                    gap = self.pp[q][so[a] : so[end - 1] + 1]
                    la = width(t, i - 1, left, len(left) - 1, -1)
                    ra = width(t, j, right, 0, 1)
                    score = len(MATERIAL.findall(t[i - la : i] + t[j : j + ra]))
                    if score < 7 or raw[: off[i]].endswith(gap) or raw[end_raw:].startswith(gap):
                        continue
                    # right may omit a negation or obligation verb while aligning; never copy the verb.
                    origin_right = source.index(right[:ra], end)
                    quote = self.pp[q][so[a - la] : so[origin_right + ra - 1] + 1]
                    h = {
                        "start": off[i],
                        "end": end_raw,
                        "prior": raw[off[i] : end_raw],
                        "span": gap,
                        "source_pid": q,
                        "evidence": quote,
                        "left": t[i - la : i],
                        "right": t[j : j + ra],
                        "score": score,
                    }
                    key = (off[i], end_raw, gap, q)
                    if key not in out or out[key]["score"] < score:
                        out[key] = h
        return sorted(out.values(), key=lambda h: (-h["score"], h["start"], h["source_pid"]))[:8]
