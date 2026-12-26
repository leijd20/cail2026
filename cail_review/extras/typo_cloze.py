from __future__ import annotations

import re
from difflib import SequenceMatcher

from cail_review.checks.spelling_sound import AMBIGUOUS, pronunciations
from cail_review.extras.typo_reread import apply_ops, operations
from cail_review.model import cached

PROMPT = """还原中文合同校样中【空】遮住的短语。根据前后文重建最自然的原条文，保留合同约定，标点和词语都考虑。没有足够依据、存在多种自然写法时返回 null。你不知道原来或拟改的文字。仅输出 JSON {"word":"遮住的文字，或null"}。"""

READ_SOUND = """合同中【空】遮住一个汉字。给出原字的普通话拼音，请在不改变合同原意的前提下，根据字音及上下文写出唯一合适的字。有几种都讲得通则回答 null。只输出 JSON {"word":"一个汉字或null"}。"""


def spans(a, b):
    """Merge aligner's insert/delete pieces of a short transposition."""
    blocks = []
    for tag, i, j, u, v in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if (
            blocks
            and i - blocks[-1][1] <= 1
            and not re.search(r"[\s，。；、！？]", a[blocks[-1][1] : i])
        ):
            blocks[-1] = (blocks[-1][0], j, blocks[-1][2], v)
        else:
            blocks.append((i, j, u, v))
    return blocks


def compare(row, cache, *, use_sound=True):
    original = row["current"]
    alt = row["accepted"].get("residual")
    if not alt:
        return {"accepted": [], "final": original, "sound": original}
    records = []
    chosen = []
    phonetic = []
    for i, j, u, v in spans(original, alt):
        start, end = max(0, i - 1), min(len(original), j + 1)
        a = original[start:end]
        b = original[start:i] + alt[u:v] + original[j:end]
        if any((x in a and y in b) or (y in a and x in b) for x, y in AMBIGUOUS):
            continue
        masked = original[:start] + "【空】" + original[end:]
        response = cached(PROMPT, {"text": masked}, "typo-blind-cloze", cache)
        result = response.get("word")
        ok = isinstance(result, str) and result == b
        matched_sound = False
        old, new = original[i:j], alt[u:v]
        if use_sound and not ok and re.fullmatch("[一-龥]", old) and re.fullmatch("[一-龥]", new):
            source_sounds = pronunciations().get(old, set())
            if len(source_sounds) == 1 and source_sounds & pronunciations().get(new, set()):
                masked = original[:i] + "【空】" + original[j:]
                result = cached(
                    READ_SOUND,
                    {"text": masked, "pronunciation": next(iter(source_sounds))},
                    "typo-sound-cloze",
                    cache,
                )
                matched_sound = result.get("word") == new
        records.append(
            {
                "start": i,
                "end": j,
                "new": alt[u:v],
                "matched": ok,
                "sound_match": matched_sound,
            }
        )
        if ok:
            chosen.append((i, j, alt[u:v]))
        if ok or matched_sound:
            phonetic.append((i, j, alt[u:v]))
    final = apply_ops(original, chosen)
    preserved = set(operations(row["source"], original)) <= set(operations(row["source"], final))
    sound = apply_ops(original, phonetic)
    if not set(operations(row["source"], original)) <= set(operations(row["source"], sound)):
        sound = final if preserved else original
    return {
        "accepted": records,
        "final": final if preserved else original,
        "sound": sound,
        "baseline_edits_preserved": preserved,
    }
