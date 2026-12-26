from __future__ import annotations

from collections import Counter

from cail_review.checks import (
    bound_contract_fields,
    contract_word_usage,
    designated_values,
    form_completion,
    identity_locations,
    invoice_rows,
    lease_rates,
    named_blank_rows,
    personal_identity,
    price_schedule,
    reconcile,
    settlement_amounts,
)
from cail_review.checks import contract_channel_review as channels
from cail_review.checks import run_rematch_local as full
from cail_review.checks import stance_gate as stance
from cail_review.checks.numeric_slots import missing_numeric_slots
from cail_review.rules.clause_numbers import apply_conflicts
from cail_review.schema import REMATCH_TYPES

CHANNELS = ("typo", "stance", "missing_element")


def add_missing_positions(groups, positions):
    covered = {p for kind, ids in groups if kind == "missing_element" for p in ids}
    groups.update(("missing_element", (p,)) for p in positions - covered)


def base_rows(contract, pars, data, *, merge_edits="strict", recover_numeric=False):
    groups, corrected = full.review_locally(contract, pars)
    if "review_party" not in contract:
        data = {
            **data,
            "issues": [x for x in data["issues"] if isinstance(x, dict) and x.get("t") != "stance"],
        }
    full.incorporate_model(data, pars, groups, corrected, merge_edits=merge_edits)
    if recover_numeric:
        add_missing_positions(groups, missing_numeric_slots(pars))
    return full.prediction_rows(contract["contract_id"], pars, groups, corrected)


def indices(local, rev):
    labels = stance.typed(local)
    previous = {(r["contract_id"], r["location"][0][0]): r for r in rev if r["location"]}
    return labels, previous


def finalize(contract, pars, base, verified):
    cid = contract["contract_id"]
    local, rev = base
    local = list(local)
    labels, previous = indices(local, rev)
    for kind in CHANNELS:
        if kind in verified:
            channels.merge_accepted(
                cid,
                kind,
                verified[kind],
                pars,
                local,
                previous,
                labels,
                Counter(),
                explicit_missing=True,
            )
    if any(r["error_type"] for r in local):
        local = [r for r in local if r["error_type"]]
    return {"localization": local, "revision": list(previous.values())}


def add_field_locations(cid, positions, result, *, scored_order=False):
    return add_field_groups(
        cid, ((p,) for p in sorted(positions)), result, scored_order=scored_order
    )


def add_field_groups(cid, groups, result, *, scored_order, error_type="missing_element"):
    labels = stance.typed(result["localization"])
    loc = [r for r in result["localization"] if r["error_type"]]
    extra = set()
    for group in groups:
        new = sorted({p for p in group if error_type not in labels[cid, p]} - extra)
        if new:
            loc.append(
                {"contract_id": cid, "location": [[p, p] for p in new], "error_type": error_type}
            )
            extra.update(new)
    if not extra:
        return result
    rev = []
    for row in result["revision"]:
        if row["location"] and row["location"][0][0] in extra:
            types = [*row["error_types"], error_type]
            if scored_order:
                types = [kind for kind in REMATCH_TYPES if kind in types]
            row = {**row, "error_types": types}
        rev.append(row)
    return {**result, "localization": loc, "revision": rev}


def apply_bound_fields(cid, pars, result):
    labels, rows = indices(result["localization"], result["revision"])
    current = {p: rows.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    positions = [p for p in pars if "missing_element" in labels.get((cid, p), set())]
    edits = bound_contract_fields.edits(pars, current, positions)
    wanted = bound_contract_fields.apply(current, edits)
    return replace_draft_texts(cid, pars, result, wanted)


def replace_draft_texts(cid, pars, result, wanted):
    if not wanted:
        return result
    wanted = dict(wanted)
    labels = stance.typed(result["localization"])
    revised = []
    for row in result["revision"]:
        p = row["location"][0][0] if row["location"] else None
        revised.append({**row, "correct_answer": wanted.pop(p)} if p in wanted else row)
    for p, s in sorted(wanted.items()):
        revised.append(
            {
                "contract_id": cid,
                "location": [[p, p]],
                "original_text": pars[p],
                "error_types": sorted(labels[cid, p]),
                "correct_answer": s,
            }
        )
    return {**result, "revision": revised}


def apply_price_schedule(cid, pars, result):
    _, previous = indices(result["localization"], result["revision"])
    draft = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    edits, labels, _ = price_schedule.plan(pars, draft)
    missing = {p for p, kind in labels if kind == "missing_element"}
    conflicts = [(p,) for p, kind in sorted(labels) if kind == "inconsistency"]
    result = add_field_locations(cid, missing, result, scored_order=True)
    result = apply_conflicts(cid, pars, result, conflicts, edits)
    effective = {**draft, **edits}
    payments, disagreements, _ = settlement_amounts.plan(pars, effective)
    return apply_conflicts(cid, pars, result, [(p,) for p in sorted(disagreements)], payments)


def apply_lease_rates(cid, pars, result):
    _, previous = indices(result["localization"], result["revision"])
    draft = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    edits, labels, _ = lease_rates.plan(pars, draft)
    return apply_conflicts(cid, pars, result, [(p,) for p in sorted(labels)], edits)


def apply_designated_values(cid, pars, result):
    labels, previous = indices(result["localization"], result["revision"])
    draft = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    eligible = {
        p for p in pars if (cid, p) in previous or "missing_element" in labels.get((cid, p), ())
    }
    edits, proof = designated_values.plan(pars, draft, eligible)
    names, _ = personal_identity.plan(pars, {**draft, **edits}, pars.keys())
    edits.update(names)
    additions = {r["pid"] for r in proof if r["add_missing"]}
    result = add_field_locations(cid, additions, result, scored_order=True)
    return apply_conflicts(cid, pars, result, [(p,) for p in sorted(names)], edits)


def apply_word_usage(cid, pars, result):
    labels, rows = indices(result["localization"], result["revision"])
    current = {p: rows.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    typo = {p for p in pars if "typo" in labels.get((cid, p), ())}
    other = {p for p in pars if labels.get((cid, p))}
    additions, wanted, _ = contract_word_usage.plan(pars, current, typo, other, "all")
    result = add_field_groups(
        cid, ((p,) for p in sorted(additions)), result, scored_order=True, error_type="typo"
    )
    return replace_draft_texts(cid, pars, result, wanted)


def apply_blank_rows(cid, pars, result):
    labels, previous = indices(result["localization"], result["revision"])
    current = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    missing = {p for p in pars if "missing_element" in labels.get((cid, p), ())}
    additions, wanted, _ = named_blank_rows.apply(pars, current, missing)
    return apply_form_changes(cid, pars, result, additions, wanted)


def apply_form_completion(cid, pars, result):
    labels, previous = indices(result["localization"], result["revision"])
    current = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    missing = {p for p in pars if "missing_element" in labels.get((cid, p), ())}
    additions, wanted, _ = form_completion.plan(pars, current, missing)
    return apply_form_changes(cid, pars, result, additions, wanted)


def apply_final_reconciliation(cid, pars, result, *, audit=None):
    _, previous = indices(result["localization"], result["revision"])
    draft = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    groups, words, wanted, evidence = reconcile.plan(pars, draft)
    if audit is not None:
        audit.update(evidence)
    result = add_field_groups(
        cid, ((p,) for p in words), result, scored_order=True, error_type="typo"
    )
    return apply_conflicts(cid, pars, result, groups, wanted)


def apply_form_changes(cid, pars, result, additions, wanted):
    result = add_field_locations(cid, additions, result, scored_order=True)
    result = replace_draft_texts(cid, pars, result, wanted)
    restored = {p for p, s in wanted.items() if s == pars[p]}
    if restored:
        revised = []
        for row in result["revision"]:
            p = row["location"][0][0] if row["location"] else None
            if p not in restored:
                revised.append(row)
            elif "stance" in row["error_types"]:
                revised.append({**row, "correct_answer": None})
        result = {**result, "revision": revised}
    return result


def apply_invoice_rows(cid, pars, result, votes):
    records = invoice_rows.accepted(votes)
    result = add_field_groups(cid, (r["blank"] for r in records), result, scored_order=True)
    _, previous = indices(result["localization"], result["revision"])
    current = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    return replace_draft_texts(cid, pars, result, invoice_rows.repairs(records, current))


def apply_actor_votes(cid, pars, result, current, rows):
    viable = {
        p: r
        for p, r in rows.items()
        if r.get("accepted") and current[p] != r["candidate"] and r.get("draft") == current[p]
    }
    # A simultaneous revision must preserve the text cited as the basis for each decision.
    wanted = {}
    for p, row in viable.items():
        witnesses = [row["proposal"], *row["votes"]]
        if all(
            v["p"] not in viable or v["quote"] in viable[v["p"]]["candidate"] for v in witnesses
        ):
            wanted[p] = row["candidate"]
    return replace_draft_texts(cid, pars, result, wanted)


def apply_identity_votes(cid, pars, result, repairs, locations):
    repairs = identity_locations.reconcile(repairs, locations)
    groups = repairs["source_locations"]
    linked = {p for g in groups for p in g}
    labels, revisions = indices(result["localization"], result["revision"])
    wanted = {}
    for key, (before, after) in repairs.get("changes", {}).items():
        p = int(key)
        current = revisions.get((cid, p), {}).get("correct_answer") or pars[p]
        if current == after:
            continue
        if current != before or not (p in linked or labels.get((cid, p))):
            wanted.clear()
            break
        wanted[p] = after
    return apply_conflicts(cid, pars, result, groups, wanted)
