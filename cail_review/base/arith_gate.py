from __future__ import annotations

from cail_review.base.arith_closure_people import detect_people_sum


def arith_gate(paras: dict[int, str]) -> list[dict]:
    """返回算术可推导的缺失值候选（0 模型；无 gold / 无 contract id）。"""
    out: list[dict] = []
    for c in detect_people_sum(paras):
        out.append(
            {
                "pid": int(c["pid"]),
                "insert_after": c["insert_after"],
                "insert_text": c["insert_text"],
                "replace_span": c.get("replace_span"),
                "m_expected": 1.0,
                "rule": "people_sum",
                "missing": "岗位人数",
                "total": c["total"],
                "known_parts": c["known_parts"],
                "derived": c["derived"],
                "unit": c["unit"],
                "evidence": c["evidence"],
            }
        )
    return out
