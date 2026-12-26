"""Retrieve evidence from other paragraphs in the same contract."""

import math
import re
from collections import Counter

BRACKET = re.compile(r"【([^【】\r\n]{2,45})】")

DESCRIPTOR = re.compile(
    r"邮箱|微信|地址|电话|规格|税率|比例|天数|时间|期限|日期|标准|范围|方式|类型|要求|参数|次数|开户|账号|材质|承担方|上限|金额|名称|计费|净重|编号"
)

CN = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]+")


def grams(s):
    return {
        word[i : i + n]
        for word in CN.findall(s.lower())
        for n in (1, 2, 3)
        for i in range(len(word) - n + 1)
    }


def ranked(pars, pid, label, local):
    # Context can be very long. Use overlapping windows; keep the best match per PID.
    chunks = {}
    for p, s in pars.items():
        if p == pid or not s.strip():
            continue
        chunks[p] = [(k, s[k : k + 285]) for k in range(0, len(s), 210)]
    df = Counter(
        g for windows in chunks.values() for g in set.union(*(grams(w) for _, w in windows))
    )
    weight = {g: math.log(1 + (len(chunks) + 1) / (df[g] + 1)) * len(g) for g in df}
    main, near = grams(label), grams(local)
    ranked_rows = []
    for p, windows in chunks.items():
        best = None
        for start, w in windows:
            seq = grams(w)
            score = (
                sum(weight[g] for g in sorted(seq & main))
                + 0.22 * sum(weight[g] for g in sorted(seq & near))
            ) / (len(seq) + 15) ** 0.25
            if best is None or score > best[0]:
                best = (score, p, start, w)
        ranked_rows.append(best)
    return [[p, w] for _, p, _, w in sorted(ranked_rows, key=lambda v: (-v[0], v[1]))[:8]]
