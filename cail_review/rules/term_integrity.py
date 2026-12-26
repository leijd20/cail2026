from __future__ import annotations

from cail_review.checks import term_integrity
from cail_review.rules.rematch import add_field_locations, apply_conflicts, indices


def add_terms(cid, pars, result, *, audit=None, proposals=True):
    labels, rows = indices(result["localization"], result["revision"])
    draft = {p: rows.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    missing = {p for p in pars if "missing_element" in labels.get((cid, p), ())}
    groups, adds, edits, proof = term_integrity.plan(pars, draft, missing, proposals=proposals)
    if audit is not None:
        for mode in sorted({item["mode"] for item in proof}):
            group = [v for v in proof if v["mode"] == mode]
            audit["terms_" + mode] = {
                "changed": sorted({v["p"] for v in group}),
                "checks": group,
            }
    result = add_field_locations(cid, adds, result, scored_order=True)
    return apply_conflicts(cid, pars, result, groups, edits)
