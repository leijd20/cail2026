from __future__ import annotations

import re

EXCEPTION = re.compile(
    r"变更协议|以(?:本条|签章|签字|签署|落款|附件|最后|最新|补充协议|本款).{0,14}为准|另行约定|另有约定|特别约定优先|替代原|更名为|权利义务转让|合同主体变更|变更为|调整为"
)

COMPANY = r"[\u4e00-\u9fffA-Za-z0-9（）()]{2,32}?有限公司"

OPEN = re.compile(r"([甲乙])方[:：](" + COMPANY + r")$")

SIGN = re.compile(r"^出租[人方][:：](" + COMPANY + r")承租[人方][:：](" + COMPANY + r")$")


def compact(s):
    return re.sub(r"\s+", "", s)


def lease(source, draft):
    ordered = sorted(source)
    opening = [(p, m[1], m[2]) for p in ordered[:8] if (m := OPEN.search(source[p]))]
    end = [(p, m[1], m[2]) for p in ordered if (m := SIGN.fullmatch(source[p]))]
    if len(opening) != 2 or len(end) != 1:
        return
    (p, a, lender), (q, b, tenant) = opening
    r, left, right = end[0]
    if (a, b) != ("甲", "乙") or lender == tenant or (left, right) != (tenant, lender) or r <= q:
        return
    # Require narrative and operative clauses to agree about direction.
    direction = re.compile(r"甲方(?:将|出租).{0,28}出租给乙方|甲方出租给乙方")
    if sum(bool(direction.search(t)) for t in source.values()) < 2:
        return
    if any(
        EXCEPTION.search(t)
        or re.search(
            r"乙方.{0,16}出租给甲方|甲方[为系（(]承租|乙方[为系（(]出租|转租人|共同承租|联合体|出租方变更",
            t,
        )
        for t in (*source.values(), *(compact(draft[i]) for i in (p, q, r)))
    ):
        return
    # The payee block is a separate affirmative source for the named lessor.
    extra = [x for x, t in source.items() if x not in (p, q, r) and (lender in t or tenant in t)]
    if len(extra) != 1:
        return
    holder = extra[0]
    if not re.fullmatch(r"(?:账户名称|户名)[:：]" + re.escape(lender), source[holder]):
        return
    if compact(draft[holder]) != source[holder]:
        return
    headers = [
        x
        for x in ordered
        if 0 < holder - x <= 3
        and re.fullmatch(r"甲方(?:收款信息|收款账户)(?:如下)?[:：]?", source[x])
    ]
    if len(headers) != 1 or compact(draft[headers[0]]) != source[headers[0]]:
        return
    if any("乙方" in source[x] or "代收" in source[x] for x in ordered if headers[0] < x < holder):
        return
    if any(re.search(r"委托收款|委托代收|代收租金|第三方收款", s) for s in source.values()):
        return
    if not SIGN.fullmatch(compact(draft[r])):
        return
    edits = {}
    for x, name, alt in ((p, lender, tenant), (q, tenant, lender)):
        t = draft[x]
        if t.count(name) + t.count(alt) != 1 or not compact(t).endswith((name, alt)):
            return
        if alt in t:
            edits[x] = t.replace(alt, name)
    if compact(draft[r]) == source[r]:
        t = draft[r]
        if t.count(left) != 1 or t.count(right) != 1:
            return
        i, j = t.index(left), t.index(right)
        edits[r] = t[:i] + right + t[i + len(left) : j] + left + t[j + len(right) :]
    elif SIGN.fullmatch(compact(draft[r])).groups() != (lender, tenant):
        return
    if edits:
        yield (p, q, r), edits
