from __future__ import annotations

import re
from collections import defaultdict

from cail_review.extras.object_scope_reader import name_ok
from cail_review.extras.party_ledger import tight
from cail_review.extras.party_ledger_repair import match_fields, occurrences
from cail_review.model import cached

COMPARE = """在给定的原合同约定及其余已修订条款下，独立判断待选段落哪一版准确写出了该处应适用的标的物、项目或交付物。请严查原料和成品、并列品目、备件、检验器具、可选的其他工项、高低等级、例示、授权替代或后来生效的变更，全文若允许另一种解释则不要选择。不得仅仅因标题相同或出现次数就认定。只有一版给出了在此处应采用的具体名称而另一版明显破坏一项真正的约定才选它。返回JSON {"胜方":"A|B|均可或不明","根据段":整数,"引文":"在该原始依据段中的直接引文","理由":"说明字段归属和排除了什么解释"}。"""

QUANTITY = re.compile(
    r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*\s*(?:千克|公斤|公吨|立方米|平方米|毫米|厘米|kg\b|mm\b|万元|元|吨|台|箱|袋|块|辆|件|份|%|％)",
    re.IGNORECASE,
)


def draft_edits(pp, draft, rows, cache):
    suggestions = defaultdict(list)
    for r in rows:
        h = r["hit"]
        p = h["p"]
        q = h["q"]
        old = h["old"]
        new = h["new"]
        if not r.get("source_bound") or new not in draft[q] or not name_ok(old) or not name_ok(new):
            continue
        values = {tight(old), tight(new)}
        mapping = match_fields(pp[p], draft[p], values)
        if not mapping:
            continue
        spans = []
        for a, b, word in occurrences(pp[p], values):
            if word != tight(old):
                continue
            start, end, current = mapping[a, b]
            if current == tight(old):
                spans.append((start, end))
        if not spans:
            continue
        # Keep parenthetical delivery state or packaging supplied alongside a wrong name.
        note = re.fullmatch(r".+?([（(](?:活体|散装|整机|含包装)[）)])", old)
        replacement = new + note[1] if note and note[1] not in new else new
        suggestions[p].append((replacement, spans))
    out = {}
    votes = {}
    for p, edits in suggestions.items():
        patches = {(a, b, v) for v, spans in edits for a, b in spans}
        candidate = draft[p]
        last = len(candidate)
        for a, b, v in sorted(patches, reverse=True):
            if b > last:
                break
            candidate = candidate[:a] + v + candidate[b:]
            last = a
        else:
            if candidate != draft[p] and QUANTITY.findall(candidate) == QUANTITY.findall(draft[p]):
                out[p] = candidate
    # Evaluate each proposed text in the final surrounding context. If the
    # selected set shrinks, recheck the survivors against the actual context.
    while out:
        keep = {}
        for p, answer in out.items():
            rest = [(i, out.get(i, t)) for i, t in draft.items() if i != p]
            ballots = []
            for winner, a, b in (("A", answer, draft[p]), ("B", draft[p], answer)):
                vote = cached(
                    COMPARE,
                    {
                        "原合同": list(pp.items()),
                        "其余现稿": rest,
                        "段号": p,
                        "A": a,
                        "B": b,
                    },
                    cache,
                )
                ballots.append(vote)
                q = vote.get("根据段")
                quote = vote.get("引文")
                if (
                    vote.get("胜方") != winner
                    or type(q) is not int
                    or q == p
                    or q not in pp
                    or not isinstance(quote, str)
                    or not quote.strip()
                    or quote not in pp[q]
                ):
                    break
            else:
                keep[p] = answer
            votes[p] = ballots
        if keep == out:
            break
        out = keep
    return out, votes


def issue_groups(rows):
    groups = []
    for row in rows:
        names = {tight(row["hit"][k]) for k in ("old", "new")}
        ids = set(row["pids"])
        separate = []
        for earlier, terms in groups:
            if ids & earlier and (
                names == terms or (names & terms and (ids <= earlier or earlier <= ids))
            ):
                ids |= earlier
                names |= terms
            else:
                separate.append((earlier, terms))
        groups = [*separate, (ids, names)]
    return sorted({tuple(sorted(ids)) for ids, _ in groups})
