from __future__ import annotations

from cail_review.rules import party_venue, stance_completion
from cail_review.schema import parse_contract


def resolve(contract, packet):
    cid = contract["contract_id"]
    pp = parse_contract(contract)
    party = contract.get("review_party")
    placed = party_venue.review(cid, pp, packet, party=party)
    return stance_completion.review(cid, pp, placed, party=party)
