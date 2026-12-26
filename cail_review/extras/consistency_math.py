from __future__ import annotations

import re
from decimal import Decimal

NUMBER = re.compile(
    r"(?<![0-9.,])(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?(?:[%％]|[万亿](?=元))?(?![0-9.,])"
)


def number(s):
    if not isinstance(s, str):
        return None
    s = s.replace(",", "").replace("％", "%")
    scale = Decimal(1)
    for suffix, factor in (("%", Decimal("0.01")), ("万", 10000), ("亿", 100000000)):
        if s.endswith(suffix):
            scale = factor
            s = s[: -len(suffix)]
            break
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", s):
        return None
    return Decimal(s) * scale
