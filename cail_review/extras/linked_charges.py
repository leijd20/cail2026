from __future__ import annotations

import re
from decimal import Decimal

from cail_review.rules.client_terms import ACTORS, compact, once, replace_part
from cail_review.rules.rematch import add_field_groups, indices, replace_draft_texts

EXCLUDE = re.compile(
    r"另有约定|另行约定|补充协议|另行协商|替代原|调整为|变更为|上限|封顶|不得超过|"
    r"以附件为准|示例|作废|不再适用|仅供参考|最高限额|为限"
)

PER_UNIT = re.compile(
    r"计件|单价|超出部分|不足部分按|包月限|元[/／](?:次|吨|件|人|车|箱|批|台)|"
    r"每(?:吨|件|车|箱|批|台|次).{0,10}元|按(?:件|次|吨|车)计|阶梯计价"
)

RATE = r"[1-9]\d?(?:\.\d{1,2})?"

SMALL = r"万分之[一二三四五六七八九]"


def paired_special(raw, draft, flags, client, other):
    # Both references already agreed in the source. If both were cut by the
    # same amount, restore them together, never a single side of the pair.
    main = (
        other
        + r"擅自将(?P<asset>车辆|设备|房屋|商铺|厂房)转租、转借给他人使用的，"
        + client
        + r"有权解除本合同，收回该(?P=asset)，"
        + other
        + r"应按(?:照)?合同总金额的(?P<rate>"
        + RATE
        + r")%向"
        + client
        + r"支付违约金。"
    )
    ref = (
        other
        + r"有下列行为之一的，"
        + client
        + r"有权终止合同，收回该(?P<asset>车辆|设备|房屋|商铺|厂房)，"
        + other
        + r"应按(?:照)?合同总金额的(?P<base>"
        + RATE
        + r")%向"
        + client
        + r"支付违约金。其中，下列第（(?P<n>[1-9])）项擅自转租、转借行为，按本合同有关该行为的专项约定，以合同总金额的(?P<rate>"
        + RATE
        + r")%计付违约金，不再按本款(?P=base)%重复计收。"
    )

    def active(t):
        return "转租" in t and ("违约金" in t or "计付" in t)

    relevant = [p for p in raw if active(raw[p]) or active(draft[p])]
    if len(relevant) != 2:
        return
    for p, q in (relevant, reversed(relevant)):
        if flags.get(p) != {"stance"} or flags.get(q) != {"inconsistency"}:
            continue
        a, b = once(main, raw[p]), once(ref, raw[q])
        x, y = once(main, draft[p]), once(ref, draft[q])
        if not a or not b or not x or not y:
            continue
        if any(EXCLUDE.search(raw[k] + draft[k]) for k in (p, q)):
            continue
        if a["asset"] != b["asset"] or a["rate"] != b["rate"] or x["rate"] != y["rate"]:
            continue
        if Decimal(a["rate"]) <= max(Decimal(x["rate"]), Decimal(b["base"])):
            continue
        if any(replace_part(raw[k], m, x["rate"], "rate") != draft[k] for k, m in ((p, a), (q, b))):
            continue
        item = (
            "（"
            + b["n"]
            + "）未经"
            + client
            + "书面同意，将"
            + b["asset"]
            + "转租、转借给他人使用的"
        )
        ids = [k for k in raw if q < k <= q + 9 and raw[k].startswith("（" + b["n"] + "）")]
        if len(ids) != 1 or raw[ids[0]].rstrip("。；") != item or draft[ids[0]] != raw[ids[0]]:
            continue
        return p, q


def monthly(s, t, payer, receiver):
    # A fixed charge without a unit price cannot simply be settled by quantity.
    prefix = r"(?<![\d.,])(?P<amount>(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)(?:\.\d+)?元[/／]月（按月支付，)"
    suffix = "）由" + payer + "支付给" + receiver + "。"
    a = once(prefix + r"不及(?P<unit>数量|次数)" + suffix, s)
    b = once(
        prefix
        + r"(?P<usage>按实际(?:发生)?(?P<unit>数量|次数)结算)(?:，未发生[^，。]{1,16}的不计费)?"
        + suffix,
        t,
    )
    if not a or not b or a["amount"] != b["amount"] or a["unit"] != b["unit"]:
        return
    if EXCLUDE.search(s + t) or PER_UNIT.search(s + t):
        return
    if s.count("元/月") + s.count("元／月") != 1 or t.count("元/月") + t.count("元／月") != 1:
        return
    return replace_part(t, b, "不计" + b["unit"], "usage")


def daily(p, raw, current, client, other):
    # Keep a special-fee exclusion from being orphaned when changing the general rate.
    head = (
        client
        + "逾期交纳本合同约定应由"
        + client
        + r"负担的租金以外费用及税金的，每逾期一(?:天|日)，则应按(?P<charge>上述费用总额的(?P<rate>"
        + RATE
        + r")%)支付"
        + other
        + r"违约金。"
    )
    tail = (
        r"\s*其中，(?P<fees>[\u4e00-\u9fff]{1,8}费、[\u4e00-\u9fff]{1,8}费)"
        r"的逾期支付责任按本合同“其他费用”条款约定的未付金额每日(?P<low>"
        + SMALL
        + r")执行(?P<exclude>，不适用本款前述(?P=rate)%标准)，不重复计收。"
    )
    t = current[p]
    m = once(head + tail, t)
    if not m or EXCLUDE.search(t) or Decimal(m["rate"]) < 1:
        return
    if compact(t) != raw[p].replace("“其他费用》", "“其他费用”") or t.count(m["rate"] + "%") != 2:
        return
    evidence = (
        client
        + r"未按约定支付上述费用的，每逾期一日，应按未付金额的"
        + m["low"]
        + "向"
        + other
        + "支付违约金"
    )
    fees = m["fees"].split("、")
    source = [q for q in raw if q != p and all(f in raw[q] for f in fees)]
    if len(source) != 1:
        return
    q = source[0]
    for full in (raw, current):
        text = compact(full[q])
        if text.count(evidence) != 1 or EXCLUDE.search(text) or not all(f in text for f in fees):
            return
        if any(
            k not in {p, q} and any(f in s for f in fees) and re.search("违约金|滞纳金|逾期", s)
            for k, s in full.items()
        ):
            return
    # Only the general rate is proposed. The quoted special rate is contractual.
    revised = replace_part(t, m, "", "exclude")
    return replace_part(revised, m, "上述费用及税金未付金额的" + m["low"], "charge"), q


def apply(cid, pars, result, party):
    if not isinstance(party, str) or party not in ACTORS:
        return result, {}
    other = ACTORS[party]
    labels, previous = indices(result["localization"], result["revision"])
    flags = {p: set(labels.get((cid, p), ())) for p in pars}
    current = {p: previous.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    raw = {p: compact(s) for p, s in pars.items()}
    draft = {p: compact(t) for p, t in current.items()}
    proof, wanted, typos = {}, {}, []
    pair = paired_special(raw, draft, flags, party, other)
    if pair:
        p, q = pair
        loc = result["localization"]
        hits = [
            r
            for r in loc
            if r["error_type"] == "stance" and any(a <= p <= b for a, b in r["location"])
        ]
        if len(hits) == 1 and hits[0]["location"] == [[p, p]]:
            result = {
                **result,
                "localization": [r for r in loc if r is not hits[0]],
                "revision": [
                    r
                    for r in result["revision"]
                    if not r["location"] or r["location"][0][0] not in pair
                ],
            }
            proof["special"] = [p, q]
    for p, s in pars.items():
        if "stance" not in flags[p] or s == current[p] or (pair and p in pair):
            continue
        if "不及" in s and "元" in s:
            changed = monthly(s, current[p], party, other)
            if changed and not any(
                PER_UNIT.search(raw[k]) or PER_UNIT.search(draft[k]) for k in pars if k != p
            ):
                wanted[p] = changed
                proof.setdefault("monthly", []).append(p)
                typos.append((p,))
        if "不适用本款前述" in s and p not in wanted:
            changed = daily(p, raw, current, party, other)
            if changed:
                wanted[p], support = changed
                proof.setdefault("daily", []).append([p, support])
    if typos:
        result = add_field_groups(cid, typos, result, scored_order=True, error_type="typo")
    return replace_draft_texts(cid, pars, result, wanted), proof
