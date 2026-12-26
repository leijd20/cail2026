"""Ordered deterministic passes from the adjudicated draft to the competition output."""

from __future__ import annotations

from .extras import (
    added_duties,
    conflict_members,
    handover_fields,
    linked_charges,
    notice_channels,
    obligation_links,
    outline_links,
    rate_basis,
    receivable_guard,
    rent_cure,
    rent_preconditions,
    return_terms,
)
from .rules import (
    client_terms,
    closing_checks,
    concise_fields,
    draft_cleanup,
    duration_review,
    duty_alignment,
    duty_checks,
    event_deadlines,
    field_blocks,
    form_review,
    implicit_fields,
    inline_terms,
    notice_periods,
    paired_terms,
    remaining_terms,
    rematch,
    specification_fields,
    stance_backend,
    term_integrity,
)
from .schema import parse_contract, validate_submission


def linked_fees(doc, pp, packet):
    draft, proof = linked_charges.apply(doc["contract_id"], pp, packet, doc.get("review_party"))
    if set(proof) == {"monthly", "daily"} and len(proof["daily"]) == 1:
        _, monthly_pid = proof["daily"][0]
        if proof["monthly"] == [monthly_pid]:
            return draft
    return packet


def complete_form(cid, pp, draft):
    # The form exporter wrote new rows in schema order. Later passes preserve
    # the key order of existing rows, which affects the byte-level ZIP digest.
    existing = {r["location"][0][0] for r in draft["revision"]}
    out = rematch.apply_form_completion(cid, pp, draft)
    keys = ("contract_id", "location", "error_types", "original_text", "correct_answer")
    return {
        **out,
        "revision": [
            row if row["location"][0][0] in existing else {k: row[k] for k in keys}
            for row in out["revision"]
        ],
    }


def finish(doc, draft):
    """Preserve the order of dependent edits. Only this contract can supply evidence."""
    cid = doc["contract_id"]
    party = doc["review_party"]
    pp = parse_contract(doc)
    validate_submission([doc], draft["localization"], draft["revision"])
    for fn in (
        complete_form,
        rematch.apply_final_reconciliation,
        term_integrity.add_terms,
        event_deadlines.add_deadlines,
        duty_checks.apply_checks,
        field_blocks.apply_blocks,
        closing_checks.apply_closing,
        draft_cleanup.apply_cleanup,
        notice_periods.apply_periods,
        concise_fields.apply_concise,
        form_review.apply_review,
        inline_terms.apply_terms,
        paired_terms.apply_pairs,
        duty_alignment.apply_alignment,
        remaining_terms.apply_remaining,
        implicit_fields.apply_implicit,
        specification_fields.apply_specs,
        client_terms.preserve,
        duration_review.enrich,
    ):
        kwargs = (
            {"party": party}
            if fn
            in (draft_cleanup.apply_cleanup, duty_alignment.apply_alignment, client_terms.preserve)
            else {}
        )
        draft = fn(cid, pp, draft, **kwargs)
    draft = stance_backend.resolve(doc, draft)
    draft = conflict_members.review(cid, pp, draft)
    draft = receivable_guard.review(cid, pp, draft, party=party)
    draft = handover_fields.review(cid, pp, draft)
    draft = notice_channels.review(cid, pp, draft)
    for stage in (added_duties, return_terms, rate_basis):
        draft, _ = stage.review(doc, pp, draft)
    draft = linked_fees(doc, pp, draft)
    for stage in (rent_preconditions, rent_cure, obligation_links, outline_links):
        draft, _ = stage.review(doc, pp, draft)
    validate_submission([doc], draft["localization"], draft["revision"])
    return draft
