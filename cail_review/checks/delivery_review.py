from __future__ import annotations

import re
from collections import Counter

from cail_review.checks.delivery_columns import header, row_shape
from cail_review.checks.delivery_proposals import proposals

ROUTES = """你只处理合同的通知路由约定。收到的是规则条文，双方资料表已遮蔽，行号不连续。对每个查询字段分别回答，该主体是否明确启用这一路径。例如“双方同意电子邮件、微信和特快专递均为有效送达方式”表示三个渠道均可用；“本次选专人递送，不使用邮箱”则邮箱未启用。仅一般性示例、备选未选、另一主体或另一事项均不算。只按路由条文判断，此步骤无须知道具体号码或地址。输出 {"answers":[{"key":"原key","field":"原字段名","active":true或false,"p":规则原段号,"quote":"包含渠道和适用约定的连续原文"}]}。"""

DESTINATIONS = """请做信息检索。针对查询的收件主体、通知用途和字段，返回可以直接用于该次通知的目的地。查找全部资料栏和替代约定。若存在同方同用途值、脱敏值、明示对应的住所或附件，或已在本方表里保留了该字段的填写位置，返回 found=true 和连续原文。单纯住所、联系人的名字、另一方账号或另一业务资料不能代替明确另行指定的通知字段。找不到则返回 found=false。只报告是否找到有效去向，无须判断合同有没有缺失。输出 {"answers":[{"key":"原key","field":"原字段名","found":true或false,"p":证据段号或null,"quote":"有值时逐字证据，否则空字符串"}]}。"""

LABEL = {
    "电话": "phone",
    "电子邮箱": "email",
    "微信": "chat",
    "传真": "fax",
    "邮寄地址": "address",
}

EVIDENCE_WORDS = {
    "电话": r"电话|手机|语音通话|致电",
    "电子邮箱": r"邮箱|电子邮件|电邮",
    "微信": r"微信",
    "传真": r"传真",
    "邮寄地址": r"寄送|送达地址|快递|邮寄|通讯地址|通信地址|联系地址|专递|运单|EMS",
}


def normalized_headers(pp):
    out = dict(pp)
    for p, s in pp.items():
        if row_shape(s)[0] != "party":
            continue
        m = re.search("([甲乙])\\s*方", s)
        if m:
            out[p] = m[1] + "方"
    return out


PRINTED = {
    "电话": r"(?:联系|指定|收件)?(?:电话|手机)(?:号码|号)?",
    "电子邮箱": r"(?:指定|联系|收件)?(?:电子邮(?:件|箱)|邮箱|电邮|E-mail|Email)(?:地址)?",
    "微信": r"(?:指定|联系)?微信(?:账号|帐号|号)?",
    "传真": r"传真(?:号码|电话|号)?",
    "邮寄地址": r"(?:邮寄|通讯|通信|联系|快递|文书送达|送达|收件)地址",
}


def printed_in_block(pp, start, fields):
    for p in range(start + 1, start + 23):
        if p not in pp:
            break
        s = pp[p]
        if not s.strip():
            continue
        kind, _ = row_shape(s)
        if kind == "party" or header(s):
            break
        hits = {
            f
            for f, pattern in PRINTED.items()
            if re.search(pattern + r"\s*[：:]", s, re.IGNORECASE)
        }
        if kind != "field" and (not hits or len(s) > 130 or re.search(r"[。！？]", s)):
            break
        if hits.intersection(fields):
            return True
    return False


def choices(pp):
    lookup = {}
    for source in (pp, normalized_headers(pp)):
        for row in proposals(source):
            h = row["hypothesis"]
            fields = sorted({v for f in h["fields"] for v in (f if isinstance(f, list) else [f])})
            ps = tuple(row["pids"])
            if len(fields) != len(ps) or not all(f in LABEL for f in fields):
                continue
            if printed_in_block(pp, row["start"], fields):
                continue
            # Order can be unresolved within a group, so evaluate the full gap together.
            k = (ps, tuple(fields), row["party"])
            lookup[k] = {
                "key": row["key"],
                "ps": ps,
                "fields": fields,
                "party": row["party"],
                "basis": h["type"],
                "evidence": h["evidence"],
                "block": row["start"],
            }
    counts = Counter(r["key"] for r in lookup.values())
    rows = [r for r in lookup.values() if counts[r["key"]] == 1]
    # In one party block each field is supplied once. If two gaps claim it,
    # prefer a uniquely aligned peer column over a field count from prose.
    positions = {}
    for r in rows:
        for f in r["fields"]:
            positions.setdefault((r["block"], f), []).append(r)
    disputed = set()
    for matches in positions.values():
        if len(matches) < 2:
            continue
        peer = [r for r in matches if r["basis"] == "相邻双方栏"]
        keep = peer[0]["key"] if len(peer) == 1 else None
        disputed.update(r["key"] for r in matches if r["key"] != keep)
    return [r for r in rows if r["key"] not in disputed]


def replaced_contact(pp, party, field):
    party = re.escape(party)
    directive = re.compile(
        party
        + r"[^，。；;]{0,18}(?:改用|变更为|更新为|另行指定|仅(?:使用|采用)本(?:段|条))"
        + r"|(?:取代|替换|替代)[^，。；;]{0,6}"
        + party
        + r"|"
        + party
        + r"(?:资料|信息)?栏(?:位)?(?:不另填写|无须另填|无需另填|免填)"
    )
    for p, s in pp.items():
        if not directive.search(s):
            continue
        if re.search(r"不(?:得|能|可)(?:取代|替代|替换)|无关|不用于|已废止", s):
            continue
        nearby = s
        for q in range(p + 1, p + 8):
            if q not in pp or row_shape(pp[q])[0] != "field":
                break
            nearby += "；" + pp[q]
        if re.search(PRINTED[field] + r"\s*[：:]\s*[^；;，, 。]{2,}", nearby, re.IGNORECASE):
            return True
    return False


def check(pp, rows, ask):
    if not rows:
        return []
    payload = {
        "合同原文": list(pp.items()),
        "执行查询": [
            {
                "key": r["key"],
                "主体": r["party"],
                "字段": r["fields"],
                "指定栏位": list(r["ps"]),
            }
            for r in rows
        ],
    }
    rules = [
        (p, s)
        for p, s in pp.items()
        if row_shape(s)[0] not in {"party", "field", "blank"}
        and re.search(r"通知|送达|电话|电邮|邮箱|微信|传真|地址|邮寄|寄送|快递|联络|联系", s)
    ]
    routed = ask(ROUTES, {"路由条文": rules, "执行查询": payload["执行查询"]}).get("answers", [])
    dest = ask(DESTINATIONS, payload).get("answers", [])
    for r in rows:
        valid = []
        ballots = []
        for f in r["fields"]:
            rr = [
                v
                for v in routed
                if isinstance(v, dict) and v.get("key") == r["key"] and v.get("field") == f
            ]
            dd = [
                v
                for v in dest
                if isinstance(v, dict) and v.get("key") == r["key"] and v.get("field") == f
            ]
            if len(rr) != 1 or len(dd) != 1:
                continue
            v, w = rr[0], dd[0]
            p, q = v.get("p"), v.get("quote")
            if (
                v.get("active") is True
                and type(p) is int
                and p in pp
                and isinstance(q, str)
                and len(q.strip()) >= 3
                and q in pp[p]
                and re.search(EVIDENCE_WORDS[f], q, re.IGNORECASE)
                and w.get("found") is False
                and not replaced_contact(pp, r["party"], f)
            ):
                valid.append(f)
            ballots.append({"field": f, "route": v, "destination": w})
        r.update(accepted=sorted(valid) == r["fields"], votes=ballots)
    return rows
