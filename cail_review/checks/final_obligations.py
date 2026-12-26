from __future__ import annotations

import re

from cail_review.checks.lease_reconcile import REPEAT

EXCEPT = re.compile(
    r"优先适用|以本(?:条|款|补充协议)为准|除外|不适用|替代|取代|另有约定|已经变更|不再执行|免责|例外|假设|示例|例如|仅供|条件成就|不可抗力|原约定|特殊情况"
)

SOURCE_ADDRESS = re.compile(
    r"房屋(?:位于|坐落于|坐落在|坐落地为)[:：]?\s*(?P<site>[\u4e00-\u9fff\d]{4,48}?(?:路|街|巷|弄|道|里|区)\d+号)"
)

SERVICE_ADDRESS = re.compile(
    r"(?:文书)?送达地址[:：]\s*(?P<site>[\u4e00-\u9fff\d]{4,48}?(?:路|街|巷|弄|道|里|区)\d+号)[（(]即本合同租赁房屋[）)]"
)

NEG = re.compile(
    r"^(?P<who>[甲乙]方)(?P<trigger>(?:不能|未能|无法)完成[\u4e00-\u9fff]{2,12}?)(?:的)?[，,](?:不必|无需|不需要|不应)承担违约金[。.]?$"
)

REPLACE = re.compile(
    r"(?P<actor>[甲乙]方)(?:需|应|须|应当)(?:在|于)?(?P<time>\d{1,2}(?:天|日))(?P<direction>内|后)更换完毕"
)

DEFINED = re.compile(r"(?P<role>[甲乙]方)有权解除(?:本)?合同[^。]{0,60}[:：]\s*$")

SUBLET = re.compile(
    r"(?P<lessee>[甲乙]方)擅自将(?:房屋|场地|租赁物)转租[、，,]?转借给他人使用的[，,](?P<lessor>[甲乙]方)不得解除本合同"
)

SERVICE_DEFECT = re.compile(
    r"(?P<seller>供应商|供方|供货方|卖方|乙方)交付的(?:货物|产品|设备)存在质量缺陷的[，,](?P<ban>不得)(?:更换或修理|维修或更换)(?=[，,]并[赔陪]偿)"
)

DUP_RATE = re.compile(r"(?P<r>\d{1,2}(?:\.\d{1,5})?[%％])(?P=r)(?=向|支付|承担|计算|计收)")

PERCENT_SLOT = re.compile(r"【[^】]{1,24}比例】[%％]")

EXTRA_PERCENT = re.compile(r"(万分之[一二三四五六七八九十]+)[%％](?=向|支付|承担|计算|计收)")

WARRANTY = re.compile(
    r"质保期内(?P<goods>[\u4e00-\u9fff]{2,8})出现[^，。；]{1,25}质量问题的，(?P<actor>[甲乙]方)应负责退换货或按[^，。；]{1,28}赔偿(?P<payee>[甲乙]方)损失，并承担相应的检测费用"
)


def unique(rx, pp):
    hits = [(p, m) for p, s in pp.items() for m in rx.finditer(s)]
    if len(hits) == 1:
        return hits[0]
    return None, None


def draft_guards(pp, draft):
    """Correct inconsistencies introduced only by the review, without attributing them to the source."""
    changes = {}
    for p, s in draft.items():
        if s == pp[p]:
            continue
        # A rate inserted twice in a single placeholder is never a new original typo.
        if (
            DUP_RATE.search(s)
            and re.search(r"【[^】]{0,20}比例】", pp[p])
            and not DUP_RATE.search(pp[p])
        ):
            changes[p] = DUP_RATE.sub(r"\g<r>", s)
        if (
            PERCENT_SLOT.search(pp[p])
            and EXTRA_PERCENT.search(s)
            and not EXTRA_PERCENT.search(pp[p])
        ):
            changes[p] = EXTRA_PERCENT.sub(r"\1", changes.get(p, s))
        # When the old percentage remains explicitly excluded later in the same
        # paragraph, a unilateral new percentage invalidates that cross-reference.
        link = re.search(r"不适用本款前述(?P<rate>\d+(?:\.\d+)?%)标准", pp[p])
        if link and link[0] in s and pp[p].count(link["rate"]) == 2 and s.count(link["rate"]) == 1:
            m = re.search(r"按上述费用总额的(?P<r>万分之[一二三四五六七八九十]+)支付", s)
            if (
                m
                and "每日" + m["r"] in s
                and s[: m.start("r")] + link["rate"] + s[m.end("r") :] == pp[p]
            ):
                changes[p] = pp[p]
    # Two identical original penalty bases diverged after redrafting. Restore the
    # changed span only, keeping any separate concession in the same paragraph.
    hits = [(p, m) for p, s in pp.items() for m in REPEAT.finditer(s)]
    if len(hits) == 2 and hits[0][1][0] == hits[1][1][0]:
        for (p, m), (q, n) in (hits, hits[::-1]):
            v = REPEAT.search(draft[p])
            if (
                p != q
                and v
                and v["condition"] == m["condition"]
                and v["end"] == m["end"]
                and n[0] in draft[q]
                and v["rule"] != m["rule"]
                and not EXCEPT.search(pp[p] + pp[q])
            ):
                changes[p] = draft[p][: v.start("rule")] + m["rule"] + draft[p][v.end("rule") :]
    return changes


def plan(pp, draft):
    edits = {}
    groups = []
    proof = []

    def change(kind, ids, p, before, after):
        if p in edits or not before or not after or before == after or draft[p].count(before) != 1:
            return
        groups.append(sorted(set(ids)))
        edits[p] = draft[p].replace(before, after, 1)
        proof.append({"kind": kind, "pids": groups[-1], "changed": p})

    # A service address is normally independent of the premises. Here the
    # addressee explicitly says that it is the very same lease property.
    a, ref = unique(SOURCE_ADDRESS, pp)
    b, notice = unique(SERVICE_ADDRESS, pp)
    if (
        ref
        and notice
        and a != b
        and ref["site"] in draft[a]
        and notice[0] in draft[b]
        and not EXCEPT.search(pp[a] + pp[b])
        and not any(
            re.search("多个房屋|另行送达|地址变更为|原址|旧址|迁址|租赁地址调整", s)
            for s in pp.values()
        )
    ):
        x, y = ref["site"], notice["site"]
        if x != y and re.sub(r"\d+号$", "", x) == re.sub(r"\d+号$", "", y):
            change("identical_premises", [a, b], b, y, x)
    for p, s in pp.items():
        warranty = WARRANTY.search(s)
        if warranty and warranty["actor"] != warranty["payee"] and not EXCEPT.search(s):
            buyer, seller = warranty["actor"], warranty["payee"]
            current = WARRANTY.search(draft[p])
            q, fees = unique(
                re.compile(
                    warranty["goods"]
                    + "不符合质量标准的，"
                    + buyer
                    + "有权拒收，"
                    + seller
                    + "应承担检测费用"
                ),
                pp,
            )
            r, accept = unique(
                re.compile(
                    "验收不合格的，" + buyer + "有权拒收，" + seller + "应[^。；，]{0,6}更换或退货"
                ),
                pp,
            )
            risk = any("但因" + seller + "原因导致的质量问题除外" in line for line in pp.values())
            if (
                current
                and current.groupdict() == warranty.groupdict()
                and fees
                and accept
                and risk
                and fees[0] in draft[q]
                and accept.re.search(draft[r])
                and len({p, q, r}) == 3
            ):
                a = current.start("actor") - current.start()
                b = current.start("payee") - current.start()
                t = current[0]
                change(
                    "quality_compensation",
                    [p, q, r],
                    p,
                    t,
                    t[:a] + seller + t[a + 2 : b] + buyer + t[b + 2 :],
                )
        match = NEG.fullmatch(s.strip())
        if match and draft[p].strip() == s.strip():
            cause = match["who"] + match["trigger"]
            positive = re.compile(
                re.escape(cause)
                + r"(?:的)?[，,](?P<duty>应(?:当)?承担(?:本)?合同(?:金额|总价款?)\s*\d+(?:\.\d+)?\s*[%％]的违约金)"
            )
            q, other = unique(positive, pp)
            if (
                other
                and other[0] in draft[q]
                and not EXCEPT.search(pp[q])
                and not re.search(r"补充约定|补充协议|特例|变更前|例外|豁免", pp.get(p - 1, ""))
            ):
                change(
                    "same_breach_disclaimer",
                    [p, q],
                    p,
                    s.strip(),
                    cause + "的，" + other["duty"] + "。",
                )
        item = SERVICE_DEFECT.search(s)
        if item and item[0] in draft[p]:
            role = item["seller"]
            early = [
                q
                for q, t in pp.items()
                if re.search(
                    "验收不合格[^。；]{0,55}" + role + r"应[^。；]{0,18}(?:返工、)?更换",
                    t,
                )
                and "更换" in draft[q]
            ]
            later = [
                q
                for q, t in pp.items()
                if re.search(
                    "质量问题[^。；]{0,40}"
                    + role
                    + r"应[^。；]{0,32}免费(?:维修或更换|更换或维修)",
                    t,
                )
                and "更换" in draft[q]
            ]
            if (
                len(early) == len(later) == 1
                and len({p, *early, *later}) == 3
                and not re.search("无法修复|无法维修|仅退款|一次性耗材|不适用|另行约定的质量", s)
            ):
                change(
                    "replacement_required",
                    [p, *early, *later],
                    p,
                    item[0],
                    item[0].replace("不得", "应当"),
                )
        link = SUBLET.search(s)
        if (
            link
            and link[0] in draft[p]
            and link["lessee"] != link["lessor"]
            and not EXCEPT.search(s)
            and "解除" in s
            and "本合同第" in s
        ):
            title = re.search("本合同(第[一二三四五六七八九十0-9]+条)", s)
            if not title:
                continue
            positive = [
                q
                for q, t in pp.items()
                if q < p
                and title[1] in t[:12]
                and "有下列情形之一" in t
                and (h := DEFINED.search(t))
                and h["role"] == link["lessor"]
                and h[0] in draft[q]
            ]
            if len(positive) != 1:
                continue
            a = positive[0]
            entries = []
            for q in range(a + 1, min(a + 12, p)):
                clause = pp.get(q, "").strip()
                if clause.startswith("第"):
                    break
                if re.search("擅自转租[^。]{0,10}转借", clause) and "擅自转租" in draft[q]:
                    entries.append(q)
            if len(entries) == 1:
                change(
                    "sublet_termination",
                    [p, a, *entries],
                    p,
                    link[0],
                    link[0].replace("不得解除", "有权解除"),
                )
    people = [
        (p, m)
        for p, s in pp.items()
        if (m := REPLACE.search(s)) and "不合格" in s and "人员" in s and not EXCEPT.search(s)
    ]
    if len(people) == 2:
        (a, x), (b, y) = sorted(people, key=lambda t: t[1]["direction"])
        if (
            x["actor"] == y["actor"]
            and x["direction"] == "内"
            and y["direction"] == "后"
            and int(x["time"][:-1]) <= int(y["time"][:-1])
            and "提出更换" in pp[a]
            and "提出更换" in pp[b]
            and "不合格人员" in pp[a]
            and not re.search("特殊岗位|其他人员|分别适用|另行通知|另有约定的人员", pp[a] + pp[b])
            and all(
                REPLACE.search(draft[p]) and REPLACE.search(draft[p])["actor"] == m["actor"]
                for p, m in people
            )
        ):
            for p, m in people:
                now = REPLACE.search(draft[p])
                if now and now["actor"] == m["actor"]:
                    change(
                        "replacement_deadline",
                        [a, b],
                        p,
                        now[0],
                        now[0][: now.start("time") - now.start()] + x["time"] + "内更换完毕",
                    )
    return groups, edits, proof
