from __future__ import annotations

import re
from collections import defaultdict

from cail_review.checks import signer_rows
from cail_review.checks.delivery_columns import LABELS, normalized, shape
from cail_review.checks.delivery_proposals import proposals
from cail_review.checks.delivery_review import normalized_headers, replaced_contact

LIMIT = {
    "phone": "电话",
    "email": "电子邮箱",
    "chat": "微信",
    "fax": "传真",
    "address": "邮寄地址",
}

ID_KINDS = (
    "统一社会信用代码",
    "社会信用统一代码",
    "纳税人识别号",
    "营业执照注册号",
    "身份证号码",
    "身份证号",
    "证件号码",
)

WILDCARD = re.compile(r"(?:【[^】]{0,45}】|_{2,}|待填写|待补充|[（(]待填[）)])")

CAP = re.compile(r"^\s*(?:[*>#-]\s*)*(?:[甲乙]方)?\s*([^:：\n【】]{1,23})([：:])")

TOKEN = re.compile(r"(?P<cap>[\u4e00-\u9fff -]{1,18})[：:]\s*(?P<blank>【[^】]{0,40}】|_{2,})")

CHANGED = re.compile(
    r"曾用|原有|旧证|作废|废止|失效|停用|停止使用|注销|旧址|取消|改为|改用|变更为|变更后|更正为|不再使用"
)

EXAMPLE = re.compile(
    r"历史|代理.{0,3}(?:商|公司|机构)|例如|示例|假设|可选|备用|仅供|仅用于|不作为|不适用|不用于|不得作为"
)

ID_NAME = re.compile(r"证件|身份证|信用代码|税[人号]|营业执照|登记号")


def withdrawn(pp, owners, fields):
    return any(
        CHANGED.search(s)
        and fields.search(s)
        and (
            any(owner in s for owner in owners)
            or re.search(r"双方|上述|前述|该(?:号码|邮箱|地址|账户|证件)", s)
        )
        for s in pp.values()
    )


def caption(s):
    m = CAP.match(s)
    if not m:
        return ""
    text = m[1].strip()
    return text + m[2] if normalized(text).lower() in LABELS else ""


def identifier(pp, r):
    # Verify the signer's individual field and registration type before copying.
    label = r["field_label"].strip()
    if label not in ID_KINDS:
        return "", None
    if withdrawn(pp, signer_rows.PARTY.findall(r["party"]), ID_NAME):
        return "", None
    vals = set()
    for q, s in pp.items():
        if EXAMPLE.search(s) or CHANGED.search(s):
            continue
        for m in re.finditer(
            re.escape(label) + r"\s*[：:为]\s*([a-zA-Z0-9][-a-zA-Z0-9*＊×]{7,23})(?![a-zA-Z0-9])",
            s,
        ):
            v = {**r, "second": {"source": q, "quote": m[0], "value": m[1]}}
            if signer_rows.permitted_value(v, pp):
                vals.add((m[1], q))
    return next(iter(sorted(vals))) if len({a for a, b in vals}) == 1 else ("", None)


def destination(pp, who, k, p):
    labels = {
        "phone": r"(?:联系|收件)?(?:手机|电话)(?:号码|号)?",
        "email": r"(?:电子邮(?:箱|件)|邮箱)",
        "chat": r"微信号?",
        "address": r"(?:邮寄|通讯|寄送|联系)?地址",
        "fax": r"传真(?:号码)?",
    }
    value = {
        "email": r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
        "phone": r"[+\d][\d() -]{5,18}\d",
        "fax": r"[\d][\d -]{5,18}\d",
        "chat": r"[A-Za-z0-9_-]{6,32}",
        "address": r"[^，。；;【】\n]{5,75}",
    }
    if withdrawn(pp, [who], re.compile(labels[k])):
        return "", None
    pat = re.compile(
        re.escape(who)
        + r"(?:的)?(?:指定的?|专用|确认的)?(?:通知|送达|收件)(?:的|专用)?"
        + labels[k]
        + r"(?:为|是|[：:])\s*("
        + value[k]
        + r")"
    )
    vals = set()
    for q, s in pp.items():
        if q == p or abs(q - p) > 24 or EXAMPLE.search(s) or CHANGED.search(s):
            continue
        for sentence in re.split(r"[；;。\n]", s):
            if re.search(
                r"曾用|原有|原通知|已废止|不得|失效|停用|旧址|历史|代理.{0,3}(?:公司|机构)|例如|示例|可选|备用|不作为|取消|改为|变更为|不再",
                sentence,
            ):
                continue
            for m in pat.finditer(sentence):
                v = m[1].strip()
                if not WILDCARD.search(v) and not re.search(
                    r"以.{0,12}为准|另行|如下|待确认|附件", v
                ):
                    vals.add((v, q))
    if len({v for v, q in vals}) == 1:
        return next(iter(sorted(vals)))
    return "", None


def local_slots(pp, cur, h, end):
    # Only generated empty field lines, aligned to the current role block.
    out = []
    for p in range(h, end + 1):
        if not pp.get(p, "").strip() or pp[p] == cur[p]:
            continue
        for line in cur[p].splitlines():
            m = TOKEN.fullmatch(line.strip())
            if m:
                key = LABELS.get(normalized(m["cap"]).lower())
                if key in LIMIT and line.strip() not in pp[p]:
                    out.append((key, line.strip(), p))
    return out


def candidates(pp, cur, missing):
    found = {}
    for r in signer_rows.propose(pp):
        p = r["p"]
        lbl = r["field_label"].strip()
        if lbl not in ID_KINDS or cur[p].strip():
            continue
        # Existing localization or matched, typed signing blocks (skip an ID already present inline).
        if p not in missing and not r["paired_anchors"] and not r["own_type"]:
            continue
        val, src = identifier(pp, r)
        found[p] = {
            "p": p,
            "caption": lbl + "：",
            "value": val,
            "source": src,
            "peer": r["peer_pid"],
            "family": "id",
            "seen": p in missing,
        }
    norm = normalized_headers(pp)
    for r in proposals(norm):
        h = r["hypothesis"]
        if h["type"] != "相邻双方栏":
            continue
        start = r["start"]
        ps = r["pids"]
        who = r["party"]
        nick = local_slots(pp, cur, start, max(ps))
        for p, q in zip(ps, h["evidence"], strict=True):
            kinds = shape(pp[q])
            cap = caption(pp[q])
            if len(kinds) != 1 or kinds[0] not in LIMIT or not cap or cur[p].strip():
                continue
            k = kinds[0]
            slot = [n for n in nick if n[0] == k]
            if p not in missing and len(slot) != 1:
                continue
            if replaced_contact(pp, who, LIMIT[k]):
                continue
            val, src = destination(pp, who, k, p)
            found[p] = {
                "p": p,
                "caption": cap,
                "value": val,
                "source": src,
                "peer": q,
                "family": "contact",
                "seen": p in missing,
                "relocate": slot[0][1:] if len(slot) == 1 else None,
            }
    return list(found.values())


def apply(pp, cur, missing, placeholder="____"):
    rows = candidates(pp, cur, missing)
    wanted = {}
    add = set()
    remove = defaultdict(set)
    for r in rows:
        p = r["p"]
        wanted[p] = r["caption"] + (r["value"] or placeholder)
        if p not in missing:
            add.add(p)
        if r.get("relocate"):
            line, q = r["relocate"]
            if cur[q].splitlines().count(line) == 1 and line not in pp[q]:
                remove[q].add(line)
    for q, lines in remove.items():
        before = cur[q]
        clean = "".join(
            s for s in before.splitlines(keepends=True) if s.rstrip("\r\n") not in lines
        ).rstrip("\r\n")
        if clean.strip() and clean != before:
            wanted[q] = clean
    return add, wanted, rows
