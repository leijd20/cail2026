from __future__ import annotations

CN_DIGIT = {
    "零": 0,
    "〇": 0,
    "壹": 1,
    "贰": 2,
    "叁": 3,
    "肆": 4,
    "伍": 5,
    "陆": 6,
    "柒": 7,
    "捌": 8,
    "玖": 9,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

CN_UNIT = {"拾": 10, "十": 10, "佰": 100, "百": 100, "仟": 1000, "千": 1000}


def cn_amount(s: str) -> float | None:
    s = s.replace("元", "").replace("整", "")
    total = section = num = 0.0
    for ch in s:
        if ch in CN_DIGIT:
            num = CN_DIGIT[ch]
        elif ch in CN_UNIT:
            section += (num or 1) * CN_UNIT[ch]
            num = 0
        elif ch == "万":
            section = (section + num) * 10000
            total += section
            section, num = 0.0, 0.0
        elif ch == "亿":
            total = (total + section + num) * 100000000
            section, num = 0.0, 0.0
    val = total + section + num
    return val or None
