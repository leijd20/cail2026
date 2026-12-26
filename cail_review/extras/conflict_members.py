from __future__ import annotations

import re

from cail_review.rules.rematch import apply_conflicts, indices
from cail_review.rules.repeated_terms import SIGN, compact, lease

EXCLUDE = re.compile(
    r"另有约定|另行约定|为准|例外|除外|除非|不适用|优先适用|特殊约定|补充协议另|以本条|不得据此|原合同|曾用|更名|转让合同|受托签署|代理签章|委托签章|旧章|示例|样本|不同标段|分项目|以往|签约主体变更"
)

LATE = re.compile(
    r"(?P<payer>[甲乙]方)逾期付款责任[:：](?P=payer)未按约定时间支付租金的[，,]"
    r"(?P<penalty>每逾期一日[，,]应按应付未付金额的[0-9.]+[%％]向(?P<creditor>[甲乙]方)支付违约金)[。；;]"
    r"逾期超过(?P<days>[1-9]\d{0,2})(?P<unit>日|天)(?:的)?[，,](?P=creditor)(?P<right>有权|无权)解除(?:本)?合同[。；;]"
)

CAUSE = re.compile(
    r"(?:出现|有)下列情形之一的[，,]守约方有权(?:单方)?(?:以书面形式|书面通知对方)?解除(?:本)?合同"
    r"[^：:。]{0,100}[:：](?P<terms>.{1,1000})$"
)

ITEM = re.compile(
    r"[（(][一二三四五六七八九十\d]+[）)](?P<payer>[甲乙]方)逾期付款超过(?P<days>[1-9]\d{0,2})(?P<unit>日|天)[；;。]"
)


def payment(source, draft):
    def match(doc):
        obligations = [(p, m) for p, s in doc.items() for m in LATE.finditer(s)]
        rights = [
            (q, v)
            for q, s in doc.items()
            for m in CAUSE.finditer(s)
            for v in ITEM.finditer(m["terms"])
        ]
        if len(obligations) != 1 or len(rights) != 1:
            return
        [(p, m)], [(q, v)] = obligations, rights
        if (
            p == q
            or m["payer"] == m["creditor"]
            or any(m[k] != v[k] for k in ("days", "payer", "unit"))
        ):
            return
        if any(
            EXCLUDE.search(doc[k])
            or re.search(
                "工作日|合理期限|另行催告|仅适用|催告后|宽限|不可抗力期间除外|不含|租金以外|无权解除.{0,8}但",
                doc[k],
            )
            for k in (p, q)
        ):
            return
        if any(
            re.search(
                "另行约定解除|解除权.{0,10}(?:优先|除外|为准|不适用)|付款逾期.{0,12}另|其他合同|不同项目|另一个合同|仅供参考",
                s,
            )
            for s in doc.values()
        ):
            return
        return p, q, m

    a, b = match(source), match(draft)
    if not a or not b or a[:2] != b[:2]:
        return
    p, q, m = a
    if m["right"] != "无权" or b[2]["right"] != "有权":
        return
    if m[0].replace("无权", "有权") != b[2][0] or source[q] != draft[q]:
        return
    yield (p, q)


def signature(source, draft):
    # Use exactly the earlier lease checks, evaluated on the unmodified source.
    for group, changes in lease(source, source):
        a, b, r = group
        if set(changes) != {r} or not SIGN.fullmatch(source[r]) or draft[r] != changes[r]:
            continue
        if any(source[p] != draft[p] for p in (a, b)):
            continue
        if any(
            re.search(
                "代理签收|委托签收|代为签收|签收单位|签章代理|代理签章|更名|独立签|曾用名|历史签|旧合同|另一个合同|样本|示例|仅供参考|分公司|转租人|代签|代理签署|第三方收款|代收租金|授权收款|受托收款|代收款",
                s,
            )
            for group_doc in (source, draft)
            for s in group_doc.values()
        ):
            continue
        if any("签收" in doc.get(r + i, "") for doc in (source, draft) for i in (-1, 1)):
            continue
        check = {**draft, r: source[r]}
        if list(lease(check, check)) != [(group, changes)]:
            continue
        yield group


def review(cid, pp, result, *, audit=None):
    tags, rev = indices(result["localization"], result["revision"])
    raw = {p: compact(t) for p, t in pp.items()}
    cur = {p: compact(rev.get((cid, p), {}).get("correct_answer") or s) for p, s in pp.items()}
    links = []
    for decide in (payment, signature):
        for group in decide(raw, cur):
            missing = [p for p in group if "inconsistency" not in tags.get((cid, p), set())]
            if not missing:
                continue
            links.append(group)
            if audit is not None:
                audit[decide.__name__] = {"group": list(group), "added": missing}
    if not links:
        return result
    revised = apply_conflicts(cid, pp, result, links, {})
    keep = []
    for row in revised["localization"]:
        # Retain multi-fact groups, replace an incomplete subset of the verified group.
        if row["error_type"] == "inconsistency":
            ids = {p for a, b in row["location"] for p in range(a, b + 1)}
            if len(ids) > 1 and any(ids < set(g) and g[-1] in ids for g in links):
                continue
        keep.append(row)
    return {**result, **revised, "localization": keep}
