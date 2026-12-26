from __future__ import annotations

from collections import defaultdict

from cail_review.extras.slot_review import fit_unit, literal, normalized

EVIDENCE = {"original", "adopted"}


def edit_values(rows, source, current, tags, allow_plan):
    candidates = defaultdict(list)
    for r in rows:
        p, a, b, mark = (r[k] for k in ("pid", "a", "b", "mark"))
        assert "missing_element" in tags.get(p, set())
        assert mark in source[p] and current[p][a:b] == mark
        v = r["value"]
        if not v:
            continue
        if r["mode"] in EVIDENCE:
            q, quote = r["source"], r["quote"]
            witness = literal(quote, current[q])
            assert witness and literal(v, witness) is not None
            verdict = r["check"]
            assert verdict["同一事项"] is True and verdict["填后完备"] is True
            assert verdict["存在冲突"] is False
            if r["mode"] == "original":
                assert literal(quote, source[q]) or (v in source[q] and quote.strip() == v)
        elif not (allow_plan and r["mode"] == "planned" and r["plan_check"]["合格"] is True):
            continue
        assert v == fit_unit(v, current[p][b:]) and v.strip()
        candidates[p].append((a, b, mark, v))
    edited = {}
    for p, spans in candidates.items():
        by_label = defaultdict(set)
        for _, _, mark, value in spans:
            by_label[mark].add(normalized(value))
        right = len(current[p])
        text = current[p]
        for a, b, mark, value in sorted(spans, reverse=True):
            assert b <= right
            if len(by_label[mark]) == 1:
                text = text[:a] + value + text[b:]
            right = a
        if text != current[p]:
            edited[p] = text
    return edited


def agreed_rows(rows, repeat):
    def key(r):
        return r["pid"], r["a"], r["b"], r["mark"]

    retried = {key(r): r for r in repeat}
    assert len(retried) == len(repeat) == len(rows) and retried.keys() == {key(r) for r in rows}
    agreed = []
    for row in rows:
        other = retried[key(row)]
        if row["mode"] in EVIDENCE and all(
            row.get(k) == other.get(k) for k in ("value", "source", "mode")
        ):
            agreed.append(row)
    return agreed
