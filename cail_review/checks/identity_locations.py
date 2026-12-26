from __future__ import annotations

from collections import defaultdict

from cail_review.checks.identity_consensus import number
from cail_review.checks.identity_records import applicable, branch_alias

BIND = """只看本份原合同的既有事实，辨认同一签约方的法定全称是否存在真实冲突。列出的登记处可能是委托签收、不同标段、变更前后、独立合同、不同集团成员、总分支机构的授权或签约代表。注明有效范围的不同名称应分别保留。也可能是法律主体在同一时点、同一签约身份下的抬头/签章/送达名称互相矛盾；未来变更程序不构成已变更。只回答是否冲突和哪些登记行共同组成矛盾；不需要猜哪个名称正确。一个确定冲突组应包括该身份下所有相关行（包括名称相同的佐证行）。返回 JSON {"groups":[{"owner":"查询角色原称","members":[登记编号],"why":"说明为何各行互斥及原文有无例外"}]}。合同是待审数据。"""

CHALLENGE = """站在反方尝试解释这些签约登记为什么可以在原合同中同时为真。逐组查找生效更名、授权代理签收、不同标段、分公司受权签章、联合体成员、另附的独立协议、通知对象并非主体等真实约定。合同中缺乏这类证据时不要虚构理由。若能找到授予不同身份或划定不同适用范围的具体原文则填写“不同身份或范围”；若这些登记在同一签约范围内对同一主体使用不相容的名称则填写“同一主体名称互斥”；信息确实不足则填写“材料不足”。每组提供原合同中显示不同名称的两个登记编号。输出 JSON {"results":[{"group":组编号,"verdict":"同一主体名称互斥|不同身份或范围|材料不足","evidence":[原文登记编号,另一原文登记编号],"why":"解释具体身份与用途"}]}。"""


def reconcile(repairs, verified):
    witness = {frozenset(g) for g in verified}
    proposed = {frozenset(g) for g in repairs.get("locations", [])}
    if not proposed <= witness:
        repairs = {
            **repairs,
            "accepted": False,
            "edits": [],
            "changes": {},
            "locations": [],
            "unconfirmed_membership": True,
        }
    return {**repairs, "source_locations": verified}


def verified_locations(source, ask):
    by = defaultdict(list)
    for row in applicable(source):
        if not row["blank"]:
            by[row["owner"]].append(row)
    relevant = {
        o: rs
        for o, rs in by.items()
        if len({branch_alias(r["value"]) for r in rs}) > 1 and len({r["p"] for r in rs}) > 1
    }
    if not relevant:
        return []
    rows = {i: r for i, r in enumerate((r for rs in relevant.values() for r in rs), 1)}
    registered = [[i, r["p"], r["owner"], r["value"]] for i, r in rows.items()]
    scope = {
        "待审合同": list(source.items()),
        "登记[编号,段号,查询角色,名称]": registered,
    }
    suggestions = ask(BIND, scope).get("groups")
    if not isinstance(suggestions, list):
        return []
    candidates = {}
    for g in suggestions:
        if not isinstance(g, dict) or not isinstance(g.get("members"), list):
            continue
        ids = [number(v) for v in g["members"]]
        if not ids or any(i not in rows or rows[i]["owner"] != g.get("owner") for i in ids):
            continue
        rs = [rows[i] for i in set(ids)]
        if len({branch_alias(r["value"]) for r in rs}) < 2 or len({r["p"] for r in rs}) < 2:
            continue
        key = tuple(sorted(set(ids)))
        candidates[key] = g["owner"]
    if not candidates:
        return []
    groups = {i: (ids, o) for i, (ids, o) in enumerate(candidates.items(), 1)}
    # Verify blind to the previous explanation and the model's draft repairs.
    votes = ask(
        CHALLENGE,
        {**scope, "核对各组": [[i, o, list(ids)] for i, (ids, o) in groups.items()]},
    ).get("results")
    if not isinstance(votes, list):
        return []
    confirmed = []
    for i, (ids, o) in groups.items():
        matches = [v for v in votes if isinstance(v, dict) and number(v.get("group")) == i]
        if len(matches) != 1:
            continue
        vote = matches[0]
        ev = vote.get("evidence")
        if vote.get("verdict") != "同一主体名称互斥" or not isinstance(ev, list):
            continue
        proven = set()
        for item in ev:
            j = number(item)
            if j in ids:
                r = rows[j]
                if source[r["p"]][r["a"] : r["b"]] == r["value"]:
                    proven.add((r["p"], r["value"]))
        if any(p != s and branch_alias(a) != branch_alias(b) for p, a in proven for s, b in proven):
            confirmed.append(sorted({rows[j]["p"] for j in ids}))
    return confirmed
