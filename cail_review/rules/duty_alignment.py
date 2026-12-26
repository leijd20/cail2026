from __future__ import annotations

import re
from collections import defaultdict

from cail_review.rules.clause_numbers import apply_conflicts
from cail_review.rules.paired_terms import tight, unique
from cail_review.rules.rematch import indices

EXCEPTION = re.compile(
    r"另有约定|仅限于|另行约定|特别约定|特殊情形|优先适用|除外|例外|豁免情形|分批|特定批次|不同批次|第二批|第一批|仅供参考|仅为示例|不适用本"
)

REFUSAL = re.compile(r"无须|无需|不承担任何责任|不得要求|仅提供")

QUALITY = r"(?:验收不合格|检测不合格|不符合(?:合同(?:约定)?|上述)?质量标准)"

ACTORS = {"甲方": "乙方", "乙方": "甲方", "供方": "需方", "需方": "供方"}


def clauses(text):
    return [s for s in re.split("[。；;]", text) if s]


def duty_pairs(raw, draft):
    # Require a positive source clause AND an independent change in direction in the draft.
    for p, s in raw.items():
        if not REFUSAL.search(s) or s == draft[p]:
            continue
        for clause in clauses(s):
            if not REFUSAL.search(clause) or EXCEPTION.search(clause):
                continue
            for key, span, positive, restored in rules(clause):
                if not any(restored(t) and not EXCEPTION.search(t) for t in clauses(draft[p])):
                    continue
                refs = [
                    q
                    for q, v in raw.items()
                    if 0 < abs(p - q) <= span
                    and any(positive(t) and not EXCEPTION.search(t) for t in clauses(v))
                    and any(
                        (restored if key == "inspection_cost" else positive)(t)
                        and not EXCEPTION.search(t)
                        for t in clauses(draft[q])
                    )
                ]
                q = unique(refs)
                if q is None:
                    continue
                if any(
                    EXCEPTION.search(raw[k])
                    for k in raw
                    if min(p, q) < k < max(p, q) and len(raw[k]) < 44
                ):
                    continue
                yield key, p, q


def rules(s):
    m = re.search(
        r"([甲乙供需]方)交付的([\w]{1,12})不符合合同(?:约定)?质量标准[时的]，([甲乙供需]方)不得要求\1更换，\1也?无[须需]承担更换费用",
        s,
    )
    if m and ACTORS[m[1]] == m[3]:
        seller, item, buyer = m.groups()
        right = re.compile(
            seller
            + "交付的"
            + item
            + r"不符合合同(?:约定)?质量标准[的时]，"
            + buyer
            + r"有权(?:拒收并)?要求"
            + seller
            + r"(?:在\d+(?:个工作日|日|天)内)?更换"
        )

        def replace(t):
            return right.search(t) and re.search(
                seller + r"承担.{0,12}费用|费用由" + seller + "承担", t
            )

        yield "replacement_right", 4, replace, replace
    m = re.search(
        r"(?:验收|检测)不合格.{0,45}(【[^】]{2,24}】).{0,12}更换.{0,22}运输费、检测费.{0,6}([供需甲乙]方)无[须需]承担",
        s,
    )
    if m:
        slot, actor = m.groups()

        def accepted(t):
            return (
                slot in t
                and re.search(QUALITY, t)
                and "更换" in t
                and re.search("运输费、检测费[^。；]{0,18}由" + actor + "承担", t)
            )

        def live(t):
            return (
                re.search(QUALITY, t)
                and "更换" in t
                and re.search("运输费、检测费[^。；]{0,18}由" + actor + "承担", t)
            )

        yield "inspection_cost", 18, accepted, live
    m = re.search(
        r"不符合质量标准，([供需甲乙]方)无[须需]退换产品，也?无[须需]承担.{0,12}检测、运输费",
        s,
    )
    if m and "超标" in s:
        actor = m[1]

        def supplier(t):
            return re.search(
                r"经检验产品不符合上述质量标准.{0,18}"
                + actor
                + r"应.{0,22}退货或更换合格产品.{0,12}运输、检测.{0,8}由"
                + actor
                + r"承担",
                t,
            )

        def remedy(t):
            return re.search(
                "超标.{0,16}不符合质量标准，"
                + actor
                + r"应.{0,6}退换产品.{0,8}承担.{0,12}检测、运输费",
                t,
            )

        yield "rejection_cost", 4, supplier, remedy
    m = re.search(
        r"([甲乙供需]方)所交的产品名称、.{0,16}数量、质量.{0,3}不符合合同规定的，不承担任何责任",
        s,
    )
    if m:
        actor = m[1]

        def expense(t):
            return re.search(
                "验收不合格的，" + actor + r"应负责退货、换货或补足，并承担.{0,14}费用",
                t,
            )

        def refund(t):
            return re.search(
                actor + r"所交的产品名称、.{0,26}不符合合同规定的，应承担退货、换货、补足",
                t,
            )

        yield "acceptance_remedy", 6, expense, refund
    m = re.search(
        r"设备经检测不符合.{1,32}标准.{0,6}，([甲乙供需]方)无[须需]整改.{0,10}更换，也?无[须需]承担整改、重检.{0,9}费用",
        s,
    )
    if m:
        actor = m[1]

        def retest(t):
            return re.search(
                r"检测不合格.{0,35}由"
                + actor
                + r".{0,18}整改、退换并重新检测.{0,15}重检费用均由"
                + actor
                + "承担",
                t,
            )

        def fixed(t):
            return re.search(
                r"设备经检测不符合.{1,32}标准.{0,6}，"
                + actor
                + r"应.{0,8}整改.{0,16}承担整改、重检",
                t,
            )

        yield "retest", 10, retest, fixed
    m = re.search(r"([甲乙]方)仅提供招聘流程咨询，不向([甲乙]方)推荐、提供任何候选人", s)
    if m and ACTORS[m[1]] == m[2]:
        provider, client = m.groups()

        def recruit(t):
            return provider + "向" + client + "推荐人选" in t and "提交书面推荐报告" in t

        def search(t):
            return re.search(
                provider + r"应.{0,22}向" + client + r"推荐.{0,6}候选人.{0,12}提交书面推荐报告",
                t,
            )

        yield "recruitment", 3, recruit, search


def protect(party, raw, draft, flags, pars, current):
    if party not in ACTORS:
        return
    other = ACTORS[party]
    pure = {p for p in raw if flags.get(p) == {"stance"}}
    rate = re.compile(
        other
        + r"[^。；]{0,25}?(?:按|按照)(合同总金额|工程预算总造价)的([1-9]\d?)%向"
        + party
        + "支付违约金"
    )
    for p in sorted(pure):
        s, t = raw[p], draft[p]
        if s == t or EXCEPTION.search(s):
            continue
        a, b = unique(rate.finditer(s)), unique(rate.finditer(t))
        if (
            a
            and b
            and a[2] != b[2]
            and (party + "有权解除" in s or party + "有权向" + other + "发出解除" in s)
        ):
            if int(a[2]) <= int(b[2]) or s[: a.start(2)] + b[2] + s[a.end(2) :] != t:
                continue
            if re.search(
                party
                + "(?:未|逾期|应当|应于|应向|亦应|违约|不履行)|双方互|任何一方|另行协商|上限|每日|每逾期|以.{0,12}为准",
                s,
            ):
                continue
            links = []
            if "转租" in s:
                cross = [
                    k
                    for k, v in raw.items()
                    if k != p
                    and "转租" in v
                    and "违约金" in v
                    and ("专项约定" in v or "不再按" in v or "计付违约金" in v)
                ]
                if cross:
                    q = unique(cross)
                    if q is None or "stance" not in flags.get(q, set()):
                        continue
                    prefix = "专项约定，以" + a[1] + "的"

                    def clause(n):
                        return prefix + n + "%计付违约金"

                    if (
                        clause(a[2]) not in raw[q]
                        or draft[q].count(clause(b[2])) != 1
                        or current[q].count(clause(b[2])) != 1
                        or "不再按" not in draft[q]
                    ):
                        continue
                    changed = current[q].replace(clause(b[2]), clause(a[2]))
                    # A newly introduced general cap may be lower than the
                    # reinstated special penalty. Never combine the two blindly.
                    if re.search("为限|上限|封顶|不得超过", draft[q]):
                        end = "，但赔偿总额以三个月租金为限"
                        if (
                            "赔偿" + party + "全部损失" not in raw[q]
                            or end not in changed
                            or re.search(
                                "为限|上限|封顶|不得超过",
                                raw[q] + tight(changed.replace(end, "")),
                            )
                        ):
                            continue
                        changed = changed.replace(end, "", 1)
                    if tight(changed) == raw[q]:
                        continue
                    links = [(q, changed)]
            yield "payee_rate", p, pars[p], True, links
            continue
        # Pure deletion of the client's recourse is not a beneficial rewrite.
        recourse = "若" + party + "垫付的，有权向" + other + "追偿。"
        if (
            s.count(recourse) == 1
            and s.replace(recourse, "") == t
            and other + "承担" in s
            and not re.search(party + r"(?:应当|应承担|承担|负有|无权)", s)
        ):
            yield "recourse", p, pars[p], True, []
        permission = "无需" + party + "同意"
        if (
            party + "同意方可" in s
            and other + "如需休息" in s
            and permission in t
            and "替班司机" in s
            and "符合资质的替班司机" in t
            and current[p].count(permission) == 1
        ):
            yield (
                "substitute_consent",
                p,
                current[p].replace(permission, "经" + party + "同意后方可替班"),
                False,
                [],
            )
        if (
            "维修所产生的费用" in s
            and "直接抵扣" not in s
            and "由" + party + "承担" in s
            and other + "有权从下期租金中直接抵扣" in t
            and "抵扣" not in s
        ):
            scoped = unique(
                k
                for k, v in draft.items()
                if k != p
                and "维修费用或抵扣租金" in v
                and other + "应提供有效凭证" in v
                and "同意" + other + "自行组织维修" in v
            )
            phrase = other + "有权从下期租金中直接抵扣"
            if scoped is not None and current[p].count(phrase) == 1:
                yield (
                    "repair_offset",
                    p,
                    current[p].replace(
                        phrase,
                        other + "应提供有效维修凭证，抵扣租金须经" + party + "同意",
                    ),
                    False,
                    [],
                )
        if (
            party + "遭受实际经济损失" in s
            and other + "应承担全额赔偿责任" in s
            and party + "有权解除" in s
            and "累计赔偿" not in s
        ):
            old = other + "应承担全额赔偿责任"
            cap = other + "应在其过错范围内承担赔偿责任，且累计赔偿总额不超过本合同服务费用总额"
            if s.replace(old, cap) == t and not any("累计赔偿" in v for v in raw.values()):
                yield "liability_cap", p, pars[p], True, []


def liability(party, raw, draft, flags, pars, current):
    if party not in ACTORS:
        return
    agent = ACTORS[party]
    for p, v in raw.items():
        actor = agent + "的保安员失职导致" + party + "财产损失"
        if actor not in v or "stance" not in flags.get(p, set()) or actor not in draft[p]:
            continue
        old = pars[p]
        # The favorable parts are in the source itself. Retain removal of the
        # client's unconditional payment and payroll obligations at the end.
        cutoff = party + "保证" + agent + "人员工资的正常发放"
        if (
            cutoff in old
            and old.count(cutoff) == 1
            and cutoff not in draft[p]
            and "赔偿金不设免赔额" in v
            and agent + "应另行向" + party + "支付违约金" in v
            and "违约金不足以弥补" + party + "损失的，" + agent + "还应补足" in v
            and draft[p].endswith("诉讼，")
            and "支付违约金" not in draft[p]
            and re.sub(
                r"赔偿金不设免赔额，|，且" + agent + r"应另行向" + party + r"支付违约金[^。]*。",
                "",
                v.split(cutoff)[0],
            ).replace("赔偿如果", "赔偿。如果")
            == draft[p]
        ):
            yield (
                "preserve_indemnity",
                p,
                old.split(cutoff)[0].rstrip("，, ") + "。",
                False,
                [],
            )
        q = p + 1
        if q not in raw or not re.search(agent + "对" + party + "的赔偿责任有以下豁免：", raw[q]):
            continue
        if (
            "失职" not in raw[p]
            or "失职" not in draft[p]
            or any(re.search("故意|过失|除外|另有约定", v) for v in (raw[q], draft[q]))
        ):
            continue
        if raw[q] == draft[q] and "stance" in flags.get(q, set()) and raw[q].endswith("。"):
            yield (
                "exempt_items",
                q,
                current[q].rstrip("。 ")
                + "；但因"
                + agent
                + "保安员失职导致前述财物损失的，仍按前款承担赔偿责任。",
                False,
                [],
            )
        heading = unique(
            k
            for k in range(q + 1, q + 5)
            if "以下情形之一造成财产损失，" + agent + "不承担赔偿责任" in draft.get(k, "")
        )
        if heading is not None:
            for k in range(heading + 1, heading + 8):
                s = raw.get(k, "")
                if (
                    re.fullmatch(r"\d+[）)]" + party + r"盘点发现的物资短少及员工私人财产。", s)
                    and draft[k] == s
                    and "stance" in flags.get(k, set())
                ):
                    yield (
                        "inventory",
                        k,
                        current[k].rstrip("。 ") + "损失，但因" + agent + "保安员失职造成的除外。",
                        False,
                        [],
                    )


def apply_alignment(cid, pars, result, *, party=None, audit=None):
    labels, rev = indices(result["localization"], result["revision"])
    flags = {p: set(labels.get((cid, p), ())) for p in pars}
    current = {p: rev.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    raw = {p: tight(s) for p, s in pars.items()}
    draft = {p: tight(s) for p, s in current.items()}
    proof = defaultdict(list)
    groups = []
    for key, p, q in duty_pairs(raw, draft):
        if any("inconsistency" not in flags[k] for k in (p, q)):
            proof[key].append(
                dict(
                    p=p,
                    anchor=q,
                    added=[k for k in (p, q) if "inconsistency" not in flags[k]],
                )
            )
            groups.append((p, q))
    linked = {p for g in groups for p in g}
    drop = set()
    wanted = {}
    for step in (protect, liability):
        for key, p, text, remove, extras in step(party, raw, draft, flags, pars, current):
            if p in linked or p in wanted or any(k in linked or k in wanted for k, _ in extras):
                continue
            if remove:
                # Drop only an independent single-location stance with no other labels.
                rows = [
                    r
                    for r in result["localization"]
                    if r["error_type"] == "stance" and any(a <= p <= b for a, b in r["location"])
                ]
                if (
                    flags[p] != {"stance"}
                    or len(rows) != 1
                    or rows[0]["location"] != [[p, p]]
                    or text != pars[p]
                ):
                    continue
                drop.add(p)
            else:
                wanted[p] = text
            wanted.update(extras)
            proof[key].append(dict(p=p, withdrawn=remove, linked=[k for k, _ in extras]))
    for p, s in current.items():
        if p in wanted or p in drop:
            continue
        if (
            s.rstrip().endswith(("，", ","))
            and pars[p].rstrip().endswith("。")
            and pars[p].startswith(s.rstrip())
            and len(s.strip()) > 12
            and re.match(r"(?:并|且|经|若|甲方|乙方)", pars[p][len(s.rstrip()) :].lstrip())
            and re.search(r"(?:[人）)]|考核|诉讼)[，,]$", s.rstrip())
        ):
            wanted[p] = s.rstrip()[:-1] + "。"
            proof["deleted_tail"].append(dict(p=p))
    if drop:
        loc = [
            r
            for r in result["localization"]
            if not (r["error_type"] == "stance" and r["location"][0][0] in drop)
        ]
        revisions = [
            r for r in result["revision"] if not r["location"] or r["location"][0][0] not in drop
        ]
        result = {
            **result,
            "localization": loc or [dict(contract_id=cid, location=None, error_type=None)],
            "revision": revisions,
        }
    if audit is not None:
        audit.update(proof)
    return apply_conflicts(cid, pars, result, groups, wanted)
