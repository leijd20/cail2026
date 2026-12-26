from __future__ import annotations

from functools import lru_cache
from pathlib import Path

AMBIGUOUS = (
    ("中止", "终止"),
    ("订金", "定金"),
    ("权力", "权利"),
    ("撤销", "解除"),
    ("有权", "无权"),
    ("必须", "无须"),
)


@lru_cache(maxsize=1)
def pronunciations():
    import json

    data = json.loads(Path(__file__).with_name("readings.json").read_bytes())
    return {c: set(v) for c, v in data.items()}


def matching_sound(original, new):
    """Allow a spelling substitution only when both characters share a reading."""
    if len(original) != len(new):
        raise ValueError("Expected equal-length character predictions")
    sounds = pronunciations()
    chars = list(original)
    for i, (src, tgt) in enumerate(zip(original, new)):
        if src == tgt or not (sounds.get(src, set()) & sounds.get(tgt, set())):
            continue
        left = max(0, i - 1)
        before = original[left : i + 2]
        after = original[left:i] + tgt + original[i + 1 : i + 2]
        if any((x in before and y in after) or (y in before and x in after) for x, y in AMBIGUOUS):
            continue
        chars[i] = tgt
    return "".join(chars)
