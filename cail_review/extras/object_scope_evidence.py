from __future__ import annotations

import re

from cail_review.extras.object_scope_reader import name_ok
from cail_review.model import cached

CHANGES = """以下每项是合同的一段原文和同一段已存在的审查稿。请仅提取商品具体名称、设备型号、作品/软件/建设项目专名或明确服务项目身份发生替换的情形。排除金额数量、尺寸、年限、纯拼写纠错、当事方、义务人、地点、公司或描述风格。新旧只摘对应名词，不带数量、动词、‘名称为’等引导语。原文声称仅交付A并否认B，审查稿改为B也可提取。输出JSON {"changes":[[段号,"旧原文名词","新现稿名词"],...]}，空则空。"""

SOURCE = """核查线索是否暴露了原合同跨段标的物身份的实质性冲突。只在同一货物、同一订单品目、同一明示项目或同一应交付成果被约定为互斥的两个对象时认定。相邻清单行内容不同、工艺或独立配件、原料与成品、宣传用途、模板举例、可选替代或能力介绍都可以并存。某段仅说明供应商拥有某产品不足以证明要供它；应找实际约定与交易有约束力的正面条款。公司名、地名、价格、规格尺寸、年份、数量、措辞、履约责任分配等不在范围。只有两个具体名称不同且对立才报。输出JSON {"关系":"同一交易项互斥|可共存或不明","旧侧":[[段号,"该段中界定或履行此项的连续原句"]],"另一侧":[[段号,"该段中界定或履行同项的连续原句"]],"说明":"说明批次、交付义务及为何无法共存"}。每侧至多3处，只要直接约定的明文，不要把提及正确名称的所有段落都列上。标题仅在明确且唯一界定本项目时可用。不同具体品牌或型号需能判断是否指同一清单行。目标段应在其中一侧；若两种名称在同段用作否定或排除条款，仍须有在另一段的真正相反约定。"""

DUAL = """一名审查员认为两个原文段约定了同一清单项的互斥交易对象。逐字核查每一侧是否真的直接确认本合同要采购、加工、包装、验收或交付哪个特定货品、型号或项目；只描述品牌能力、谈判背景、示例、模板中的可选品类、相似物、另一批次或用途各异的两个零件，不算对应的约定。不同词若为同一品名的简称/全称，或仅是参数、尺寸、地点、年份、公司名，也不算。不要因为在一个合同内就认定关联。请返回 JSON {"定位成立":true或false,"说明":"两份引文各自约束的同一事项，以及差异是否在品名或交付对象本身"}。"""


def leads(pp, draft, cache):
    changed = [(p, t, draft[p]) for p, t in pp.items() if t != draft[p]]
    out = set()
    for j in range(0, len(changed), 8):
        batch = changed[j : j + 8]
        response = cached(CHANGES, {"原段与已审稿": batch}, cache).get("changes")
        if not isinstance(response, list):
            raise TypeError("Invalid review lead list")
        for r in response:
            if not isinstance(r, list) or len(r) != 3:
                continue
            p, a, b = r
            if (
                type(p) is int
                and p in {x[0] for x in batch}
                and name_ok(a)
                and name_ok(b)
                and a != b
                and a in pp[p]
                and b in draft[p]
                and any(b in t and i != p for i, t in pp.items())
            ):
                out.add((p, a, b))
    return out


def cited(values, pp):
    if not isinstance(values, list):
        return {}
    return {
        p: q
        for item in values
        if isinstance(item, list) and len(item) == 2
        for p, q in [item]
        if type(p) is int and p in pp and isinstance(q, str) and q.strip() and q in pp[p]
    }


PAIR = """独立读两段原文。请对每段分别定性：是否直接约定本次交易具体项目或交付物（含明确项目标题、清单行、装箱/交付、价款及验收对象），或者只描述公司能力、背景、可选产品、其他项目或配件。请特别注意：拥有某平台与必须向本合同相对方提供某平台是两回事。标题如为涵盖多类产品的模板，不能确定实际选择了哪类。最后判断两个段是否确实给同一交易品目规定了互斥的两个具体名字/型号，以及是否可能分别属于不同批次。输出 JSON {"第一段用途":"直接约定|背景或其他","第二段用途":"直接约定|背景或其他","同一交易标的身份互斥":true或false,"理由":"分别指出两段中具有约束力的措辞"}。"""


def refine(pp, draft, rows, cache):
    seeds = leads(pp, draft, cache)
    resolutions = {}
    for r in rows:
        if not r["confirmed"]:
            continue
        h = r["hit"]
        key = (h["p"], h["old"], h["new"])
        seeds.add(key)
        if r.get("source_bound"):
            resolutions[key] = r
    accepted = {}
    for p, a, b in sorted(seeds):
        # Ports, street directions and numbered addresses describe delivery
        # locations. Two named locations alone do not identify different goods.
        if all(re.search(r"(?:港|路[东西南北]|街道|\d+号)$", v) for v in (a, b)):
            continue
        evidence = cached(SOURCE, {"原文": list(pp.items()), "目标": p, "两种名称": [a, b]}, cache)
        x = cited(evidence.get("旧侧"), pp)
        y = cited(evidence.get("另一侧"), pp)
        if evidence.get("关系") != "同一交易项互斥" or p not in (x.keys() | y.keys()):
            continue
        reference = {}
        members = set()
        for i, quote in x.items():
            for j, other in y.items():
                if i == j:
                    continue
                check = cached(
                    DUAL,
                    {
                        "原文": list(pp.items()),
                        "两个争议段": [[j, other], [i, quote]],
                        "核查的品名": [b, a],
                    },
                    cache,
                )
                if check.get("定位成立") is not True:
                    continue
                pair = cached(PAIR, {"第一段": pp[i], "第二段": pp[j], "争议名词": [a, b]}, cache)
                if (
                    pair.get("第一段用途") == pair.get("第二段用途") == "直接约定"
                    and pair.get("同一交易标的身份互斥") is True
                ):
                    reference[f"{i}/{j}"] = {"context": check, "pair": pair}
                    members.update([i, j])
        if not members:
            continue
        hit = {
            "p": p,
            "q": next(i for i in sorted(members) if i != p),
            "old": a,
            "new": b,
        }
        item = {
            "hit": hit,
            "confirmed": True,
            "pids": sorted(members),
            "source_bound": False,
            "operative_evidence": evidence,
            "opposing_checks": reference,
        }
        if p in members and (p, a, b) in resolutions:
            r = resolutions[p, a, b]
            item.update(hit=r["hit"], source_bound=True, third=r["third"])
        accepted[p, a, b] = item
    return list(accepted.values())
