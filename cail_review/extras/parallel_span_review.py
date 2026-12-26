from __future__ import annotations

from cail_review.model import cached

CHOOSE = """合同资料中的目标段可能完好，也可能在两段重复的履约约定中丢失了一小段文字。根据全文鉴别备选插入。只有在原段本身确有实质缺失、另一原段对本段的同一主体/事项/适用阶段和数值或范围提供直接依据、补后用语自然且不引入新条件时才选。两项责任、两个分期或两个主体各自独立，模板字句相同也不足以确定费率或日期相同。有效且通顺的条文不必把别处的限定搬进来。已给出的方案可能全部错误。对简写、参照相近条款、可自愿采用的措辞一律跳过。请给唯一最小修复或放弃。输出 JSON {"id":方案序号整数或null,"source_pid":证据段号或null,"source_quote":"包含补文的证据段连续原文","why":"说明如何从合同内确定两段属于同一事项、为何目标段确实缺失"}。"""

FREE = """不改写合同风格。目标段可能在履行对象、主体、范围、日期、金额或其他约定中遗漏了几个字。合同中也可能有相似但规定不同事项的条款。请逐句寻找已经在其他段直接写明、且确属目标段同一约定的原文。一项实质性遗漏可由其他原段逐字补回时，给出最多三种独立缺失处的原位修补。原段完整、没有可直接照录的依据、仅仅能建议某数值、来源只是另一个违约场景或另一方条款时，返回空数组。输出 JSON {"fixes":[{"old":"目标段逐字连续原文，包含前后文","new":"只在old中插入几个字或替掉占位符","value":"所补字词，须为来源原段的连续片段","pid":证据段号,"quote":"能支持这一修补的来源段连续原文"}]}。"""


def project(raw, h, draft):
    if not draft:
        return None
    a, b = h["start"], h["end"]
    if raw[a:b] != h["prior"]:
        raise ValueError("Original offsets disagree")
    if raw == draft:
        return raw[:a] + h["span"] + raw[b:]
    # A unique, unchanged neighborhood proves the old draft still exposes the same slot.
    for n in (16, 10, 7):
        left = max(0, a - n)
        right = min(len(raw), b + n)
        anchor = raw[left:right]
        if raw.count(anchor) == draft.count(anchor) == 1:
            k = draft.index(anchor) + a - left
            return draft[:k] + h["span"] + draft[k + b - a :]
    return None


def free_agrees(fixes, pp, p, h):
    original = pp[p]
    want = project(original, h, original)
    for x in fixes:
        if not isinstance(x, dict):
            continue
        old = x.get("old")
        new = x.get("new")
        v = x.get("value")
        q = x.get("quote")
        k = x.get("pid")
        if not all(isinstance(t, str) and t.strip() for t in (old, new, v, q)):
            continue
        if (
            type(k) is int
            and k != p
            and k in pp
            and v in q
            and q in pp[k]
            and original.count(old) == 1
            and original.replace(old, new, 1) == want
        ):
            return True
    return False


def run_one(pp, p, cands, folder):
    if not cands:
        return {"candidates": 0}
    raw = pp[p]
    items = [
        {
            "id": i,
            "改后目标段": project(raw, h, raw),
            "来源段": h["source_pid"],
            "引用": h["evidence"],
        }
        for i, h in enumerate(cands, 1)
    ]
    obj = {"合同": list(pp.items()), "目标段": p}
    reply = cached(CHOOSE, {**obj, "候选": items}, folder)
    k = reply.get("id")
    if type(k) is not int or not 1 <= k <= len(cands):
        return {"candidates": len(cands), "judge": reply}
    h = cands[k - 1]
    src = reply.get("source_pid")
    q = reply.get("source_quote")
    if src != h["source_pid"] or not isinstance(q, str) or q not in pp[src] or h["span"] not in q:
        return {"candidates": len(cands), "judge": reply}
    fixes = cached(FREE, obj, folder).get("fixes", [])
    return {
        "candidates": len(cands),
        "judge": reply,
        "hit": h,
        "free": fixes,
        "agreement": isinstance(fixes, list) and free_agrees(fixes, pp, p, h),
    }
