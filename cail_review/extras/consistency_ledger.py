from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from cail_review.base.textutil import parse_chinese_amount
from cail_review.extras.consistency_math import NUMBER, number

CAP = r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+(?:[元圆](?:整|正|[零壹贰叁肆伍陆柒捌玖角分]+)?)"

TOKEN = re.compile(CAP + "|" + NUMBER.pattern)


def magnitude(token):
    if not isinstance(token, str):
        return None
    if re.fullmatch(CAP, token):
        if "角" in token or "分" in token:
            return None
        v = parse_chinese_amount(token)
        return Decimal(str(v)) if v is not None else None
    return number(token)


def compact(text):
    return "".join(text.split())


def numbered(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch("[0-9]+", value.strip()):
        return int(value)
    return None


def derive(steps, orig, *, recover_original=False):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 20:
        return None
    vals = {}
    cent = Decimal(".01")
    for i, step in enumerate(steps):
        if not isinstance(step, list) or len(step) < 2:
            return None
        op = step[0]
        args = []
        sources = []
        for arg in step[1:]:
            if isinstance(arg, str) and arg in vals:
                v, refs = vals[arg]
                sources.extend(refs)
            elif isinstance(arg, list) and len(arg) == 3:
                p, q, t = arg
                p = numbered(p)
                if p not in orig or not isinstance(q, str) or not isinstance(t, str):
                    return None
                q = compact(q)
                tokens = [m.group().replace(",", "") for m in TOKEN.finditer(q)]
                if len(q) < 2 or q not in compact(orig[p]) or tokens.count(t.replace(",", "")) != 1:
                    return None
                v = magnitude(t)
                sources.append((p, q, t))
                if v is None:
                    return None
            else:
                return None
            args.append(v)
        if recover_original and op == "copy" and len(args) == 1:
            v = args[0]
        elif (
            recover_original
            and op == "gross_from_tax"
            and len(args) == 2
            and 0 < args[1] < 1
            and sources[-1][2].endswith(("%", "％"))
        ):
            v = args[0] * (1 + args[1]) / args[1]
        elif op == "add" and len(args) >= 2:
            v = sum(args)
        elif op == "mul" and len(args) >= 2:
            v = Decimal(1)
            for x in args:
                v *= x
        elif op == "sub" and len(args) == 2:
            v = args[0] - args[1]
        elif op == "div" and len(args) == 2 and args[1] > 0:
            v = args[0] / args[1]
        elif (
            op in ("net", "tax")
            and len(args) == 2
            and 0 < args[1] < 1
            and sources[-1][2].endswith(("%", "％"))
        ):
            net = (args[0] / (1 + args[1])).quantize(cent, rounding=ROUND_HALF_UP)
            v = net if op == "net" else args[0] - net
        elif op == "annual" and len(args) == 1 and any("月" in q for _, q, _ in sources):
            v = args[0] * 12
        elif op == "monthly" and len(args) == 1 and any("年" in q for _, q, _ in sources):
            v = args[0] / 12
        elif op == "cents" and len(args) == 1:
            v = args[0].quantize(cent, rounding=ROUND_HALF_UP)
        else:
            return None
        if not v.is_finite() or abs(v) > Decimal("1e16"):
            return None
        vals[f"v{i}"] = (v, sources)
    return vals
