from __future__ import annotations

import re

from cail_review.checks import form_gaps
from cail_review.checks import rematch_bank_rows as bank
from cail_review.checks.delivery_columns import normalized

IDENTITY = re.compile(r"(?:统一社会信用代码|(?:居民)?身份证号(?:码)?|证件号码|营业执照注册号)")

CAPTION_ONLY = re.compile(r"([\u4e00-\u9fff]{2,15})[：:](?:_{2,}|【[^】]{0,16}】)")

BANK_FIELD = r"(?:开户\s*银?\s*行|(?:银行)?[账帐]\s*号)"

PLACEHOLDER = r"(?:_{2,}|【(?:[甲乙]方)?(?:请填写|待填写|开户银行|开户行|银行账号|账号)?】)"

EMPTY_PAIR = re.compile(
    r"(?P<block>(?:\s*(?:户名[：:](?P<name>[^；;。，\n]{1,60})[;；])?)"
    + BANK_FIELD
    + r"[：:]\s*"
    + PLACEHOLDER
    + r"[；;\n]\s*"
    + BANK_FIELD
    + r"[：:]\s*"
    + PLACEHOLDER
    + r"[。；;]?\s*)$"
)


def mechanism(field):
    if IDENTITY.fullmatch(field):
        evidence = (
            "登记证照"
            if field in {"统一社会信用代码", "营业执照注册号"}
            else "有效身份证件"
            if "身份证" in field
            else "有效证件"
        )
        return "以签约时核验的" + evidence + "为准"
    if field in ("开户行", "开户银行", "银行账号", "账号", "账 号"):
        return "由收款方在首次付款前书面确认"
    if field in set(form_gaps.CAPTIONS.values()) | {
        "联系人及联系电话",
        "联系地址",
        "收件人",
        "手机",
        "电话",
        "文书送达地址",
        "邮箱",
        "手机号码",
        "邮寄地址",
    }:
        return "由本方在签约时书面指定"
    return None


def unambiguous_transfer(pp, g):
    """A complete 3-row account frame with exactly two missing rows and no alternative."""
    block = range(g.header, g.header + 4)
    heading = normalized(pp[g.header])
    if not re.search(r"(?:收款(?:银行)?(?:账户|账号|信息)|收款$)", heading):
        return False
    if re.search(r"可选|选择|备用|示例|作废|保证金专用|无需|不适用|任选|选填|备选", heading):
        return False
    if not any(
        bank.kind(pp[p]) == "holder" and re.search("[：:].{2,}", normalized(pp[p])) for p in block
    ):
        return False
    for q, s in pp.items():
        if q in block:
            continue
        t = normalized(s)
        if re.search(
            r"(?:[账帐]户|收款|款项).{0,24}(?:另行|另附|附件|另见|另有|书面指定|书面确认|书面通知|详见|以下第.{1,3}种)",
            t,
        ):
            return False
        if re.search(r"开户[银行]|(?:银行)?[账帐]号[：:为]", t):
            if re.search(
                r"收款资料|汇入|收款单位|指定账户|货款|唯一.{0,8}账户|结算专户|均指|上述账户",
                t,
            ):
                return False
            before = "".join(normalized(pp.get(i, "")) for i in range(q - 5, q + 1))
            if not re.search("开票信息|发票资料|开票资料|纳税人识别号", before):
                return False
    return True


def account_groups(pp, missing, rows):
    groups = []
    for g in bank.gaps(pp):
        if (
            len(g.blank) != 2
            or (set(g.blank) - missing and not unambiguous_transfer(pp, g))
            or bank.already_designated(pp, g)
        ):
            continue
        groups.append((g.header, g.blank))
    for h, s in pp.items():
        if rows.get(h + 2, {}).get("rule") == "bank_company":
            groups.append((h, (h + 2, h + 3)))
        elif (
            re.search(r"通过银行转账.{0,16}支付款项[:：]$", normalized(s))
            and bank.kind(pp.get(h + 1, "")) == "holder"
            and {h + 2, h + 3} <= missing
            and all(p in pp and not pp[p].strip() for p in (h + 2, h + 3))
        ):
            groups.append((h, (h + 2, h + 3)))
    return groups


def plan(pp, draft, missing):
    """Return additional locations and effective revisions. Never infer specific account or contact values."""
    rows = form_gaps.proposals(pp)
    additions = set(rows) - missing
    changes = {}
    # Use the existing caption when already reconstructed. An actual value always wins.
    for p in sorted(missing | set(rows)):
        raw = pp[p]
        record = rows.get(p, {})
        field = record.get("field", "")
        current = draft.get(p, raw)
        if not raw.strip():
            if current.strip():
                m = CAPTION_ONLY.fullmatch(current.strip())
                if not m or not (field or IDENTITY.fullmatch(m[1])):
                    continue
                field = m[1]
            value = mechanism(field)
            if value:
                changes[p] = field + "：" + value
        elif record.get("rule") == "empty_label" and current == raw:
            value = mechanism(field)
            if value:
                changes[p] = raw.rstrip() + value
    for h, blanks in account_groups(pp, missing, rows):
        if any(draft.get(p, pp[p]).strip() for p in blanks):
            continue
        header = draft.get(h, pp[h])
        tail = EMPTY_PAIR.search(header)
        if tail:
            if not header[: tail.start()].rstrip().endswith(("：", ":")):
                continue
            if tail["name"] and not any(
                normalized(tail["name"]) in normalized(draft.get(p, pp[p]))
                for p in range(h + 1, h + 4)
                if p in pp and p not in blanks
            ):
                continue
            core = header[: tail.start()]
            if normalized(core) == normalized(pp[h]):
                core = pp[h]
            if normalized(EMPTY_PAIR.sub("", pp[h])) != normalized(pp[h]):
                continue
            changes[h] = core
        elif re.search(
            r"(?:开户行|开户银行|(?:银行)?[账帐]号)[：:]|书面确认|见附件|另行指定",
            normalized(header),
        ) and normalized(header) != normalized(pp[h]):
            continue
        for p, field in zip(blanks, ("开户行", "账号"), strict=True):
            if p not in missing:
                additions.add(p)
                rows.setdefault(
                    p,
                    {
                        "p": p,
                        "party": "收款方",
                        "field": field,
                        "rule": "bank_frame",
                        "anchors": [h],
                    },
                )
            changes[p] = field + "：" + mechanism(field)
    return (
        additions,
        {p: s for p, s in changes.items() if s != draft.get(p, pp[p])},
        rows,
    )
