from __future__ import annotations

from cail_review.checks import duty_checks, performance_terms
from cail_review.rules.rematch import add_field_groups, apply_conflicts, indices


def apply_checks(cid, pars, result, *, audit=None, propose=True):
    labels, rows = indices(result["localization"], result["revision"])
    draft = {p: rows.get((cid, p), {}).get("correct_answer") or t for p, t in pars.items()}
    missing = {p for p in pars if "missing_element" in labels.get((cid, p), ())}
    groups, edits, proof = duty_checks.plan(pars, draft)
    spelling = [(v["p"],) for v in proof if v["mode"] == "word_usage"]
    if propose:
        filled, notes = performance_terms.plan(pars, {**draft, **edits}, missing)
        edits.update(filled)
        proof.extend(notes)
    if audit is not None:
        for mode in sorted({v["mode"] for v in proof}):
            group = [v for v in proof if v["mode"] == mode]
            audit["duty_" + mode] = {
                "changed": sorted({v["p"] for v in group}),
                "checks": group,
            }
    if spelling:
        result = add_field_groups(cid, spelling, result, scored_order=True, error_type="typo")
    return apply_conflicts(cid, pars, result, groups, edits)
