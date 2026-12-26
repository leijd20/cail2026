from __future__ import annotations

import re

from cail_review.base import slots

P_RE = re.compile(r'<p id="(\d+)">(.*?)</p>', re.S)


def parse(ctx: str) -> dict[int, str]:
    return {int(m.group(1)): m.group(2) for m in P_RE.finditer(ctx)}


def detect(contract: dict) -> list[dict]:
    cid = contract["contract_id"]
    paras = parse(contract.get("context") or "")
    units = slots.info_block_units(paras)
    out = []
    for u in units:
        if not (u.get("present") and u.get("missing")):
            continue
        out.append(
            {
                "contract_id": cid,
                "location": [[int(u["header_pid"]), int(u["header_pid"])]],
                "error_type": "missing_element",
                "tier": "V4",
                "block_noun": u.get("slot"),
                "present": u.get("present"),
                "missing": u.get("missing"),
                "splice_pid": int(u.get("splice_pid") or u["header_pid"]),
                "block_pids": u.get("block_pids"),
                "subfield_pids": u.get("subfield_pids"),
                "inline": bool(u.get("inline")),
                "evidence_quote": (u.get("header_text") or "")[:200],
                # quote_full：完整块原文（R11/value_fill 用它或 --contracts 重读，不得用截断 evidence_quote 当 final）
                "quote_full": "\n".join(
                    f"[{p}] {paras[p]}"
                    for p in (u.get("block_pids") or u.get("pids") or [])
                    if p in paras
                ),
            }
        )
    return out
