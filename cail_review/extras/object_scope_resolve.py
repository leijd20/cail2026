from __future__ import annotations

from cail_review.extras.object_scope_reader import name_ok
from cail_review.model import cached

RECOVER = """目标段和相反段的品名、设备型号或项目名称均被遮去。请根据其余未被遮去的原文，恢复本次指定段的名词。必须是针对同一品目、同一标段、同一环节已有定义或取得交叉印证的文字。同一合同中的不同产品、配件和材料可以并存，不能靠常识或字面搭配猜测。当目标是某一大类时不窄化为某个具体子品种，原文能分清品牌全称与简称时尽量与此处行文匹配。返回 JSON {"值":"可直接放入的原文连续名词","出处":段号,"引文":"在未遮挡的第三处逐字连续引文","说明":"指出确认属于同一个清单行、交付事件或用途的依据"}，不足时值为空。"""

CHALLENGE = """合同的两个段落可能约定了同一个品名，也可能一边是配件、原料、列举、品牌/品种、备选或并列项。核对两份原始段以及第三处引文是否给出同一具体标的。只有从全合同能确定指定原有字段与第三处的哪种具体对象对应，以及替换可以完整纠正该处身份且不丢失数量、型号细节、等级、动作或现有修订时，才允许。词组应当可以原位互换，必要的动词和名词后缀都要保留。返回 {"允许":true或false,"属于同一标的的直接原段":[段号],"理由":"列出可审计的对应依据"}。"""


def enrich(pp, rows, cache):
    result = []
    for row in rows:
        if not row["confirmed"]:
            continue
        h = row["hit"]
        p, q = h["p"], h["q"]
        a, b = h["old"], h["new"]
        masked = {
            p: pp[p].replace(a, "【该处标的】"),
            q: pp[q].replace(b, "【该处标的】"),
        }
        witnesses = {i: t for i, t in pp.items() if i not in (p, q)}
        for target, old, other in ((p, a, q), (q, b, p)):
            res = {
                **row,
                "hit": {
                    **h,
                    "p": target,
                    "old": old,
                    "new": b if target == p else a,
                    "q": other,
                },
                "source_bound": False,
                "third": None,
            }
            guess = cached(
                RECOVER,
                {
                    "待补的条款": masked[target],
                    "另一条对读条款": masked[other],
                    "出处只能选此表，键为出处编号": list(witnesses.items()),
                },
                cache,
            )
            v, s, quote = guess.get("值"), guess.get("出处"), guess.get("引文")
            if isinstance(quote, str) and isinstance(v, str) and v and len(quote.strip()) > len(v):
                matches = [i for i, t in witnesses.items() if quote in t and v in quote]
                if len(matches) == 1:
                    s = matches[0]
            res["masked_pair_lookup"] = guess
            if (
                name_ok(v)
                and v != old
                and type(s) is int
                and s in pp
                and s not in (p, q)
                and isinstance(quote, str)
                and quote in pp[s]
                and v in quote
                and v not in old
                and old not in v
            ):
                third = cached(
                    CHALLENGE,
                    {
                        "原文": list(pp.items()),
                        "拟改单元": [target, old, v],
                        "冲突对方段": other,
                        "独立出处": [s, quote],
                    },
                    cache,
                )
                ps = third.get("属于同一标的的直接原段")
                if third.get("允许") is True and isinstance(ps, list) and s in ps and target in ps:
                    res["source_bound"] = True
                    res["hit"]["new"] = v
                    # The package writer also checks that this independent binding
                    # still exists after the baseline's revisions.
                    res["hit"]["q"] = s
                    res["third"] = {
                        "source": s,
                        "quote": quote,
                        "guess": guess,
                        "check": third,
                    }
            result.append(res)
    return result
