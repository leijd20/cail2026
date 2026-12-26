"""Generate an adjudicated draft from a rematch contract using self-hosted DeepSeek."""

from __future__ import annotations

from collections import Counter, defaultdict

from .checks import (
    actor_chain,
    clause_numbers,
    delivery_review,
    fulfillment_terms,
    identity_consensus,
    identity_locations,
    invoice_rows,
    operative_terms,
    outline_review,
    outline_sequences,
)
from .checks import clause_number_judgment as numbering
from .checks import contract_channel_review as channels
from .checks import missing_cross as checks
from .checks import rematch_account_set as accounts
from .checks import run_rematch_local as full
from .evidence import (
    complete_slots,
    proofread,
    reconcile_objects,
    reconcile_parties,
    recover_quantities,
    view,
)
from .model import ask, complete, request_json
from .rules import rematch as ops
from .rules.clause_numbers import apply_outline
from .schema import parse_contract, validate_submission


def initial(doc, pp):
    cid = doc["contract_id"]
    messages = full.fulltext_messages(doc, pp)
    reply = complete(messages, 4096)
    if reply["finish_reason"] == "length":
        messages[0]["content"] += (
            "\n不要复制表格边框、填空点阵或引导线。old 和 new 使用简短的唯一片段。"
        )
        reply = complete(messages, 12288, retry=True)
    data, status, _ = full.parse_fulltext_reply(reply, pp)
    if status != "model_ok":
        raise ValueError("Full review truncated after retry")
    base = ops.base_rows(doc, pp, data)
    labels, previous = ops.indices(*base)
    context = {"party": doc["review_party"], "contract": pp}
    verified = {}
    missing = []
    for kind in ops.CHANNELS:
        edits = request_json(channels.GUIDES[kind] + channels.OUT, context, kind, 120, 3000).get(
            "edits"
        )
        if not isinstance(edits, list):
            raise ValueError("Missing channel edits")
        verified[kind] = channels.verify_proposals(
            cid, kind, context, edits, previous, defaultdict(set, labels), "self-deepseek", 120
        )
        if kind == "missing_element":
            missing = edits
    return ops.finalize(doc, pp, base, verified), missing


def missing_fields(cid, pp, result, edits):
    labels, _ = ops.indices(result["localization"], result["revision"])
    positions = set()
    for row in checks.anchored_proposals(cid, pp, edits, labels, Counter()):
        p = row["pid"]
        if checks.CONTACT_HEADING.fullmatch(pp[p].strip()):
            continue
        if any(checks.positive_gaps(row["proposals"])) or checks.inspect_local(row, ask)["both"]:
            if checks.inspect_full(pp, p, ask)[0]:
                positions.add(p)
    if any(checks.OPEN.search(t) or checks.BROKEN.search(t) for t in pp.values()):
        for p, hit in checks.scan_contract(pp, ask).items():
            if "missing_element" in labels.get((cid, p), set()):
                continue
            row = {
                "passed": True,
                "source": pp[p],
                "scan": hit,
                "verdict": {"anchor": hit["anchor"]},
            }
            if checks.supported(row):
                ok, verdict = checks.inspect_full(pp, p, ask)
                if checks.supported({**row, "passed": ok, "verdict": verdict}):
                    positions.add(p)
    positions.update(fulfillment_terms.evaluate(pp, ask))
    return ops.add_field_locations(cid, positions, result, scored_order=True)


def structure(cid, pp, result):
    def add_accounts(packet, groups):
        if not groups:
            return packet
        hits = accounts.assess(pp, groups, ask)
        return ops.add_field_groups(
            cid, (r["blank"] for r in hits if r["accepted"]), packet, scored_order=True
        )

    groups = accounts.groups(pp)
    result = add_accounts(result, groups)
    if proposals := clause_numbers.propose(pp):
        result = apply_outline(cid, pp, result, numbering.inspect(pp, ask, proposals))
    if choices := delivery_review.choices(pp):
        reviewed = delivery_review.check(pp, choices, ask)
        result = ops.add_field_locations(
            cid, {p for r in reviewed if r["accepted"] for p in r["ps"]}, result, scored_order=True
        )
    if not outline_sequences.protected(pp):
        layout = outline_sequences.inventory(pp)
        if outline_sequences.eligible(layout[0]):
            votes = outline_review.assess(pp, ask, layout)
            result = apply_outline(cid, pp, result, votes, planner=outline_sequences.apply_plan)
    for stage in (ops.apply_bound_fields, ops.apply_word_usage, ops.apply_blank_rows):
        result = stage(cid, pp, result)
    seen = {r["p"] for r in groups}
    extra = [r for r in accounts.groups(pp, alternative_headings=True) if r["p"] not in seen]
    result = add_accounts(result, extra)
    if proposals := invoice_rows.proposals(pp):
        result = ops.apply_invoice_rows(
            cid, pp, result, invoice_rows.countercheck(pp, proposals, ask)
        )
    return result


def actors_and_terms(cid, pp, result):
    current, _, _ = view(cid, pp, result)
    votes = {}
    for p, s in pp.items():
        if current[p] != s and actor_chain.unchanged(s, current[p]):
            vote = actor_chain.evaluate(pp, current, p, ask)
            votes[p] = {**actor_chain.qualify(pp, current, p, vote, ask), "draft": current[p]}
    result = ops.apply_actor_votes(cid, pp, result, current, votes)
    current, _, _ = view(cid, pp, result)
    repairs = identity_consensus.evaluate(pp, current, ask)
    locations = identity_locations.verified_locations(pp, ask)
    result = ops.apply_identity_votes(cid, pp, result, repairs, locations)
    _, tags, _ = view(cid, pp, result)
    covered = {p for p, kinds in tags.items() if "missing_element" in kinds}
    new = operative_terms.evaluate(pp, covered, ask)["accepted"]
    result = ops.add_field_locations(cid, {r["p"] for r in new}, result, scored_order=True)
    for stage in (ops.apply_price_schedule, ops.apply_lease_rates, ops.apply_designated_values):
        result = stage(cid, pp, result)
    return result


def draft(doc):
    pp = parse_contract(doc)
    if "review_party" not in doc:
        raise ValueError("Rematch contracts require review_party")
    cid = doc["contract_id"]
    result, edits = initial(doc, pp)
    result = missing_fields(cid, pp, result, edits)
    for stage in (
        recover_quantities,
        reconcile_parties,
        reconcile_objects,
        complete_slots,
        proofread,
        structure,
        actors_and_terms,
    ):
        result = stage(cid, pp, result)
    validate_submission([doc], result["localization"], result["revision"])
    return result
