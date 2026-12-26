from __future__ import annotations

from collections import defaultdict

from cail_review.schema import intervals


def typed(loc):
    flags = defaultdict(set)
    for row in loc:
        if row["error_type"]:
            for a, b in row["location"]:
                for p in range(a, b + 1):
                    flags[row["contract_id"], p].add(row["error_type"])
    return flags


def apply_review(contracts, loc, rev, drop, *, mixed_only=False):
    rejected = {tuple(k.rsplit("/", 1)) for k in drop}
    active_types = typed(loc)
    for cid, pid in rejected:
        types = active_types.get((cid, int(pid)), set())
        if "stance" not in types or (len(types) > 1) != mixed_only:
            raise ValueError(f"Target outside the selected stance scope {cid}/{pid}")
    out = []
    seen = set()
    for row in loc:
        if row["error_type"] == "stance":
            old = [p for a, b in row["location"] for p in range(a, b + 1)]
            keep = [p for p in old if (row["contract_id"], str(p)) not in rejected]
            if not keep:
                continue
            if keep != old:
                row = dict(row, location=intervals(keep))
        key = (
            row["contract_id"],
            row["error_type"],
            tuple(map(tuple, row["location"] or [])),
        )
        if key not in seen:
            out.append(row)
            seen.add(key)
    covered = {r["contract_id"] for r in out}
    out.extend(
        {"contract_id": c["contract_id"], "location": [], "error_type": None}
        for c in contracts
        if c["contract_id"] not in covered
    )
    revisions = []
    for row in rev:
        if not row["location"]:
            continue
        key = row["contract_id"], str(row["location"][0][0])
        if key not in rejected:
            revisions.append(row)
        elif mixed_only:
            remaining = [t for t in row["error_types"] if t != "stance"]
            if not remaining:
                raise ValueError(f"Mixed revision has no remaining type {key}")
            # Null is a stance-only decision. Omitting it preserves the original paragraph.
            if row["correct_answer"] is not None:
                revisions.append(dict(row, error_types=remaining))
    return out, revisions
