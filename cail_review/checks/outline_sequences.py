from __future__ import annotations

import re
from collections import Counter, defaultdict
from itertools import groupby

from cail_review.checks.clause_numbers import BOUNDARY, PATTERN, heading, render

CUT = re.compile(
    r"(?<=[。；;\n])\s*(?=[#*>\s]*(?:第\s*(?:"
    + PATTERN
    + r")\s*条|[一二三四五六七八九十]{1,3}[、．]|[0-9０-９]{1,2}[、．.](?![0-9０-９])))"
)

KINDS = {"article", "major", "item"}

FORM = {"article": "第□条", "major": "□、", "item": "数字□"}

KEEP = re.compile(
    r"(保留|沿用|维持|保持|沿袭).{0,12}(条号|原编号|原序号)|(?:条号|条款编号|原编号).{0,9}(不变|不调整|分别使用)|(?:(?:禁止|不能|不得|无需|不予)(?:另行)?(?:重排|重编|重新编[排号]))"
)

VOID = re.compile(
    r"(?:作废|废止|撤销|取消|失效|不再适用).{0,45}(?:重排|重编|纠正|连续编号|顺序重新)"
)


def fragments(text):
    starts = [0] + [m.end() for m in CUT.finditer(text) if m.end() > 0]
    return [(i, text[i:j]) for i, j in zip(starts, starts[1:] + [len(text)])]


def marker(p, text):
    h = heading(p, text)
    if not h or h.kind not in KINDS:
        return None
    tail = text[h.span[1] :].lstrip("条章节、.． ）)】\t")
    if not tail or re.match(
        r"^(?:第.{0,4}[款项]|之[一二三四五六七八九]|所述|另有约定|约定的)", tail
    ):
        return None
    return h


def inventory(pp):
    entries = {}
    sketch = []
    boundary = chapter = article = major = 0
    for p, text in sorted(pp.items()):
        if BOUNDARY.match(text):
            boundary = p
        # A local list introduced inside a physical paragraph has its own numbers.
        # Retain its text in the model's context, but never extend an outer list with it.
        local_items = bool(re.search(r"[：:]\s*(?:1|１)\s*[、.．](?!\d)", fragments(text)[0][1]))
        for part, (offset, t) in enumerate(fragments(text)):
            parent = heading(p, t)
            if parent and parent.kind == "chapter":
                chapter = p
                article = major = 0
            h = marker(p, t)
            if h and h.kind == "article":
                article = (p, part)
                major = 0
            if h and h.kind == "major":
                major = (p, part)
            if h:
                key = "h" + str(len(entries) + 1)
                title = t[h.span[1] :].lstrip("条章节、.． ）)】\t")
                entries[key] = {
                    "id": key,
                    "p": p,
                    "part": part,
                    "kind": h.kind,
                    "n": h.n,
                    "title": title[:95],
                    "scope": boundary,
                    "parent": (
                        chapter,
                        article if h.kind != "article" else 0,
                        major if h.kind == "item" else 0,
                    ),
                    "local_item": bool(part and local_items and h.kind == "item"),
                }
                sketch.append([key, FORM[h.kind], title[:115]])
            else:
                # Child heading prefixes, annex names and intervening text resolve nesting.
                if t.strip():
                    sketch.append(["", t.strip()[:60]])
    return entries, sketch


def eligible(entries):
    c = Counter((h["scope"], h["kind"], h["n"]) for h in entries.values())
    sizes = Counter((h["scope"], h["kind"]) for h in entries.values())
    return {k[:2] for k, num in c.items() if num >= 2 and sizes[k[:2]] >= 4}


def aligned(seq):
    votes = Counter(h["n"] - i for i, h in enumerate(seq))
    (offset, support), *rest = votes.most_common()
    if support < 3 or support < 0.56 * len(seq) or (rest and support <= rest[0][1] + 1):
        return []
    by_num = defaultdict(set)
    discrepancies = {}
    for i, h in enumerate(seq):
        want = i + offset
        if not 1 <= want <= 99:
            return []
        by_num[h["n"]].add(i)
        if h["n"] == want:
            continue
        near = [j for j in range(max(0, i - 7), min(len(seq), i + 8)) if j != i]
        if sum(seq[j]["n"] - j == offset for j in near) < max(3, len(near) * 0.53):
            continue
        discrepancies[i] = want
    plans = []
    seen = set()
    for start, desired in discrepancies.items():
        if start in seen:
            continue
        component = {start}
        nums = {seq[start]["n"], desired}
        while True:
            linked = {i for i, w in discrepancies.items() if w in nums or seq[i]["n"] in nums}
            if linked <= component:
                break
            component.update(linked)
            nums.update(seq[i]["n"] for i in linked)
            nums.update(discrepancies[i] for i in linked)
        seen.update(component)
        if len(component) > 4 or not any(len(by_num[n]) >= 2 for n in nums):
            continue
        # A distant correction at the edge has no heading on its far side. A list
        # ending just before the next main title can look exactly like that pattern.
        if len(component) == 1:
            i = next(iter(component))
            if i in (0, len(seq) - 1) and abs(discrepancies[i] - seq[i]["n"]) > 1:
                continue
        touched = sorted(set().union(*(by_num[n] for n in nums)))
        if any(seq[i]["n"] != offset + i and i not in component for i in touched):
            continue
        resolved = [discrepancies.get(i, seq[i]["n"]) for i in touched]
        if len(set(resolved)) != len(resolved):
            continue
        plans.append(
            {
                "members": [{**seq[i], "want": discrepancies.get(i, seq[i]["n"])} for i in touched],
                "anchors": [
                    seq[j]["id"]
                    for j in range(max(0, touched[0] - 3), min(len(seq), touched[-1] + 4))
                    if j not in touched and seq[j]["n"] == offset + j
                ],
            }
        )
    return plans


def plans_from_outline(entries, scopes):
    good = eligible(entries)
    plans = []
    used = set()
    for scope in scopes:
        if not isinstance(scope, list) or not all(
            isinstance(key, str) and key in entries for key in scope
        ):
            continue
        if len(scope) != len(set(scope)) or len(scope) < 4:
            continue
        headers = [entries[k] for k in scope]
        if any((h["scope"], h["kind"]) not in good for h in headers):
            continue
        if len({(h["scope"], h["kind"]) for h in headers}) != 1:
            continue
        if [int(h["id"][1:]) for h in headers] != sorted(int(h["id"][1:]) for h in headers):
            continue
        for _, members in groupby(
            (h for h in headers if not h["local_item"]), key=lambda h: h["parent"]
        ):
            peers = list(members)
            starts = [0] + [
                i for i in range(2, len(peers) - 1) if peers[i]["n"] == 1 and peers[i + 1]["n"] == 2
            ]
            for a, b in zip(starts, starts[1:] + [len(peers)]):
                if b - a >= 4:
                    plans.extend(aligned(peers[a:b]))
        for key in scope:
            if key in used:
                return []
            used.add(key)
    return plans


def protected(pp):
    # An explicit active preservation provision takes precedence over inferred order.
    return any(
        KEEP.search(s)
        and not VOID.search(s)
        and re.search(r"条款|条文|章节|标题|条号|同号|原条|各条", s)
        for s in pp.values()
    )


def apply_plan(pp, current, plans):
    groups = []
    edits = {}
    for plan in plans:
        if not plan.get("accepted"):
            continue
        local = {}
        directions = {h["want"] for h in plan["members"] if h["want"] != h["n"]}
        for h in plan["members"]:
            p, i = h["p"], h["part"]
            original = fragments(pp[p])
            draft = fragments(current[p])
            _, src = original[i]
            a = marker(p, src)
            if not a or a.n != h["n"]:
                break
            if len(draft) != len(original):
                title = src[a.span[1] :].strip()[:16]
                matches = [
                    (pos, s)
                    for pos, s in draft
                    if (m := marker(p, s))
                    and m.kind == a.kind
                    and s[m.span[1] :].strip().startswith(title)
                ]
                if len(title) < 4 or len(matches) != 1:
                    break
                offset, s = matches[0]
            else:
                offset, s = draft[i]
            b = marker(p, s)
            if not b or b.kind != a.kind:
                break
            if b.n not in {a.n, h["want"]}:
                # A changed witness may have inherited a number already needed by a
                # different member. Revert only its marker after identifying its title.
                same_title = src[a.span[1] :].strip()[:16] == s[b.span[1] :].strip()[:16]
                if (
                    h["want"] != a.n
                    or len(directions) < 2
                    or b.n not in directions
                    or not same_title
                ):
                    break
            # For a joined physical paragraph bind the marker to the same subheading.
            if i and src[a.span[1] :][:10] != s[b.span[1] :][:10]:
                break
            if b.n != h["want"]:
                local[p, offset + b.span[0], offset + b.span[1]] = render(h["want"], b.token)
        else:
            positions = sorted({h["p"] for h in plan["members"]})
            groups.append(positions)
            for k, v in local.items():
                if k in edits and edits[k] != v:
                    raise ValueError("Conflicting outline repairs")
                edits[k] = v
    wanted = {}
    for (p, a, b), v in sorted(edits.items(), reverse=True):
        text = wanted.get(p, current[p])
        wanted[p] = text[:a] + v + text[b:]
    return groups, wanted
