from __future__ import annotations

import re

from cail_review.extras.object_scope import FIND, MASKED, REFUTE
from cail_review.model import cached

INVENTORY = """列合同中真正约定的产品、工程、服务项目、交付成品或具体设备型号。只列直接定义或反复明确同一对象名称的少数原文段。以可直接引用的短名词或型号为值。多项采购或不同批次须分别标明，标题若只是宽泛模板不要列。排除公司、个人、价格、尺寸、日期、地址、抽象权利义务。返回 {"items":[[段号,"原文中的对象名","对应的物料行或具体用途"],...]}，最多12项。"""

LOCAL = """阅读局部条款，找同一已经确定的货物、工程或项目的具体名称或整机型号被写成另一种实际物品或项目之处。每个局部段完全可能正确。配件原料、冷藏工具、衬料、项目模块、引述标准、多批次并列、合法替代、以前项目及示例各自有用途。同一件商品的规格、尺寸、年份、数量或权责条款差异不作为换品名。标题模板罗列并不保证实际成交所有物品。列表中正确的商品或项目本身也可能是误植，须看局部的相反原文。若存在直接对立的两处，给出局部p及参照q，两侧各逐字只摘商品种类、项目专名或完整设备型号；绝不能抄列名、数量、计量单位、完整句子、条款动作、括号说明、另造合并名称。返回 JSON {"items":[{"p":局部段号,"a":"局部名词","q":参照段号,"b":"参照名词","事项":"说明两段为什么说的是同一个履约对象"}]}。不确定则不列。"""

BIND = """逐一处理列出的线索。从全合同判断它们是否真在直接约束同一具体履约标的的身份。先找能同时成立的原文解释，再判断是否确有错误。只有字面明确的产品品名、单一项目专名、设备型号或具体交付成果身份才能进入结果。公司、地点（含地址、港口）、金额、年份、数量尺寸、标准等级、人员、费用承担、否定/取消义务、权责范围与单纯错字一律排除。每一条须给两个能用于名称替换且地位对称的最小名词片段，不能包含数量单位或合同动作，如“退还”“产品名称为”。选择最可能误用的原段p和相反原段q。允许选择线索外明确给出同一物品准确称谓的出处。带品牌或修饰语时选同等精度、能够直接换入原句的名称。若包装标准、分项、历史资料、附件或变更可以解释该差异则排除。明确不同的环节在分别针对同一货物作规定时(如购买与包装)，不能仅因环节不同就排除。输出 {"items":[{"p":整数,"old":"p中错误名词原文","q":整数,"new":"q中正确名词原文","kind":"品名|项目专名|设备型号|成果名称","why":"两个原文出处和互斥的相关事实"}]}。只返回通过的线索。"""

BAD = re.compile(
    r"[：:。；;，,\n]|(?:合同项下|乙方|甲方|应当|不得|准予|适用于|提供给|确认所交|[应须]在|(?:名称|型号|材料|产品)为|合同总价|有限公司|分公司|街道|办公室$|港口$|[0-9]\s*(?:千克|kg|斤|公斤|毫[升米]|厘米|立方米|件|吨|台|箱|袋|块|辆|元|%|日内|个工作日)|\d+\s*[×xX]\s*\d+|^\d+(?:\.\d+)?$)",
    re.IGNORECASE,
)


def name_ok(s):
    return (
        isinstance(s, str)
        and 1 < len(s.strip()) <= 55
        and not BAD.search(s)
        and re.search(r"[\u3400-\u9fffA-Za-z]", s)
    )


def candidates(pp, cache):
    source = list(pp.items())
    root = cached(INVENTORY, {"合同": source}, cache).get("items")
    if not isinstance(root, list):
        raise TypeError("Invalid inventory")
    refs = [
        (p, v, role)
        for row in root
        if isinstance(row, list) and len(row) == 3
        for p, v, role in [row]
        if type(p) is int and p in pp and name_ok(v) and v in pp[p] and isinstance(role, str)
    ]
    proposals = []
    for j in range(0, len(source), 18):
        region = source[j : j + 18]
        if not any(t.strip() for _, t in region):
            continue
        if not refs:
            break
        items = cached(
            LOCAL,
            {
                "核心段落": [(p, v, role, pp[p]) for p, v, role in refs],
                "核对段落": region,
            },
            cache,
        ).get("items")
        if not isinstance(items, list):
            raise TypeError("Invalid window results")
        for h in items:
            if not isinstance(h, dict):
                continue
            p, q = h.get("p"), h.get("q")
            if type(p) is int and type(q) is int and p in dict(region) and q in pp and q != p:
                proposals.append((p, q))
    wide = cached(FIND, {"原合同": source}, cache).get("items")
    if not isinstance(wide, list):
        raise TypeError("Invalid full-document results")
    for h in wide:
        if not isinstance(h, dict):
            continue
        p, q = h.get("p"), h.get("q")
        if type(p) is int and type(q) is int and p in pp and q in pp and p != q:
            proposals.append((p, q))
    return sorted({tuple(sorted(pair)) for pair in proposals})


def one(pp, cache):
    pairs = candidates(pp, cache)
    source = list(pp.items())
    out = {}
    for j in range(0, len(pairs), 4):
        focus = pairs[j : j + 4]
        rows = cached(BIND, {"原合同": source, "待验证段对": focus}, cache).get("items")
        if not isinstance(rows, list):
            raise TypeError("Missing name bindings")
        for hit in rows:
            if not isinstance(hit, dict):
                continue
            p, q = hit.get("p"), hit.get("q")
            old, new = hit.get("old"), hit.get("new")
            if type(p) is not int or type(q) is not int or p not in pp or q not in pp or p == q:
                continue
            if p not in {i for pair in focus for i in pair} or hit.get("kind") not in {
                "品名",
                "项目专名",
                "设备型号",
                "成果名称",
            }:
                continue
            if (
                not name_ok(old)
                or not name_ok(new)
                or old not in pp[p]
                or new not in pp[q]
                or old == new
            ):
                continue
            k = (p, old, q, new)
            if k in out:
                continue
            verdict = cached(
                REFUTE, {"原合同": source, "需区分的字段": [[q, new], [p, old]]}, cache
            )
            ids = verdict.get("定位")
            ps = (
                sorted(
                    {
                        i
                        for i in ids
                        if type(i) is int and i in pp and (old in pp[i] or new in pp[i])
                    }
                )
                if isinstance(ids, list)
                else []
            )
            ok = verdict.get("关系") == "同项互斥" and p in ps and q in ps
            r = {"hit": hit, "verdict": verdict, "pids": ps, "confirmed": ok}
            if ok:
                mask = {**pp, p: pp[p].replace(old, "【对象】")}
                guess = cached(MASKED, {"核对段号": p, "全文": list(mask.items())}, cache)
                s, quote = guess.get("出处"), guess.get("引文")
                v = guess.get("值")
                r["masked"] = guess
                r["source_bound"] = (
                    v == new
                    and type(s) is int
                    and s in pp
                    and s != p
                    and isinstance(quote, str)
                    and new in quote
                    and quote in pp[s]
                )
            out[k] = r
    return list(out.values())
