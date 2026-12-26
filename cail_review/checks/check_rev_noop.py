from __future__ import annotations

import re


def norm_ws(t: str | None) -> str:
    """归一化比较：去掉所有空白（含全角空格）。"""
    return re.sub(r"[\s\u3000]+", "", t or "")
