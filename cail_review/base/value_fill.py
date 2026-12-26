from __future__ import annotations

import re

from cail_review.base.arith_gate import arith_gate


def insertion_point(quote, unit, allow_anchor=False):
    """Return (idx, kind) for the explicit position, or (None, reason)."""
    after, before = unit.get("insert_after"), unit.get("insert_before")
    if not after and not before and allow_anchor and unit.get("insert_anchor"):
        anchor = unit["insert_anchor"]
        n = quote.count(anchor)
        if n == 1:
            return quote.find(anchor) + len(anchor), "insert_anchor"
        return None, f"insert_anchor occurs {n} times"
    if after:
        n = quote.count(after)
        if n != 1:
            return None, f"insert_after occurs {n} times"
        return quote.find(after) + len(after), "insert_after"
    if before:
        n = quote.count(before)
        if n != 1:
            return None, f"insert_before occurs {n} times"
        return quote.find(before), "insert_before"
    return None, "missing explicit insert_after/insert_before"


def apply_replace_span(quote, idx, value, rep_span):
    """exactly one rep_span candidate within 8 chars after idx; else None (reject)."""
    pos = [m.start() for m in re.finditer(re.escape(rep_span), quote) if 0 <= m.start() - idx <= 8]
    if len(pos) != 1:
        return None
    at = pos[0]
    return quote[:at] + value + quote[at + len(rep_span) :], rep_span


PLACEHOLDER_RE = re.compile(
    r"\[待补\]|待定|另行|未约定|未明确|不详|另议|无数据|XXX|X{3,}|＿{2,}|\[\s*\]"
)

DELIMS = "：:、，,；;（(【[ \t\u3000"

NUM_UNIT_RE = re.compile(r"^([\d.,]+)\s*(元|台|个|人|件|套|吨|平方米|月|日)?$")


def _is_cjk(ch):
    return bool(ch) and "\u4e00" <= ch <= "\u9fff"


def assertion_reject(quote, value, final, idx, kind):
    """Return (category, reason) if the produced value/final must be dropped; else None."""
    if not value:
        return "empty_value", "empty value"
    if PLACEHOLDER_RE.search(value) or ("[待补]" in final and "[待补]" not in quote):
        return "placeholder", "placeholder leaked into value/final"
    if value in quote:
        return "duplicate", "value already occurs verbatim in the quote"
    if kind in ("insert_after", "insert_anchor", "insert_before"):
        prev = quote[idx - 1] if idx > 0 else ""
        nxt = quote[idx] if idx < len(quote) else ""
        if _is_cjk(prev) and _is_cjk(nxt) and prev not in DELIMS:
            window = quote[max(0, idx - 16) : idx]
            if (
                not re.search(r"[：:、，,；;（(【\[]$", window)
                and "：" not in window
                and ":" not in window
            ):
                return (
                    "illegal_position",
                    "insertion point cuts a Chinese phrase / no label before it",
                )
    m = NUM_UNIT_RE.match(value.strip())
    if m:
        try:
            n = float(m.group(1).replace(",", ""))
        except ValueError:
            n = None
        if n is not None and (n == 0 or (n <= 1 and value.strip() not in quote)):
            return "empty_value", f"non-informative numeric value {value!r}"
    return None


def plan_unit(u):
    rule = str(u.get("rule") or "")
    quote = u.get("quote") or ""
    rec = {
        "contract_id": u.get("contract_id"),
        "pid": u.get("pid"),
        "rule": rule,
        "slot": u.get("slot"),
        "missing": u.get("missing"),
    }
    if rule.startswith("V5") or u.get("r11_skip"):
        rec["status"] = "skipped_table"
        return rec
    if rule.startswith("V4"):
        pid = int(u.get("pid") or 0)
        hits = arith_gate({pid: quote}) if pid else []
        h = next((x for x in hits if x.get("pid") == pid), hits[0] if hits else None)
        rec["gate_hit"] = (
            {
                k: h.get(k)
                for k in (
                    "insert_after",
                    "insert_text",
                    "m_expected",
                    "rule",
                    "unit",
                    "derived",
                    "total",
                )
            }
            if h
            else None
        )
        rec["expected"] = u.get("insert_value")
        # the gate knows the true insertion anchor ('设施维护'); the unit anchor includes '人员'
        u2 = dict(u)
        if h and h.get("insert_after"):
            u2["insert_after"] = h["insert_after"]
        idx, kind = insertion_point(quote, u2, allow_anchor=True)
        rec["position"] = kind
        if h and idx is not None:
            value = u.get("insert_value") or h.get("insert_text") or ""
            rep_span = h.get("replace_span")
            replaced = None
            if rep_span:
                # exactly ONE candidate within 8 chars after insert_after; else reject
                # (never default to the first occurrence; a wrong replacement corrupts the paragraph).
                res = apply_replace_span(quote, idx, value, rep_span)
                if res is None:
                    rec.update(
                        status="rejected_ambiguous_span",
                        reason=f"replace_span {rep_span!r} has != 1 candidate "
                        f"within 8 chars after insert_after",
                    )
                    return rec
                final, replaced = res
            elif (
                quote[idx : idx + 2] == "人员"
                and value.endswith("人")
                and not value.endswith("人员")
            ):
                # backward-compatible fallback for an older gate output
                final = quote[:idx] + value + quote[idx + 2 :]
                replaced = "人员"
            else:
                final = quote[:idx] + value + quote[idx:]
            rej = assertion_reject(quote, value, final, idx, kind)
            if rej:
                rec.update(status="rejected_" + rej[0], reason=rej[1], value=value, inferred=False)
                return rec
            rec.update(
                status="filled_rule",
                value=value,
                final=final,
                inferred=False,
                m_expected=h.get("m_expected", 1.0),
                placeholder_replaced=replaced,
            )
        else:
            rec.update(status="rejected_no_position", reason=kind or "no gate hit")
        return rec
    # V1/V2/V3 and V7/V8: model units; position is explicit (insert_after/before OR replace_phrase)
    phrase = u.get("replace_phrase")
    if phrase:
        n = quote.count(phrase)
        if n != 1:
            rec.update(
                status="rejected_ambiguous_phrase",
                reason=f"replace_phrase {phrase!r} occurs {n} times",
            )
            return rec
        idx, kind = quote.find(phrase), "replace_phrase"
    else:
        idx, kind = insertion_point(quote, u)
        if idx is None:
            rec.update(status="rejected_no_position", reason=kind)
            return rec
    rec["position"] = kind
    return rec
