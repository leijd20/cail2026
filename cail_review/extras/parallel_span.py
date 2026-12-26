from __future__ import annotations

import re

GAP = re.compile(r"【[^【】\n]{0,28}】|_{2,}|〔待[填补][^〕]{0,12}〕")

FILLED = re.compile(r"【\s*[零〇一二三四五六七八九十百千万两\d.,％%年月日元倍次\s]+\s*】")

PUNCT = str.maketrans({":": "：", ",": "，", ";": "；", "(": "（", ")": "）", "%": "％"})


def normalized(raw):
    offsets = [i for i, c in enumerate(raw) if not c.isspace()]
    return "".join(raw[i] for i in offsets).translate(PUNCT), offsets


def width(a, i, b, j, step):
    n = 0
    while 0 <= i < len(a) and 0 <= j < len(b) and a[i] == b[j]:
        i += step
        j += step
        n += 1
    return n
