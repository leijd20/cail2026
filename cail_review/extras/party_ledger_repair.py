from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher

from cail_review.extras.party_ledger import tight
from cail_review.model import cached

ORIGINAL_CHECK = """做事实比对，不提出修订。下面的原始合同把所列段落中的名称分别用于什么主体或用途？确定这些段落中哪些在表述同一现行签约方的名称或该方明确的自有账户户名。若同一名称字段原文有不同写法，判为“同一主体名称冲突”。已经生效的更名、第三方收款授权、独立的业务、不同当事人、历史名称、转授权等有原文依据时判为“可共存”；单纯假设这些情形或只有未来变更流程不足以解释冲突。如果存在明确规定哪个名称有效的优先约定，填写原文名称；单纯出现次数、位于抬头或签章不代表有优先约定。输出 JSON {"关系":"同一主体名称冲突|可共存|不明","冲突段号":[对应全部段号整数],"明确规定的优先名称":null,"why":"给出比对依据"}。"""

FINAL_CHECK = """你是合同字段抽取员。阅读现行完整合同，以给定的一方为查询主体。逐处列出这方在现行文件中的所有企业全称，包括抬头、附件、签章、通知和该方自有收款户名。只抄实际出现的原文值和段号；如果没有签章或有空栏，不需要补写。不同公司的独立委托代收或另一方的名称排除。若查到同一全称被明确用作另一签约方自己的名称，请列出对方的段号和原文全称。若有效约定与该方所用名称之间仍有冲突，请摘录该约束的原句。返回 JSON {"本方现行名称":[[段号,"名称原文"]],"本方名称被另一方使用":[[段号,"名称原文"]],"违反的有效约束":[[段号,"原文短句"]],"why":"简述依据"}。"""


def occurrences(text, values):
    """Longest literal wins. A value must occupy a complete occurrence in the source."""
    offsets = [i for i, ch in enumerate(text) if not ch.isspace()]
    flat = "".join(text[i] for i in offsets)
    pattern = "|".join(re.escape(v) for v in sorted(values, key=lambda v: (-len(v), v)))
    return [
        (offsets[m.start()], offsets[m.end() - 1] + 1, m.group())
        for m in re.finditer(pattern, flat)
    ]


def mask(text, spans):
    chunks, markers, start = [], {}, 0
    # Tuple tokens preserve the position of identical entities within one paragraph.
    for a, b, value in spans:
        chunks.extend(tight(text[start:a]))
        markers[len(chunks)] = (a, b, value)
        chunks.append("<ENTITY>")
        start = b
    chunks.extend(tight(text[start:]))
    return chunks, markers


def match_fields(original, current, values):
    before = occurrences(original, values)
    after = occurrences(current, values)
    if len(before) != len(after):
        return None
    left, lm = mask(original, before)
    right, rm = mask(current, after)
    align = {}
    for i, j, n in SequenceMatcher(None, left, right, autojunk=False).get_matching_blocks():
        for q in lm:
            if i <= q < i + n and j + q - i in rm:
                a, b, _ = lm[q]
                align[a, b] = rm[j + q - i]
    return align if len(align) == len(before) else None


def conflict_rows(group):
    members = group["first"].get("members")
    if (
        group["field"] != "名称"
        or group["first"].get("status") != "矛盾"
        or not isinstance(members, list)
    ):
        return []
    valid = {v for v in members if type(v) is int}
    return [row for i, row in enumerate(group["rows"]) if i in valid]


def proposal(group, pp, draft):
    rows = conflict_rows(group)
    values = {tight(r["value"]) for r in rows}
    if len(values) < 2 or len({r["pid"] for r in rows}) < 2:
        return None
    members = {(r["pid"], r["start"], r["end"]) for r in rows}
    current = Counter()
    slots = []
    for p, original in pp.items():
        prior = draft[p]
        spans = occurrences(original, values)
        if not spans and not occurrences(prior, values):
            continue
        # Unbound names can be another party, an unrelated title or another current
        # transaction. Those require joint adjudication; do not partly repair them.
        if any((p, a, b) not in members for a, b, _ in spans):
            return None
        match = match_fields(original, prior, values)
        if match is None:
            return None
        for a, b, old in spans:
            aa, bb, now = match[a, b]
            slots.append((p, aa, bb, old, now))
            current[now] += 1
    if len(slots) != len(members):
        return None
    preferred = {
        tight(g.get("value") or "")
        for g in (group["first"], group.get("second", {}))
        if g.get("status") == "矛盾" and g.get("resolution") == "明确优先"
    }
    if len(preferred) > 1 or not preferred <= values:
        return None
    original_counts = Counter(r[3] for r in slots)
    if len(current) == 1:
        target = next(iter(current))
        if preferred and target not in preferred:
            return None
    else:
        target = (
            next(iter(preferred))
            if preferred
            else max(sorted(values), key=lambda v: (original_counts[v], current[v]))
        )
    literal = next(r["value"] for r in rows if tight(r["value"]) == target)
    updates = {}
    for p, a, b, _, now in sorted(slots, reverse=True):
        if now != target:
            t = updates.get(p, draft[p])
            updates[p] = t[:a] + literal + t[b:]
    for p in {r["pid"] for r in rows}:
        assert all(v == target for _, _, v in occurrences(updates.get(p, draft[p]), values))
    return {
        "who": group["who"],
        "field": group["field"],
        "target": literal,
        "pids": sorted({r["pid"] for r in rows}),
        "updates": updates,
        "source_values": sorted(values),
    }


def linked_candidates(doc, pp, draft):
    # Each position must belong to exactly one role; shared signatures can have both roles
    # in a paragraph. Only a one-to-one assignment of the two observed names is legal.
    seen = {}
    for group in doc["groups"]:
        rows = conflict_rows(group)
        key = tuple(sorted({tight(row["value"]) for row in rows}))
        if len(key) == 2 and len({r["pid"] for r in rows}) >= 2:
            seen.setdefault(key, []).append((group, rows))
    for key, groups in seen.items():
        if len(groups) != 2 or groups[0][0]["who"] == groups[1][0]["who"]:
            continue
        values = set(key)
        owners = {}
        for role, (_, rows) in enumerate(groups):
            for r in rows:
                owners.setdefault((r["pid"], r["start"], r["end"]), set()).add(role)
        if any(len(v) != 1 for v in owners.values()):
            continue
        slots = []
        complete = True
        for p, t in pp.items():
            if not occurrences(t, values) and not occurrences(draft[p], values):
                continue
            bound = match_fields(t, draft[p], values)
            if bound is None:
                complete = False
                break
            for (start, end), (a, b, now) in bound.items():
                owner = owners.get((p, start, end))
                if not owner:
                    complete = False
                    break
                slots.append((p, a, b, next(iter(owner)), tight(t[start:end]), now))
        if not complete or len(slots) != len(owners):
            continue
        current = [Counter(), Counter()]
        original = [Counter(), Counter()]
        for _, _, _, role, old, now in slots:
            current[role][now] += 1
            original[role][old] += 1
        priorities = []
        for g, _ in groups:
            priorities.append(
                {
                    tight(a.get("value") or "")
                    for a in (g["first"], g.get("second", {}))
                    if a.get("status") == "矛盾" and a.get("resolution") == "明确优先"
                }
            )
        choices = [
            plan
            for plan in (key, key[::-1])
            if all(not pr or pr == {v} for pr, v in zip(priorities, plan))
        ]
        if not choices:
            continue

        def count(plan, frequency):
            return sum(freq[v] for freq, v in zip(frequency, plan))

        already = [plan for plan in (key, key[::-1]) if count(plan, current) == len(slots)]
        if already and already[0] not in choices:
            continue
        plan = (
            already
            or sorted(
                choices,
                key=lambda v: (count(v, original), count(v, current)),
                reverse=True,
            )
        )[0]
        literals = [
            next(r["value"] for r in rows if tight(r["value"]) == v)
            for (_, rows), v in zip(groups, plan)
        ]
        edits = {}
        changed = [set(), set()]
        for p, a, b, role, old, now in sorted(slots, reverse=True):
            if now != plan[role]:
                t = edits.get(p, draft[p])
                edits[p] = t[:a] + literals[role] + t[b:]
                changed[role].add(p)
        # Re-read every field from the assembled final text; two names can swap on one line.
        after = {**draft, **edits}
        for p, t in pp.items():
            if not any(k[0] == p for k in owners):
                continue
            projection = match_fields(t, after[p], values)
            if not projection or any(
                v != plan[next(iter(owners[p, a, b]))] for (a, b), (_, _, v) in projection.items()
            ):
                raise ValueError("Joint role projection differs from the approved assignment")
        yield [
            {
                "who": g["who"],
                "field": "名称",
                "target": literals[i],
                "pids": sorted({r["pid"] for r in rows}),
                "updates": {p: after[p] for p in sorted(changed[i])},
                "source_values": list(key),
                "coupled": True,
            }
            for i, (g, rows) in enumerate(groups)
        ]


def check_plan(idea, pp, final, cache):
    scope = {
        "合同全文": list(pp.items()),
        "关注合同方": idea["who"],
        "相关段": [(p, pp[p]) for p in idea["pids"]],
    }
    closed = {
        "现行完整合同": list(final.items()),
        "核查当事人": idea["who"],
        "逐处核查": [(p, final[p]) for p in idea["pids"]],
    }
    binding = cached(ORIGINAL_CHECK, scope, cache)
    votes = [binding]
    priority = binding.get("明确规定的优先名称")
    members = binding.get("冲突段号")
    supported = (
        binding.get("关系") == "同一主体名称冲突"
        and isinstance(members, list)
        and all(type(p) is int and p in pp for p in members)
        and set(members) == set(idea["pids"])
        and (
            priority in (None, "")
            or isinstance(priority, str)
            and tight(priority) == tight(idea["target"])
        )
    )
    if not supported:
        return False, votes
    close = cached(FINAL_CHECK, closed, cache)
    votes.append(close)
    rows = close.get("本方现行名称")
    if not isinstance(rows, list):
        return False, votes
    confirmed = set()
    for item in rows:
        if not isinstance(item, list) or len(item) != 2:
            return False, votes
        p, v = item
        if type(p) is not int or p not in final or not isinstance(v, str):
            return False, votes
        if tight(v) != tight(idea["target"]) or tight(v) not in tight(final[p]):
            return False, votes
        confirmed.add(p)
    passed = (
        set(idea["pids"]) <= confirmed
        and close.get("本方名称被另一方使用") == []
        and close.get("违反的有效约束") == []
    )
    return passed, votes


def repair_one(doc, pp, base, located, cache):
    draft = {p: base.get(p, {}).get("correct_answer") or t for p, t in pp.items()}
    accepted, considered = [], []

    def consider(ideas):
        if not any(g["updates"] or set(g["pids"]) - located for g in ideas):
            return
        final = dict(draft)
        for idea in ideas:
            final.update(idea["updates"])
        checks = [check_plan(idea, pp, final, cache) for idea in ideas]
        approved = all(result for result, _ in checks)
        for idea, (_, votes) in zip(ideas, checks):
            considered.append({**idea, "accepted": approved, "votes": votes})
        if approved:
            draft.update(final)
            accepted.extend(ideas)
            for idea in ideas:
                located.update(idea["pids"])

    for group in doc["groups"]:
        idea = proposal(group, pp, draft)
        if idea is not None:
            consider([idea])
    for ideas in linked_candidates(doc, pp, draft):
        consider(ideas)
    return accepted, considered
