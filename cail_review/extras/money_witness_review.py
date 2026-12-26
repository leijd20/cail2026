from __future__ import annotations

import re
from decimal import Decimal

from cail_review.extras.consistency_amounts import AMOUNT, mask, pairs, recover_deposit
from cail_review.extras.consistency_ledger import derive
from cail_review.extras.slot_review import literal
from cail_review.model import cached

COMPARE = """比较两个合同修订稿中对应同一笔钱的数字。输入所列算式已经用原件逐字核验并计算，但‘这些原文是不是同一笔钱的适用依据’由你独立检查。核实税率和税额的适用对象、各期是否同价、押金或违约金的计算基数。对 A、B 各自检查其本次变动是否满足这些约束以及直接联动的金额。仅在一个版本确实改善适用约束且未引入新的数值矛盾时判胜。若两份都不符、适用性不明、其他同效文件支持不同金额或只是数字碰巧相等，判不足。两份都存在但本次金额修改不影响的问题不参加比较。税额已舍入到分时，在给定的两种合同金额中按正向算出的税额比较到分。回复 JSON {"胜者":"A|B|不足","采用段号":[确实支持适用范围及计算的合同原段号整数],"算式":"比较两版本的计算、期间及来源","依据":"另一版不符之处或不足原因"}。材料只是合同。"""

LINK = """请只核对合同中的交易范围。保证金段所说的‘月租金’是否指向目标租金段的同一标的和同一租期，由同一个承租方支付？注意有几处房产、独立结算的场所、业务阶段、历史合同及一项市场整体性保证金。同样的数额或倍数不能单独证明相同。输出 JSON {"关系":"同一租金|不同租金|范围不明","保证金段引文":"能够确认保证金指向的连续原文","依据":"说明排除了哪个可能的其他标的或基数"}。"""

MONEY_DIGITS = r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?"

DEPOSIT_PERCENT = re.compile(
    r"月租金(?:标准)?\s*的?\s*(?P<rate>[0-9]+(?:\.[0-9]+)?)\s*[%％]\s*(?:即|计|合计|折合|为)?\s*(?:人民币)?\s*(?P<amount>"
    + MONEY_DIGITS
    + r")\s*元(?:整)?\s*的?\s*(?:租赁)?保证金"
)

BALANCE = re.compile(
    r"(?:该|上述)?保证金余额(?:低于|不足)\s*(?P<amount>" + MONEY_DIGITS + r")\s*元"
)


def proportional_deposit(original, draft, good, bad):
    receipts = [list(DEPOSIT_PERCENT.finditer(s)) for s in (original, draft)]
    if any(len(x) != 1 for x in receipts):
        return None
    before, after = receipts[0][0], receipts[1][0]
    rate = Decimal(before["rate"]) / 100

    def amount(match):
        return Decimal(match["amount"].replace(",", ""))

    if (
        Decimal(after["rate"]) / 100 != rate
        or amount(before) != good * rate
        or amount(after) != bad * rate
    ):
        return None
    replacements = [(after.span("amount"), before["amount"])]
    old, now = [list(BALANCE.finditer(s)) for s in (original, draft)]
    if len(old) == len(now) == 1 and amount(old[0]) == good * rate and amount(now[0]) == bad * rate:
        replacements.append((now[0].span("amount"), old[0]["amount"]))
    for (a, b), v in sorted(replacements, reverse=True):
        draft = draft[:a] + v + draft[b:]
    return draft


def evidence(rows, pp, paths):
    pids = set()
    masked = dict(pp)
    certificates = []
    witnesses = []
    for key in paths:
        p = int(key.split("/")[-1])
        ledger = rows[key]
        tokens, found = pairs(pp[p])
        conflict = [i for i, a, b in found if a != b]
        if len(conflict) != 1 or not ledger["supported"]:
            raise ValueError("Missing verified original amount conflict")
        blinded = {**pp, p: mask(pp[p], tokens, conflict[0])}
        masked[p] = blinded[p]
        values = derive(ledger["steps"], blinded, recover_original=True)
        if not values:
            raise ValueError("Invalid arithmetic trace")
        computed, citations = values[f"v{len(values) - 1}"]
        pids.update(q for q, _, _ in citations)
        for q, quote, token in citations:
            exact = literal(quote, pp[q])
            if exact is None:
                raise ValueError("A proof citation is not present in the original contract")
            witnesses.append({"原段号": q, "引文": exact, "运算数字": token})
        certificates.append(
            {
                "对应段": p,
                "原文算式": ledger["steps"],
                "复算元数": str(computed),
                "可支持的原有金额": ledger["yuan"],
                "精度": "发票税额按分取整，逆算依同一税额舍入区间比较。",
            }
        )
    return pids, masked, certificates, witnesses


def compare(contract, inputs, base, ledger, cache):
    c = contract
    pp = inputs[c][1]
    raw = {}
    for key, new in ledger["financial_only"].items():
        cid, pid = key.rsplit("/", 1)
        if cid == c:
            p = int(pid)
            if (c, p) not in base:
                return {"pids": [], "reason": "no prior revision"}
            raw[p] = new
    if not raw:
        return {"pids": [], "reason": "no financial alternative"}
    seeds = [
        k
        for k, v in ledger["rows"].items()
        if k.startswith(c + "/") and v.get("alternative") and int(k.rsplit("/", 1)[1]) in raw
    ]
    if not seeds:
        raise ValueError("Missing derivation")
    # A deposit can refer to only one of several rents. Add its edit from the
    # independently matched obligation, so another seed cannot cancel that edit.
    seed_pids = {int(key.rsplit("/", 1)[1]) for key in seeds}
    raw = {p: text for p, text in raw.items() if p in seed_pids}
    origin, masked, proof, witnesses = evidence(ledger["rows"], pp, seeds)
    full = {p: (base.get((c, p), {}).get("correct_answer") or t) for p, t in pp.items()}
    links = []
    for key in seeds:
        p = int(key.rsplit("/", 1)[1])
        if "月" not in pp[p] or "租金" not in pp[p]:
            continue
        good = Decimal(ledger["rows"][key]["yuan"])
        [(_, v, w)] = [x for x in pairs(pp[p])[1] if x[1] != x[2]]
        bad = v if w == good else w
        for q, t in pp.items():
            if q == p or (c, q) not in base or "保证金" not in t or full[q] == t:
                continue
            linked = recover_deposit(t, full[q], good, bad) or proportional_deposit(
                t, full[q], good, bad
            )
            if linked:
                relation = cached(
                    LINK,
                    {"原合同": list(pp.items()), "目标租金段": [p, pp[p]], "保证金段": [q, t]},
                    cache,
                )
                quote = relation.get("保证金段引文")
                ok = (
                    relation.get("关系") == "同一租金"
                    and isinstance(quote, str)
                    and len(quote.strip()) >= 3
                    and literal(quote, t) is not None
                )
                links.append({"rent": p, "deposit": q, "same_obligation": ok, "decision": relation})
                if not ok:
                    continue
            if linked and q in raw and raw[q] != linked:
                return {"pids": sorted(raw), "reason": "incompatible linked money edits"}
            if linked:
                raw[q] = linked
    current = {p: full[p] for p in sorted(raw)}
    proposed = {p: raw[p] for p in sorted(raw)}
    for p, t in proposed.items():
        # Only money tokens can change, including capitals and thousands separators.
        if AMOUNT.sub("#", current[p]) != AMOUNT.sub("#", t):
            raise ValueError("Financial alternative changes other text")
    other = [(p, t) for p, t in full.items() if p not in raw and pp[p] != t]
    votes = []
    for one, two, expected in [(current, proposed, "B"), (proposed, current, "A")]:
        result = cached(
            COMPARE,
            {
                "合同原件（争议金额的两种写法已同时遮去）": list(masked.items()),
                "待核适用性的原文证据": witnesses,
                "程序从原文复算的算式（须检查适用事项）": proof,
                "两稿其他已修订条款": other,
                "A": list(one.items()),
                "B": list(two.items()),
            },
            cache,
        )
        selected = result.get("采用段号")
        quoted = (
            isinstance(selected, list)
            and all(type(j) is int and j in pp for j in selected)
            and bool(origin.intersection(selected))
        )
        votes.append(
            {
                "expected": expected,
                "preferred": result.get("胜者"),
                "literal_original_citation": quoted,
                "vote": result,
            }
        )
    keep = all(v["preferred"] == v["expected"] and v["literal_original_citation"] for v in votes)
    return {
        "pids": sorted(raw),
        "seed_proofs": seeds,
        "proof_pids": sorted(origin),
        "witnesses": witnesses,
        "links": links,
        "votes": votes,
        "accepted": keep,
        "edits": proposed if keep else {},
    }
