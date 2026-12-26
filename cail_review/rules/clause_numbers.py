from __future__ import annotations

from cail_review.checks.clause_number_judgment import adjudicate
from cail_review.checks.stance_gate import typed
from cail_review.schema import REMATCH_TYPES


def apply_outline(cid, paragraphs, result, votes, *, planner=adjudicate):
    current = dict(paragraphs)
    for row in result["revision"]:
        if row["location"] and row["correct_answer"]:
            current[row["location"][0][0]] = row["correct_answer"]
    pairs, wanted = planner(paragraphs, current, votes)
    return apply_conflicts(cid, paragraphs, result, pairs, wanted)


def apply_conflicts(cid, paragraphs, result, pairs, wanted):
    before = result["localization"]
    rev = result["revision"]
    labels = typed(before)
    new_groups = sorted(
        {
            tuple(sorted(pair))
            for pair in pairs
            if any("inconsistency" not in labels[cid, p] for p in pair)
        }
    )
    if not new_groups and not wanted:
        return result
    loc = [r for r in before if r["error_type"]] if new_groups else list(before)
    extra = {p for pair in new_groups for p in pair if "inconsistency" not in labels[cid, p]}
    for pair in new_groups:
        loc.append(
            {
                "contract_id": cid,
                "error_type": "inconsistency",
                "location": [[p, p] for p in pair],
            }
        )
    for p in extra:
        labels[cid, p].add("inconsistency")
    after = []
    old_pids = set()
    for row in rev:
        if not row["location"]:
            after.append(row)
            continue
        p = row["location"][0][0]
        old_pids.add(p)
        if p in extra:
            row = {
                **row,
                "error_types": [t for t in REMATCH_TYPES if t in labels[cid, p]],
            }
        if p in wanted:
            text = wanted[p]
            if text == paragraphs[p]:
                if "stance" not in labels[cid, p]:
                    continue
                text = None
            row = {**row, "correct_answer": text}
        after.append(row)
    for p in sorted(wanted.keys() - old_pids):
        after.append(
            {
                "contract_id": cid,
                "location": [[p, p]],
                "error_types": sorted(labels[cid, p]),
                "original_text": paragraphs[p],
                "correct_answer": wanted[p],
            }
        )
    return {**result, "localization": loc, "revision": after}
