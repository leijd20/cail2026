from __future__ import annotations

import re

NUMBER = r"(?:\d+(?:\.\d+)?|[零〇一二三四五六七八九十百千万两]{1,7})"

QUANTITY = re.compile(
    rf"(?<![\d.]){NUMBER}(?:个工作日|工作日|个自然日|自然日|个月|小时|分钟|日|天|周|%|％|‰|万元|元|倍|次)(?:以[内上下]|内)?"
)

TYPE = re.compile(
    r"(?:个工作日|工作日|个自然日|自然日|个月|小时|分钟|日|天|周|%|％|‰|万元|元|倍|次)(?:以[内上下]|内)?$"
)


def legal_units(s):
    for m in QUANTITY.finditer(s):
        start, end = m.span()
        value = m[0]
        if (
            "年" in s[max(0, start - 4) : start]
            and "月" in s[max(0, start - 3) : start]
            and value.endswith("日")
        ):
            continue
        if start and s[start - 1] in "第*.0123456789":
            continue
        unit = TYPE.search(value)
        yield start, end, unit.start() + start, value
