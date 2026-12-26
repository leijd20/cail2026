from __future__ import annotations

import re

CJK_DIGIT = {
    "零": 0,
    "〇": 0,
    "壹": 1,
    "一": 1,
    "贰": 2,
    "二": 2,
    "两": 2,
    "叁": 3,
    "三": 3,
    "肆": 4,
    "四": 4,
    "伍": 5,
    "五": 5,
    "陆": 6,
    "六": 6,
    "柒": 7,
    "七": 7,
    "捌": 8,
    "八": 8,
    "玖": 9,
    "九": 9,
}

CJK_SMALL_UNIT = {"拾": 10, "十": 10, "佰": 100, "百": 100, "仟": 1000, "千": 1000}

CJK_BIG_UNIT = {"万": 10_000, "亿": 100_000_000}


def parse_chinese_amount(text: str) -> int | None:
    """Parse Chinese uppercase RMB amount (e.g. 陆仟捌佰伍拾贰万柒仟叁佰元整) to yuan."""
    if not text:
        return None
    s = text.strip()
    if not re.search(r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]", s):
        return None
    total = 0
    section = 0
    number = 0
    int_part = 0
    jiao = 0
    fen = 0
    seen = False
    for ch in s:
        if ch in CJK_DIGIT:
            number = CJK_DIGIT[ch]
            seen = True
        elif ch in CJK_SMALL_UNIT:
            section += (number if number else 1) * CJK_SMALL_UNIT[ch]
            number = 0
            seen = True
        elif ch in CJK_BIG_UNIT:
            section += number
            amount = section or 1
            total += amount * CJK_BIG_UNIT[ch]
            section = 0
            number = 0
            seen = True
        elif ch in "元圆":
            int_part = total + section + number
            total = 0
            section = 0
            number = 0
            seen = True
        elif ch == "角":
            jiao = number
            number = 0
            seen = True
        elif ch == "分":
            fen = number
            number = 0
            seen = True
        elif ch in "整正":
            break
        elif ch == "零":
            seen = True
            continue
        else:
            # any other character (e.g. 人民币 prefix) is ignored
            continue
    if not seen:
        return None
    if int_part == 0 and (jiao or fen):
        return None
    return int_part + round(jiao / 10) + round(fen / 100)
