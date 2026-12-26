from __future__ import annotations

import re
from itertools import pairwise

from cail_review.checks import signer_rows as signer
from cail_review.checks.delivery_columns import (
    OPPOSITE,
    columns,
    header,
    normalized,
    shape,
)

ID_CAP = r"(?:统一社会信用代码|(?:居民)?身份证号(?:码)?|证件号码|营业执照注册号)"

ID_INLINE = re.compile(ID_CAP + r"[：:为]")

ID_TERMINAL = re.compile(ID_CAP + r"[:：]$")

DISCLOSED = re.compile(
    r"(?:(?:信用代码|纳税人识别号|身份证号码?|证件号码|营业执照注册号)[为:：]?[0-9A-Za-z×＊]{7,}|证件.{0,6}(?:另附|见附件|详见)|(?:登记|主体)信息(?:另附|详见))"
)

EXCLUDE = re.compile(
    r"仅供|样例|示例|无需|不适用|另附|另行提供|另行指定|见附件|详见附件|已作废|不再适用|以下.{0,10}选填|自愿填写|非必填"
)

ROLE = re.compile(r"[甲乙]方|[供需]方")

HEAD = re.compile(
    r"^(?:[甲乙]方|(?:供货|采购|供|需|出卖|买受|出租|承租|委托|受托)[人方]?|使用单位|船舶单位)(?:[(（][^:：]{1,22})?$"
)

ORG = re.compile("公司|合作社|学校|中学|大学|中心|工作室|事务所|企业|工厂|集团")

BODY = re.compile(
    r"^(?:根据|依照|依据|鉴于|本着|经[甲乙双各]|甲[、,，]?乙|双方|[甲乙]方因|为了?|第[一1]|一[、．.]|[1１][.、．]|按照|兹|考虑到|就|合同目的|本合同|本协议)"
)

ANCHOR = re.compile(
    r"^(?:法定代表人|法人代表|代表人|负责人|(?:注册|联系|通讯|通信)?地址|住所地?|联系人|电话|联系电话|职务|证件类型)"
)

PAIRS = (
    ("甲方", "乙方"),
    ("供方", "需方"),
    ("出租", "承租"),
    ("采购", "供货"),
    ("出卖", "买受"),
    ("委托", "受托"),
)

CAPTIONS = {
    "phone": "联系电话",
    "email": "电子邮箱",
    "address": "送达地址",
    "contact": "联系人",
    "chat": "微信号",
    "fax": "传真号码",
}

CHANNEL = {
    "phone": r"电话|手机|短信|通话",
    "email": r"邮箱|邮件",
    "contact": r"联系人|收件人|联络人",
    "address": r"地址|寄送|快递|邮寄|信函",
    "chat": r"微信",
    "fax": r"传真",
}


def identity_rows(pp):
    """Use named party blocks in the opening declaration and check later references."""
    ids = sorted(pp)
    front = ids[:18]
    clean = {p: normalized(pp[p]) for p in ids}
    evidence = {}

    def take(p, caption, rule, owner, ref):
        evidence[p] = {
            "p": p,
            "field": caption,
            "rule": rule,
            "party": owner,
            "anchors": ref,
        }

    # Also handle mixed prose where the first ID and second party name share a paragraph.
    for p in front:
        s = clean[p]
        if len(s) > 125 or EXCLUDE.search(s):
            continue
        if ID_TERMINAL.search(s):
            m = ID_TERMINAL.search(s)
            if not m.start() or (HEAD.match(re.split("[:：]", s)[0]) and len(s[: m.start()]) < 60):
                prefix = "".join(clean.get(q, "") for q in range(p - 3, p + 1))
                role = ROLE.findall(prefix)
                if not role:
                    continue
                who = role[-1]
                if any(
                    DISCLOSED.search(t) and who in t and not re.search("甲方.+乙方|供方.+需方", t)
                    for q, t in clean.items()
                    if q != p
                ):
                    continue
                if any(
                    re.search(r"(?:证件|登记|信用代码).{0,8}(?:另附|见附件|详见)", t)
                    for t in clean.values()
                ):
                    continue
                if re.match(r"^[A-Za-z0-9-]{8,24}$", clean.get(p + 1, "")):
                    continue
                take(p, m[0][:-1], "empty_label", who, [p])
        if not s and p - 1 in front:
            prior = clean[p - 1]
            if (
                re.search(
                    r"甲方[:：].{2,45}统一社会信用代码[:：][A-Za-z0-9×]{7,24}乙方[:：].{2,40}$",
                    prior,
                )
                and prior.count("信用代码") == 1
                and not re.search(r"乙方.{0,14}信用代码", "".join(clean[q] for q in ids if q > p))
            ):
                take(p, "统一社会信用代码", "joined_header", "乙方", [p - 1])
    # Learn the role from the declaration itself, including trailing “简称甲方”.
    heads = []
    for p in front:
        s = clean[p]
        if (
            not 4 <= len(s) <= 105
            or EXCLUDE.search(s)
            or re.search("通知|签字|签章|盖章|送达|开票|经办人|账户|联系方式", s)
        ):
            continue
        a, sep, b = s.replace(":", "：").partition("：")
        typed = bool(signer.TYPE.match(clean.get(p + 1, "")))
        if not sep or not HEAD.match(a) or (not b and not typed):
            continue
        if re.search("甲方.+乙方|乙方.+甲方", s):
            continue
        name = re.split(r"[（(;；。，]|统一社会信用代码|身份证号", b.lstrip("："))[0]
        if (
            (not name and not typed)
            or len(name) > 50
            or re.search("双方|合同|签订|签署|如下|履行", name)
        ):
            continue
        heads.append((p, s, name))
    for (a, as_, an), (b, bs, bn) in pairwise(heads):
        if b - a > 12:
            continue
        if not any((x in as_ and y in bs) or (y in as_ and x in bs) for x, y in PAIRS):
            continue
        if any(EXCLUDE.search(clean[q]) for q in front if a - 2 <= q <= b + 2):
            continue
        for h, peer, name, s, ps in ((a, b, an, as_, bs), (b, a, bn, bs, as_)):
            p = h + 1
            if clean.get(p) != "" and not (
                clean.get(p + 1) == "" and signer.TYPE.match(clean.get(p, ""))
            ):
                continue
            if clean.get(p):
                p += 1
            off = p - h
            if ID_INLINE.search(s):
                continue
            who = (ROLE.findall(s) or [s.split("：")[0].split(":")[0]])[0]
            tag = (
                "统一社会信用代码"
                if ORG.search(name)
                else "身份证号码"
                if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", name)
                else "证件号码"
            )
            if off == 2:
                tag = "证件号码"
            near = ""
            for q in range(p + 1, min(p + 6, b) if h == a else p + 6):
                line = clean.get(q, "")
                if BODY.match(line):
                    break
                near += line
            if ID_INLINE.search(near) and not (
                tag == "统一社会信用代码" and re.match(r"法定代表人.*身份证号", near)
            ):
                continue
            other = clean.get(peer + off)
            match = ID_INLINE.search(ps) or ID_INLINE.match(other or "")
            # Paired blank immediately below both names or both credential types.
            # A common downstream field or a complete two-party declaration anchors the slot.
            if other == "" and not ID_INLINE.search(ps):
                if off == 2 and not signer.TYPE.match(clean.get(peer + 1, "")):
                    continue
                x, y = clean.get(a + off + 1, ""), clean.get(b + off + 1, "")
                u, v = ANCHOR.match(x), ANCHOR.match(y)
                if u and v and u.group() == v.group():
                    rule = "paired_inside"
                elif a + off + 1 == b and BODY.match(y):
                    rule = "paired_intro"
                else:
                    continue
            elif match and not re.search(r"签章|盖章|签字", clean.get(p + 1, "")):
                rule = "paired_mixed"
            else:
                continue
            if any(
                DISCLOSED.search(t)
                and (who in t or len(name) >= 4 and name in t)
                and not re.search("甲方.+乙方|供方.+需方", t)
                for q, t in clean.items()
                if q != peer and q != peer + off
            ):
                continue
            if any(
                re.search(r"(?:证件|登记|信用代码|主体信息).{0,6}(?:另附|见附件|详见)", t)
                for t in clean.values()
            ):
                continue
            take(p, tag, rule, who, [a, b])
    return evidence


def notices(pp):
    """Align corresponding notice columns, then check joint erasures against the notice wording."""
    evidence = {}

    def take(p, field, who, rule, anchors):
        evidence[p] = {
            "p": p,
            "party": who,
            "field": field,
            "rule": rule,
            "anchors": anchors,
        }

    clean = {p: normalized(s) for p, s in pp.items()}
    hs = [(p, header(s)) for p, s in sorted(pp.items()) if header(s)]
    for (a, x), (b, y) in pairwise(hs):
        if {x, y} not in OPPOSITE or not 2 <= b - a <= 9:
            continue
        lead = "".join(clean.get(i, "") for i in range(a - 3, a + 1))
        if not re.search("送达|联系[人方信]|通知|收件", lead) or EXCLUDE.search(lead):
            continue

        def table(h):
            if re.match("名称[：:]", clean.get(h + 1, "")):
                return [(h + 1, ("unit",)), *columns(pp, h + 1)]
            return columns(pp, h)

        left, right = table(a), table(b)
        if not left or not right or left[-1][0] != b - 1:
            continue
        ctx = "".join(clean.get(i, "") for i in range(a - 3, b + len(right) + 8))
        if any(
            re.search(
                r"(?:上述|双方|甲方|乙方|通知|送达).{0,12}(?:联系方式|联系人|电话|邮箱|地址).{0,8}(?:另附|详见附件|见附件|另行指定|以.{1,12}为准|[:：为](?:[+\d][\dXx*＊-]{6,}|[\w._-]+@))",
                s,
            )
            for q, s in clean.items()
            if q < a - 3 or q > b + len(right)
        ):
            continue
        if EXCLUDE.search(ctx) or re.search(
            "签名|签字|盖章", "".join(clean.get(i, "") for i in range(a, b + 1))
        ):
            continue
        if len(right) != len(left):
            continue
        if any(u and v and u != v for (_, u), (_, v) in zip(left, right)):
            continue
        for own, peer, who in ((left, right, x), (right, left, y)):
            exists = {k for _, labels in own for k in labels}
            for (p, u), (q, v) in zip(own, peer):
                if u or len(v) != 1 or v[0] not in CAPTIONS or v[0] in exists:
                    continue
                if any(s and s == t for (_, s), (_, t) in zip(own, peer)) or re.search(
                    CHANNEL[v[0]], ctx
                ):
                    take(
                        p,
                        pp[q].split("：")[0].split(":")[0].strip(),
                        who,
                        "notice_peer",
                        [a, b, q],
                    )
        # When both sides omit the same rows, the remainder must account for every slot.
        for rows, who in ((left, x), (right, y)):
            fields = [k for _, labels in rows for k in labels]
            blanks = [p for p, s in rows if not s and p not in evidence]
            if not blanks:
                continue
            plans = []
            if (
                fields == ["address"]
                and len(blanks) == 2
                and blanks[-1] < rows[-1][0]
                and re.search("电话|短信|通话", ctx)
            ):
                plans = ["contact", "phone"]
            elif (
                fields[-2:] == ["fax", "address"]
                and len(blanks) == 2
                and re.search("联系人", ctx)
                and re.search(CHANNEL["phone"], ctx)
            ):
                plans = ["contact", "phone"]
            elif (
                fields[:1] == ["email"]
                and "fax" in fields
                and re.search("联系人.{0,4}联系电话", ctx)
            ):
                if len(blanks) == 1 and blanks[0] == rows[0][0]:
                    plans = ["contact_phone"]
                if (
                    len(blanks) == 2
                    and "address" not in fields
                    and re.search(CHANNEL["address"], ctx)
                ):
                    plans = ["contact_phone", "address"]
            for p, k in zip(blanks, plans):
                take(p, CAPTIONS.get(k, "联系人及联系电话"), who, "notice_joint", [a, b])
    # Compact templates with role and first label on the same line.
    for p, s in clean.items():
        if not s or EXCLUDE.search(s):
            continue
        if re.fullmatch(r"[0-9、.．]*甲方指定联系人[:：].{1,30}", s) and re.fullmatch(
            "乙方指定联系人[:：].{1,30}", clean.get(p + 3, "")
        ):
            ctx = "".join(clean.get(i, "") for i in range(p - 2, p + 8))
            if (
                EXCLUDE.search(ctx)
                or not re.search("电话", ctx)
                or not re.search("上述联系地址", ctx)
            ):
                continue
            if all(clean.get(p + i) == "" for i in (1, 2, 4, 5)):
                for i, who in ((p, "甲方"), (p + 3, "乙方")):
                    take(i + 1, "联系电话", who, "notice_compact", [p, p + 3])
                    take(i + 2, "联系地址", who, "notice_compact", [p, p + 3])
        if (
            re.match("甲方送达地址[:：].+", s)
            and shape(pp.get(p + 1, "")) == ("contact",)
            and re.fullmatch("乙方[:：]", clean.get(p + 2, ""))
        ):
            if (
                clean.get(p + 3) == clean.get(p + 4) == ""
                and "联系" in clean.get(p + 5, "")
                and not EXCLUDE.search(clean[p + 5])
            ):
                take(p + 3, "送达地址", "乙方", "notice_compact", [p, p + 1, p + 2])
                take(p + 4, "收件人", "乙方", "notice_compact", [p, p + 1, p + 2])
    return evidence


def proposals(pp):
    if not pp:
        return {}
    out = {**identity_rows(pp), **notices(pp)}
    clean = {p: normalized(s) for p, s in pp.items()}
    for p, s in clean.items():
        if (
            re.search(r"银行账[户号]信息(?:情况)?如下[：:]$", s)
            and not EXCLUDE.search(s)
            and re.fullmatch("公司全称[:：].{2,55}", clean.get(p + 1, ""))
        ):
            if not (
                BODY.match(clean.get(p + 4, ""))
                or re.match(r"[二三四五六七八九十]+、", clean.get(p + 4, ""))
            ):
                continue
            if (
                clean.get(p + 2) != ""
                or clean.get(p + 3) != ""
                or re.search("开户|账号|详见|另行|同上", clean.get(p + 4, ""))
            ):
                continue
            if any("开户行" in t or "开户银行" in t for t in clean.values()):
                continue
            for q, field in [(p + 2, "开户银行"), (p + 3, "银行账号")]:
                out[q] = {
                    "p": q,
                    "party": (ROLE.findall(s) or ["收款方"])[-1],
                    "field": field,
                    "rule": "bank_company",
                    "anchors": [p, p + 1],
                }
        if (
            s in ("联系电话：", "联系电话:")
            and p - min(pp) < 16
            and re.search("法定代表人", clean.get(p - 1, ""))
        ):
            scope = "".join(clean.get(q, "") for q in range(p - 4, p))
            who = ROLE.findall(scope)
            if who and not any(
                re.search(r"(?:电话|手机)[为:：]?[+\d]", t) and who[-1] in t
                for s1 in clean.values()
                for t in re.split("[。；;]", s1)
            ):
                out[p] = {
                    "p": p,
                    "party": who[-1],
                    "field": "联系电话",
                    "rule": "empty_label",
                    "anchors": [p - 1],
                }
        if re.search("指定银行账户信息如下[:：]户名[:：]?.{2,42}公司。?$", s) and not any(
            re.search("开户[银行]|账号[:：]|以.{0,15}指定账户为准", t) for t in clean.values()
        ):
            out[p] = {
                "p": p,
                "party": (ROLE.findall(s) or ["收款方"])[-1],
                "field": "开户行及账号",
                "rule": "inline_holder",
                "anchors": [p],
            }
        if (
            re.search("户名[:：].{2,50}(?:银行)?账号[:：][A-Za-z0-9×-]{7,28}", s)
            and re.search("收款(?:信息|账户)", clean.get(p - 1, "") + s)
            and not EXCLUDE.search(s)
            and not any(re.search("开户[银行]|银行名称|见附件", t) for t in clean.values())
        ):
            out[p] = {
                "p": p,
                "party": (ROLE.findall(s[: s.find("户名")]) or ["收款方"])[-1],
                "field": "开户行",
                "rule": "inline_account",
                "anchors": [p],
            }
    return out
