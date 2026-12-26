from __future__ import annotations

import re
from itertools import groupby

from cail_review.checks.delivery_columns import OPPOSITE, columns, header, shape

LABEL = {
    "phone": "电话",
    "contact": "联系人",
    "email": "电子邮箱",
    "address": "邮寄地址",
    "chat": "微信",
    "fax": "传真",
    "phone_fax": "电话传真",
}

CHANNELS = {
    "电子邮箱": r"电子邮件|电子邮箱|邮箱",
    "微信": r"微信",
    "邮寄地址": r"特快专递|快递|EMS|邮寄|送达地址|寄送",
    "电话": r"拨打|电话通知|拨通",
    "传真": r"传真",
}

OPERATING = re.compile(r"(?:送达|交接|报告|寄送|通知|拨打|拨通|回执|快递|确认以下信息)")


def candidates(pars):
    rows = {}
    for start, line in pars.items():
        party = header(line)
        if not party:
            continue
        form = columns(pars, start)
        for empty, entries in groupby(form, key=lambda row: not pars[row[0]].strip()):
            slot = [p for p, _ in entries]
            if empty and 1 <= len(slot) <= 3:
                rows[tuple(slot)] = {
                    "key": f"g{slot[0]}",
                    "party": party,
                    "start": start,
                    "pids": slot,
                }
    return list(rows.values())


def proposals(pp):
    forms = {p: (who, columns(pp, p)) for p, s in pp.items() if (who := header(s))}
    heads = sorted(forms)
    result = []
    for g in candidates(pp):
        start = g["start"]
        who, own = forms[start]
        owned = {LABEL[k] for _, kinds in own for k in kinds if k in LABEL}
        alternatives = []
        for other in heads:
            if {who, forms[other][0]} not in OPPOSITE or abs(start - other) > 19:
                continue
            first, last = sorted((start, other))
            if len(forms[first][1]) != last - first - 1:
                continue
            peer = forms[other][1]
            offsets = set()
            for i, (p, kinds) in enumerate(own):
                if kinds and min(abs(p - x) for x in g["pids"]) <= 3:
                    hits = [j for j, (_, kk) in enumerate(peer) if kk == kinds]
                    if len(hits) == 1 and sum(kk == kinds for _, kk in own) == 1:
                        offsets.add(hits[0] - i)
            if len(offsets) != 1:
                continue
            off = offsets.pop()
            if any(
                kk and 0 <= i + off < len(peer) and peer[i + off][1] and kk != peer[i + off][1]
                for i, (_, kk) in enumerate(own)
            ):
                continue
            indices = [p - start - 1 + off for p in g["pids"]]
            if not all(
                0 <= i < len(peer) and peer[i][1] and all(k in LABEL for k in peer[i][1])
                for i in indices
            ):
                continue
            labels = [[LABEL[k] for k in peer[i][1]] for i in indices]
            if any(set(row) <= owned for row in labels):
                continue
            alternatives.append(
                {
                    "type": "相邻双方栏",
                    "fields": labels,
                    "evidence": [peer[i][0] for i in indices],
                }
            )
        if not alternatives:
            # Here a field count is used only for explicitly named channels.
            # Restrict to the surrounding notice section, never collect the entire contract's contacts.
            near = {
                p: s
                for p, s in pp.items()
                if start - 12 <= p <= max(g["pids"]) + 12
                and len(s) > 14
                and OPERATING.search(s)
                and not shape(s)
            }
            for p, s in near.items():
                fields = {
                    f for f, pat in CHANNELS.items() if re.search(pat, s, re.IGNORECASE)
                } - owned
                if len(fields) == len(g["pids"]) and re.search(
                    r"有效|指定|应当|上述|必须|须|以.{0,12}为准", s
                ):
                    alternatives.append(
                        {
                            "type": "本节指定的有效渠道",
                            "fields": sorted(fields),
                            "evidence": [p],
                        }
                    )
        if alternatives:
            distinct = {tuple(str(f) for f in v["fields"]) for v in alternatives}
            if len(distinct) == 1:
                result.append({**g, "hypothesis": alternatives[0]})
    return result
