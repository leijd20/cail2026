from __future__ import annotations

import re
from collections import Counter, defaultdict

from cail_review.checks.identity_records import branch_alias, groups, parse
from cail_review.checks.judgment_pair import ordered as ordered_pair

PLAN = """你审查的是签约主体身份。合同已被分段修过，请解决当前仍在互相冲突的名称登记，而不是逐段分别改。资料给出了原合同、每条具名登记的原值与现值、候选名称编号。对同一签约方找出真正属于同一生效主体的全部登记行，使用在本份原合同中确有依据的一个名称。两方分开判断，并确保共同修复后的身份安排可执行。优先查实际的实名收款/盖章与当前签约主体有无明确绑定；仅项目所在地、学校场地、银行、经办人单位并不能证明其就是委托方。不同标段、签收代理、登记更名历史、分公司签章、联合体独立成员、母子公司区别必须保留。注意“如需变更应通知”不等于已经更名。不能从出现次数简单推出谁是真实主体。存在有效约定证明部分行是代理或历史记载时列为排除项。证据不足就不提案。输出 JSON {"groups":[{"owner":"角色原称","members":[当前应统一的登记序号整数],"choice":候选名称编号整数,"reason":"各行同一身份及选择依据","p":最有力的原文段号整数,"quote":"该段逐字连续原文"}]}。"""

BLIND = """请从原合同的剩余条款独立确认签约单位的身份。签约名称登记处有些被遮住了。原始实名付款账户、盖章备案、合同明文称谓与签署关系均可作证。不能仅凭学校场地、开票的银行、分包商、授权代理、集团上下属或业务范围就指认签约单位。如合同另有委托代收、继受、更名或不同标段，应先划清范围。不依赖常识猜名，不按登记出现次数投票。列出能被所给证据独立确认的角色和单位，无法确认则跳过。输出 JSON {"facts":[{"owner":"角色原称","choice":候选名称编号整数,"p":支持段号整数,"quote":"该段包含真实机构名称和适用关系的连续原文","reason":"具体身份关系"}]}。"""

REVIEW = """核对三份材料：原合同与两份备选逐段名称簿。两版仅在少数主体现行登记行有差异。按原文的履约安排、甲乙方、不同标段、生效日期与身份确认主体，分别读过两版。只有某版完整解决当前同一签约方自相矛盾的名称、没有令两方混同、没有把历史记录/不同标段/代理/分公司改成主签约方，且目标有原文事实支持时才选择。两版均有错、仅是合理的另一种名义、或不能判断则填不确定。特别注意事后修订稿也可能把其他段主体改反。输出 JSON {"choice":"A|B|不确定","p":决定选择的原合同段号,"quote":"此段内逐字连续证据","why":"说明两版比较的结果及能否与其他原始安排共存"}。"""


def number(x):
    if type(x) is int:
        return x
    if isinstance(x, str) and re.fullmatch("[0-9]{1,5}", x):
        return int(x)
    return None


def witness(r, pp):
    if not isinstance(r, dict):
        return False
    q = number(r.get("p"))
    s = r.get("quote")
    return q in pp and isinstance(s, str) and len(s.strip()) >= 4 and s in pp[q]


def masked(pp):
    result = dict(pp)
    by = defaultdict(list)
    for row in parse(pp):
        by[row["p"]].append(row)
    for p, rs in by.items():
        s = result[p]
        for row in sorted(rs, key=lambda r: -r["a"]):
            s = s[: row["a"]] + "〔已遮蔽〕" + s[row["b"] :]
        result[p] = s
    return result


def names_in_evidence(row, hidden, codes):
    target = codes.get(number(row.get("choice")))
    if not target or not witness(row, hidden):
        return False
    quote = row["quote"]
    if target in quote:
        # A bank's registration alone cannot establish the identity of one of its branches, or vice versa.
        longer = [v for v in codes.values() if v != target and target in v]
        for v in sorted(longer, key=len, reverse=True):
            quote = quote.replace(v, "〔其他主体〕")
        if target in quote:
            return True
    alias = branch_alias(target)
    if alias == target:
        return False
    # Only an explicit party-name declaration may supply this alternate spelling.
    if alias in codes.values():
        return False
    return bool(
        re.search(
            re.escape(row["owner"]) + r"\s*[:：]\s*" + re.escape(alias) + r"(?=[（(；;，,。\s]|$)",
            row["quote"],
        )
    )


def quorum(rows, target):
    hits = [r for r in rows if r["source"] == target]
    return (
        len({r["p"] for r in hits}) >= 2
        and len({r["use"] for r in hits}) > 1
        and len(hits)
        > max([0, *Counter(r["source"] for r in rows if r["source"] != target).values()])
    )


def patch_texts(cur, updates):
    by = defaultdict(list)
    for r in updates:
        by[r["p"]].append(r)
    result = {}
    for p, rs in by.items():
        s = cur[p]
        end = len(s)
        for r in sorted(rs, key=lambda v: -v["a"]):
            a, b = r["a"], r["b"]
            if b > end or s[a:b] != r["value"]:
                raise ValueError("Party record offsets do not match draft")
            s = s[:a] + r["target"] + s[b:]
            end = a
        result[p] = s
    return result


def evaluate(source, cur, ask, *, parallel_pool=None):
    pending, all_rows = groups(source, cur)
    out = {"pending": list(pending), "accepted": False}
    if not pending:
        return out
    ordered = [r for rs in all_rows.values() for r in rs]
    for i, r in enumerate(ordered, 1):
        r["i"] = i
    names = sorted({r["source"] for r in ordered if not r["source_blank"]})
    codes = {i: n for i, n in enumerate(names, 1)}
    table = [[r["i"], r["p"], r["owner"], r["use"], r["source"], r["value"]] for r in ordered]
    raw = {
        "原合同": list(source.items()),
        "候选名称": codes,
        "待解决角色": list(pending),
        "各处登记[序号,段号,角色,用途,原值,现值]": table,
    }
    hidden = masked(source)
    blind = {
        "原合同其他文字": list(hidden.items()),
        "角色": list(all_rows),
        "候选名称": codes,
    }
    independent = ordered_pair(ask, (PLAN, raw), (BLIND, blind), parallel_pool)
    plans = next(independent).get("groups")
    if not isinstance(plans, list):
        independent.close()
        return out
    out["plans"] = plans
    if not plans:
        independent.close()
        return out
    facts = next(independent).get("facts")
    if not isinstance(facts, list):
        facts = []
    out["facts"] = facts
    verified = []
    for owner, rows in pending.items():
        matches = [r for r in plans if isinstance(r, dict) and r.get("owner") == owner]
        if len(matches) != 1:
            continue
        v = matches[0]
        target = codes.get(number(v.get("choice")))
        ids = v.get("members")
        if not target or not witness(v, source) or not isinstance(ids, list) or not ids:
            continue
        keys = {number(n) for n in ids}
        if None in keys or len(keys) != len(ids) or not keys <= {r["i"] for r in rows}:
            continue
        members = [r for r in rows if r["i"] in keys]
        if len({r["value"] for r in members}) < 2:
            continue
        external = {
            codes.get(number(r.get("choice")))
            for r in facts
            if isinstance(r, dict)
            and r.get("owner") == owner
            and names_in_evidence(r, hidden, codes)
        }
        if external and external != {target}:
            continue
        if not external and not quorum(members, target):
            continue
        verified.append(
            {
                "owner": owner,
                "target": target,
                "members": members,
                "external": bool(external),
                "source_conflict": len(
                    {branch_alias(r["source"]) for r in members if not r["source_blank"]}
                )
                > 1,
            }
        )
    if not verified:
        return out
    out["eligible"] = [{**g, "members": [r["i"] for r in g["members"]]} for g in verified]
    fixed = {g["owner"]: g["target"] for g in verified}
    touched = {r["i"] for g in verified for r in g["members"]}
    for owner, rs in all_rows.items():
        used = {
            fixed[owner] if r["i"] in touched else r["value"]
            for r in rs
            if r["i"] in touched or not r["blank"]
        }
        if any(name in used for role, name in fixed.items() if role != owner):
            return out
    edits = [
        {**r, "target": g["target"]}
        for g in verified
        for r in g["members"]
        if branch_alias(r["value"]) != branch_alias(g["target"])
    ]
    if not edits:
        return out
    alt = {**cur, **patch_texts(cur, edits)}
    ps = sorted({r["p"] for r in ordered})
    ctx = {
        "原合同": list(source.items()),
        "其他现行条款": [[p, s] for p, s in cur.items() if p not in ps and s.strip()],
    }
    before = [[p, cur[p]] for p in ps]
    after = [[p, alt[p]] for p in ps]
    votes = []
    comparisons = ordered_pair(
        ask,
        (REVIEW, {**ctx, "A": after, "B": before}),
        (REVIEW, {**ctx, "A": before, "B": after}),
        parallel_pool,
    )
    for a, b, expected in ((after, before, "A"), (before, after, "B")):
        v = next(comparisons)
        votes.append(v)
        out["votes"] = votes
        if v.get("choice") != expected:
            return out
        if not witness(v, source):
            # Recheck attribution independently when the comparison quotes one of the drafts.
            check = ask(
                '你是合同引文核对员。独立判断哪版同时修正同一签约主体的全部问题，排除错误主体、代理或历史身份。列出最能验证选择的两条原始登记的编号；这两条须在同一角色名下且原值互斥，另列举为何最终名称能由其他事实确认。无法决定请选不确定。输出 JSON {"choice":"A|B|不确定","records":[两个原始登记编号],"why":"具体适用范围与身份依据"}。',
                {**ctx, "原登记": [row[:5] for row in table], "A": a, "B": b},
            )
            votes.append(check)
            evidence = check.get("records")
            if check.get("choice") != expected or not isinstance(evidence, list):
                return out
            refs = {number(x) for x in evidence}
            if len(refs) != 2 or not any(
                refs <= {r["i"] for r in g["members"]}
                and len({r["source"] for r in g["members"] if r["i"] in refs}) == 2
                for g in verified
            ):
                return out
    out["changes"] = {str(p): [cur[p], alt[p]] for p in {r["p"] for r in edits}}
    out.update(
        accepted=True,
        edits=edits,
        locations=[
            sorted({r["p"] for r in g["members"]}) for g in verified if g["source_conflict"]
        ],
    )
    return out
