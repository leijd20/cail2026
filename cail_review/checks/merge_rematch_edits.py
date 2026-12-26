from __future__ import annotations

import re
from difflib import SequenceMatcher

from cail_review.checks.spelling_sound import matching_sound

PROTECTED_CHARACTERS = frozenset(
    "甲乙丙丁〇零一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟萬億"
    "年月日元圆角分须需免不无应"
)


def source_span(text, quote):
    """Match one literal quote; allow only horizontal-space equivalence on retry."""
    first = text.find(quote)
    if first >= 0:
        if text.find(quote, first + 1) < 0:
            return first, first + len(quote)
        return None
    parts = re.split(r"([^\S\r\n]+)", quote)
    if len(parts) == 1:
        return None
    pattern = "".join(r"[^\S\r\n]+" if i % 2 else re.escape(s) for i, s in enumerate(parts))
    # Look ahead to include overlapping occurrences. Exclude leading/trailing white
    # space from this fallback: otherwise a single multi-space run is ambiguous.
    if not parts[0] or not parts[-1]:
        return None
    hits = re.finditer("(?=(" + pattern + "))", text)
    match = next(hits, None)
    if match and next(hits, None) is None:
        return match.span(1)
    return None


def hunks(original, changed, offset=0):
    return [
        (i + offset, j + offset, changed[k:l])
        for tag, i, j, k, l in SequenceMatcher(
            None, original, changed, autojunk=False
        ).get_opcodes()
        if tag != "equal"
    ]


def touches(a, b):
    i, j, _ = a
    k, l, _ = b
    if i == j:
        return k <= i <= l
    if k == l:
        return i <= k <= j
    return i < l and k < j


def merge_quoted_edit(source, current, old, new):
    """Return a copied edit or None if any new hunk conflicts with previous work."""
    if not old.strip() or old == new or max(map(len, (source, current, old, new))) > 2048:
        return None
    span = source_span(source, old)
    if span is None:
        return None
    start, end = span
    prior = hunks(source, current)
    delta = []
    for edit in hunks(source[start:end], new, start):
        if edit in prior:
            continue
        if any(touches(edit, other) for other in prior):
            return None
        delta.append(edit)
    if not delta:
        return None
    result = source
    for i, j, replacement in sorted([*prior, *delta], reverse=True):
        result = result[:i] + replacement + result[j:]
    return result if result.strip() and result not in (source, current) else None


def spelling_merge(source, current, old, new):
    """Recover up to two homophonic substitutions and preserve the current spacing."""
    result = merge_quoted_edit(source, current, old, new)
    if result is None:
        return None
    positions = [i for i, ch in enumerate(current) if not ch.isspace()]
    before = "".join(current[i] for i in positions)
    after = "".join(result.split())
    if len(before) != len(after):
        return None
    edits = [(i, b) for i, (a, b) in enumerate(zip(before, after)) if a != b]
    if (
        not 1 <= len(edits) <= 2
        or any(before[i] in PROTECTED_CHARACTERS or b in PROTECTED_CHARACTERS for i, b in edits)
        or matching_sound(before, after) != after
    ):
        return None
    chars = list(current)
    for offset, char in edits:
        chars[positions[offset]] = char
    return "".join(chars)
