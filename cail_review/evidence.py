"""Cross-check changes against independent source evidence before updating a draft."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from .extras import consistency_amounts as amounts
from .extras import (
    draft_spelling,
    field_fidelity,
    gap_reviewer,
    gap_source,
    gap_value_edits,
    object_scope_evidence,
    object_scope_package,
    object_scope_reader,
    object_scope_resolve,
    party_ledger,
    party_ledger_repair,
    referenced_field,
    slot_package,
    slot_review,
    typo_cloze,
    typo_reread,
)
from .extras import money_witness_review as money
from .extras.parallel_quantity import QuantityIndex
from .extras.parallel_span_review import project, run_one
from .model import cached
from .rules import rematch as ops
from .rules.clause_numbers import apply_conflicts


def view(cid, pp, result):
    labels, rows = ops.indices(result["localization"], result["revision"])
    draft = {p: rows.get((cid, p), {}).get("correct_answer") or s for p, s in pp.items()}
    return draft, {p: labels.get((cid, p), set()) for p in pp}, rows


def recover_quantities(cid, pp, result):
    """Fill a value only if selection and independent reconstruction agree."""
    _, _, rows = view(cid, pp, result)
    index = QuantityIndex(pp)
    edits = {}
    for p, source in pp.items():
        proposal = run_one(pp, p, index.candidates(p), None)
        if not proposal.get("agreement"):
            continue
        prior = rows.get((cid, p), {}).get("correct_answer", source)
        new = project(source, proposal["hit"], prior)
        if new and new != source and new != prior:
            edits[p] = new
    result = ops.add_field_locations(cid, edits, result, scored_order=True)
    return ops.replace_draft_texts(cid, pp, result, edits)


def reconcile_parties(cid, pp, result):
    _, tags, rows = view(cid, pp, result)
    ledger = party_ledger.audit(pp, None)
    located = {p for p, ts in tags.items() if "inconsistency" in ts}
    accepted, _ = party_ledger_repair.repair_one(
        ledger, pp, {p: r for (_, p), r in rows.items()}, located, None
    )
    changes = {}
    for group in accepted:
        changes.update(group["updates"])
    result = apply_conflicts(cid, pp, result, [g["pids"] for g in accepted], changes)
    draft, tags, _ = view(cid, pp, result)
    proposals = field_fidelity.audit(pp, draft, tags, None)
    final = field_fidelity.apply_rows(draft, [row for row in proposals if row["accepted"]])
    return ops.replace_draft_texts(
        cid, pp, result, {p: s for p, s in final.items() if s != draft[p]}
    )


def reconcile_objects(cid, pp, result):
    draft, _, _ = view(cid, pp, result)
    scan = object_scope_reader.one(pp, None)
    enriched = object_scope_resolve.enrich(pp, scan, None)
    candidates = object_scope_evidence.refine(pp, draft, enriched, None)
    rows = [r for r in candidates if r["confirmed"]]
    changes, _ = object_scope_package.draft_edits(pp, draft, rows, None)
    groups = object_scope_package.issue_groups(rows)
    return apply_conflicts(cid, pp, result, groups, changes)


def gap_candidates(pp, changes):
    hits = {}
    for row in gap_reviewer.inspect(pp, changes, None)["proposals"]:
        q = row["proposal"]
        p = q["p"]
        for atom in gap_value_edits.enforce(pp, changes[p], row):
            key = p, q["field"], *atom["new_span"]
            hits[key] = {
                "pid": p,
                "field": q["field"],
                "anchor": q["anchor"],
                "duty": q["duty"],
                "citation": q["added"],
                **atom,
            }
    return hits


def complete_slots(cid, pp, result):
    draft, tags, _ = view(cid, pp, result)
    passes = [slot_review.review_contract(pp, draft, tags, None, False) for _ in range(2)]
    edits = slot_package.edit_values(slot_package.agreed_rows(*passes), pp, draft, tags, False)
    result = ops.replace_draft_texts(cid, pp, result, edits)
    draft.update(edits)
    changes = {
        p: text
        for p, text in draft.items()
        if "missing_element" not in tags[p] and gap_reviewer.eligible(pp[p], text)
    }
    if not changes:
        return result
    first = gap_candidates(pp, changes)
    if not first:
        return result
    second = gap_candidates(pp, changes)
    positions = {
        key[0]
        for key in sorted(first.keys() & second.keys())
        if gap_source.challenge(pp, first[key], None)["passed"]
    }
    return ops.add_field_locations(cid, positions, result, scored_order=True)


def monetary_edits(cid, pp, draft, tags, rows):
    """Require independent calculations, consistent linked payments and repeat votes."""
    proofs = {}
    options = defaultdict(set)
    for p, ts in tags.items():
        if "inconsistency" not in ts:
            continue
        mismatches = [x for x in amounts.pairs(pp[p])[1] if x[1] != x[2]]
        if len(mismatches) != 1:
            continue
        i, a, b = mismatches[0]
        proof = amounts.resolve(pp, p, i, None)
        if not proof["supported"]:
            continue
        good = Decimal(proof["yuan"])
        bad = b if good == a else a
        new = amounts.repair(pp[p], draft[p], i, good, bad)
        if not new or new == draft[p]:
            continue
        repeat = amounts.resolve(pp, p, i, None)
        if not repeat["supported"] or Decimal(repeat["yuan"]) != good:
            continue
        proofs[f"{cid}/{p}"] = {**proof, "alternative": new}
        options[p].add(new)
        if "月" in pp[p] and "租金" in pp[p]:
            for q, t in pp.items():
                if q != p and tags[q] == {"inconsistency"}:
                    linked = amounts.recover_deposit(t, draft[q], good, bad)
                    if linked:
                        options[q].add(linked)
    if not proofs or any(len(v) != 1 for v in options.values()):
        return {}
    proposed = {p: next(iter(values)) for p, values in options.items()}
    vote = cached(
        amounts.FINANCIAL_CHECK,
        {"contract": draft | proposed, "targets": sorted(proposed)},
        "arithmetic-complete",
    )
    if vote.get("status") != "consistent":
        return {}
    ledger = {"financial_only": {f"{cid}/{p}": s for p, s in proposed.items()}, "rows": proofs}
    first, second = [money.compare(cid, {cid: (None, pp)}, rows, ledger, None) for _ in range(2)]
    if not all(r.get("accepted") for r in (first, second)) or first["edits"] != second["edits"]:
        return {}
    if not first["seed_proofs"] or first["seed_proofs"] != second["seed_proofs"]:
        return {}
    changes = {int(k): v for k, v in first["edits"].items()}
    if any(
        amounts.AMOUNT.sub("#", draft[p]) != amounts.AMOUNT.sub("#", s) for p, s in changes.items()
    ):
        return {}
    return changes


def proofread(cid, pp, result):
    draft, tags, rows = view(cid, pp, result)
    edits = monetary_edits(cid, pp, draft, tags, rows)
    draft.update(edits)
    for p, ts in tags.items():
        if "typo" not in ts:
            continue
        finding = typo_reread.reread(
            typo_reread.context_at(pp, p), draft[p], None, allow_rollback=False
        )
        candidate = typo_cloze.compare(finding, None, use_sound=False)["final"]
        text = draft_spelling.confirm(
            {"source": pp[p], "cloze": candidate, "pure": ts == {"typo"}}, None
        )["final"]
        if text != draft[p] and text != pp[p]:
            edits[p] = text
    result = ops.replace_draft_texts(cid, pp, result, edits)
    a, b = [{(r["pid"], r["target"]) for r in referenced_field.checked(pp, None)} for _ in range(2)]
    return ops.add_field_locations(cid, {p for _, p in a & b}, result, scored_order=True)
