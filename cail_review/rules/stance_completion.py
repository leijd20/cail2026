from __future__ import annotations

import re

from cail_review.checks.stance_gate import apply_review
from cail_review.rules.duty_alignment import ACTORS
from cail_review.rules.rematch import add_field_groups, indices, replace_draft_texts

VETO = re.compile(
    r"除外|另行约定|另有约定|示例|另有规定|以附件为准|特别约定|另行协商|补充协议|优先适用|不适用|相反约定|按原约定|双方另行|变更为"
)

MISSING = "missing_element"

STANCE = "stance"


def normal(s):
    return re.sub(r"\s+", "", s).replace(",", "，").replace(";", "；")


def existing_right(s, client, other):
    """Recognize only a single directed obligation or a narrow matching grant."""
    if re.fullmatch(
        r"(?:\d+[.、])?" + other + r"提供的(?:产品|服务|货物)应当?符合" + client + "要求。",
        s,
    ):
        return "service_standard"
    if re.fullmatch(
        r"(?:\d+[.、])?"
        + other
        + "向"
        + client
        + r"承诺，租赁该车辆仅作为[^，；。]{2,18}用途，且非经"
        + client
        + r"书面同意，"
        + other
        + r"不得擅自改变该用途，否则"
        + client
        + r"有权解除本合同，没收"
        + other
        + r"交纳的租赁保证金。",
        s,
    ):
        return "consent"
    if re.fullmatch(
        r"(?:经双方友好协商，)?"
        + client
        + "同意将其所有的车辆有偿出租给"
        + other
        + r"做[^，。]{2,8}用途，"
        + other
        + "应依约使用，否则"
        + client
        + "有权暂停"
        + other
        + r"使用。(?:依据《中华人民共和国民法典》及相关法规达成以下车辆租赁合同，双方应共同遵守。)?",
        s,
    ):
        return "use"
    # Several expense categories, all with the same named payer, plus a right
    # to recover advances. Reject any additional client obligation.
    if not re.match(r"(?:行政及杂费|杂费|车辆费用|其他费用)：租赁期间", s):
        return
    if not re.search(r"上述费用(?:均)?由" + other + r"承担，对方垫付的有权凭缴费凭据追偿。$", s):
        return
    if re.search(r"共同|分摊|部分由|补贴|无权|不予|不得|不由|不承担|代为支付", s):
        return
    core = s.replace(client + "仍需在规定期限内完成年检及年审，", "")
    if client in core or re.search(r"出租[人方]|车主|所有人|委托人", core):
        return
    if core.count("承担") == core.count("由" + other + "承担") >= 3 and re.search(
        "年检费|年审费|停车费", core
    ):
        return "charges"


def management(pars, current, client, other):
    # The contractor already selects a supervisor; preserve the purchaser's right
    # to inspect the service, and retain rules for staff access to the site.
    leader = "在行政上受" + other + "领导。在义务上受" + client + "和" + other + "双重领导。"
    badge = "佩戴" + other + "公司标识铭牌"
    rules = "遵守" + other + "各项内部管理规章制度"
    if any(
        re.search(
            r"劳务派遣|用工单位|借调|联合用工|统一由.{0,4}管理|派驻人员由|统一工牌|统一标识",
            s,
        )
        for s in (*pars.values(), *current.values())
    ):
        return {}
    raw = {p: normal(t) for p, t in pars.items()}
    leads = [p for p, s in raw.items() if leader in s and "在作业现场上受" + client + "领导。" in s]
    labels = [p for p, s in raw.items() if client + "人员" in s and badge in s and rules in s]
    chiefs = [
        p
        for p, s in raw.items()
        if re.search(client + r"派出.{1,5}主管负责人负责.{0,14}质量检查", s)
    ]
    if len(leads) != 1 or len(labels) != 1 or len(chiefs) != 1:
        return {}
    a, b, x = leads[0], labels[0], chiefs[0]
    if not (a < b < x and x - a <= 12) or not re.search(
        client + r"派出.{1,5}主管负责人负责.{0,14}质量检查", normal(current[x])
    ):
        return {}
    if any(VETO.search(raw[p]) for p in (a, b, x)):
        return {}
    if any(
        p not in (a, b) and re.search("双重领导|标识铭牌|行政上受|工牌", s) for p, s in raw.items()
    ):
        return {}
    out = {}
    if pars[a].count(leader) == 1:
        out[a] = (
            "management",
            pars[a].replace(
                leader, client + "自主管理其人员，并接受" + other + "对服务质量的监督。"
            ),
        )
    if pars[b].count(badge) == 1 and pars[b].count(rules) == 1:
        out[b] = (
            "identification",
            pars[b]
            .replace(badge, "佩戴" + client + "公司标识铭牌")
            .replace(rules, "遵守" + other + "与现场安全和作业秩序有关的管理规章制度"),
        )
    return out


def returns(pars, current, client, other):
    # A specifically granted rejection right qualifies a general penalty. Keep
    # the existing percentage, the base, and the counterparty exactly as drafted.
    clause = client + "中途退货，应向" + other + "偿付退货部分货款"
    candidates = [p for p, s in pars.items() if clause in s]
    if len(candidates) != 1:
        return
    p = candidates[0]
    if any(
        VETO.search(s)
        or re.search(
            r"无论.{0,8}退货|一律.{0,6}违约|退货均|任何退货|所有退货|退货不受|退货违约金|不论.{0,10}退货|有权拒绝退货|无理由退货|不得退货|退货权.{0,10}取消|仍应支付",
            s,
        )
        for s in (*pars.values(), *current.values())
        if "退货" in s
    ):
        return
    if any("中途退货" in s for q, s in pars.items() if q != p):
        return
    right = (
        "经验收不合格的产品，"
        + client
        + "有权要求"
        + other
        + r"在(?:【[^】]{1,28}】|\d{1,3})日内换货或退货"
    )
    original = [q for q, t in pars.items() if re.search(right, normal(t))]
    if len(original) != 1 or not re.search(right, normal(current[original[0]])):
        return
    if not re.fullmatch(r"(?:\d+[.、])?" + clause + r"的违约金。", pars[p]):
        return
    if not re.fullmatch(
        r"(?:\d+[.、])?" + clause + r"(?:的)?[1-9]\d?(?:\.\d{1,2})?%的违约金。",
        current[p],
    ):
        return
    return (
        p,
        current[p].replace(clause, client + "无正当理由" + clause[len(client) :]),
        original[0],
    )


def refit(s, t, client, other):
    # A commercial price must not be added implicitly while filling a different
    # percentage. Match the whole paragraph after isolating the field.
    force = (
        "退租时，"
        + client
        + "有权选择装饰装修无偿归"
        + client
        + "所有，或者要求"
        + other
        + "拆除并恢复原状"
    )
    term = "装饰装修归" + client + "所有"
    alt = (
        force.replace("无偿", "")
        + "；"
        + client
        + "选择"
        + term
        + "的，应向"
        + other
        + "支付相应折价补偿"
    )
    if s.count(force) != 1 or t.count(alt) != 1 or "补偿" in s or VETO.search(t + s):
        return
    field = re.search(r"【装修违约金比例，不超过([1-9]\d?)%】", s)
    if not field:
        return
    expected = re.escape(s[: field.start()]) + r"([1-9]\d?)%" + re.escape(s[field.end() :])
    clean = t.replace(alt, force)
    m = re.fullmatch(expected, clean)
    if m and int(m[1]) <= int(field[1]):
        return clean


def review(cid, pars, packet, *, party, audit=None):
    if not isinstance(party, str) or party not in ACTORS:
        return packet
    other = ACTORS[party]
    flags, rows = indices(packet["localization"], packet["revision"])
    current = {p: rows.get((cid, p), {}).get("correct_answer") or t for p, t in pars.items()}
    changes = {}
    new = set()
    drop = set()
    mixed = set()
    reasons = {}
    staff = management(pars, current, party, other)
    for p, s in pars.items():
        kinds = flags.get((cid, p), set())
        if STANCE not in kinds or VETO.search(s):
            continue
        row = rows.get((cid, p))
        if row is None:
            continue
        if kinds == {STANCE} and row["correct_answer"] is None:
            if p in staff:
                reasons[p], changes[p] = staff[p]
                continue
            rule = existing_right(normal(s), party, other)
            if rule:
                reasons[p] = rule
                drop.add(p)
        if kinds == {STANCE, MISSING}:
            t = refit(s, current[p], party, other)
            if t and not any(
                q != p and re.search(r"装修.{0,14}(?:折价|补偿|残值|所有权)", raw)
                for collection in (pars, current)
                for q, raw in collection.items()
            ):
                reasons[p] = "fitout"
                changes[p] = t
                mixed.add(p)
    proof = returns(pars, current, party, other)
    if proof and flags.get((cid, proof[0])) == {MISSING}:
        p, t, _ = proof
        new.add(p)
        changes[p] = t
        reasons[p] = "qualified_return"
    if not reasons:
        return packet
    # Refuse to split a multi-paragraph stance group or remove an unrelated issue.
    for r in packet["localization"]:
        if r["error_type"] != STANCE:
            continue
        members = {p for a, b in r["location"] for p in range(a, b + 1)}
        if len(members) > 1 and members & (drop | mixed):
            return packet
    out = packet
    for group, is_mixed in ((drop, False), (mixed, True)):
        if not group:
            continue
        loc, rev = apply_review(
            [{"contract_id": cid}],
            out["localization"],
            out["revision"],
            {f"{cid}/{p}" for p in group},
            mixed_only=is_mixed,
        )
        out = {**out, "localization": loc, "revision": rev}
    if new:
        out = add_field_groups(
            cid, [(p,) for p in sorted(new)], out, scored_order=True, error_type=STANCE
        )
    out = replace_draft_texts(cid, pars, out, changes)
    if audit is not None:
        for p, rule in reasons.items():
            audit[p] = {
                "rule": rule,
                "drop": p in drop | mixed,
                "added": p in new,
                "wrote": p in changes,
            }
            if p in new:
                audit[p]["reference"] = proof[2]
    return out
