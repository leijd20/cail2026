from __future__ import annotations

from cail_review.checks import (
    final_obligations,
    lease_reconcile,
    residual_words,
    settlement_identity,
)


def plan(pars, draft):
    current = dict(draft)
    groups = []
    evidence = {}
    for step in (settlement_identity, lease_reconcile, final_obligations):
        links, edits, proof = step.plan(pars, current)
        if not edits:
            continue
        current.update(edits)
        groups.extend(links)
        evidence[step.__name__.split(".")[-1]] = {
            "changed": sorted(edits),
            "checks": proof,
        }
    corrections = final_obligations.draft_guards(pars, current)
    if corrections:
        current.update(corrections)
        evidence["draft_only"] = {"changed": sorted(corrections)}
    words, proof = residual_words.plan(pars, current)
    if words:
        current.update(words)
        evidence["residual_words"] = {"changed": sorted(words), "checks": proof}
    wanted = {p: t for p, t in current.items() if t != draft[p]}
    return groups, sorted(words), wanted, evidence
