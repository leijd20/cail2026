from __future__ import annotations

import re

EXCEPT = re.compile(
    r"另行约定|另有约定|部分委托|反向|相互提交|各自提交|例外|代为履行|转委托|另行指定|示例|假设|原合同|已变更|作废"
)


def flat(s):
    return re.sub(r"\s+", "", s)


def one(pp, rx):
    hits = [(p, m) for p, s in pp.items() if (m := re.search(rx, s))]
    return hits[0] if len(hits) == 1 else (None, None)


def orientations():
    return (("甲方", "乙方"), ("乙方", "甲方"))


def design(sources, draft):
    for owner, studio in orientations():
        # Verify two distinct steps of the same creative process. A heading alone
        # is insufficient. A written exception or dual submission prevents edits.
        direct, _ = one(sources, owner + r"委托" + studio + r"承担.{0,8}设计工作")
        production, _ = one(
            sources,
            studio
            + r"提交的[^。；]{0,24}设计稿[^。；]{0,25}经"
            + owner
            + r"[^。；]{0,14}签字确认[^；。]{0,7}定稿",
        )
        confirm, _ = one(sources, studio + r"(?:没有|未)按照" + owner + r"书面意见进行修改")
        handoff, _ = one(sources, studio + r"按约定完成创作任务并提交" + owner)
        lead, sign = (direct, confirm) if direct and confirm else (production, handoff)
        if not lead or not sign or lead == sign:
            continue
        if any(
            re.search(
                studio
                + r"委托"
                + owner
                + r"承担.{0,8}设计工作|双方.{0,10}各自提交|相互提交设计稿|共同提交设计稿|分工另有约定",
                s,
            )
            for s in sources.values()
        ):
            continue
        if any(EXCEPT.search(sources[k]) for k in (lead, sign)):
            continue
        order, _ = one(sources, studio + r"(?:需|须|应)在收到" + owner + r"《工作任务单》后")
        if order:
            issue = studio + r"根据[^。；]{0,22}制定工作计划并向" + owner + r"下达工作单"
            p, _ = one(sources, issue)
            if p and p != order and not EXCEPT.search(sources[p] + draft[p]):
                m = re.search(issue, draft[p])
                if m:
                    fixed = owner + m[0][len(studio) :].replace(
                        "向" + owner + "下达", "向" + studio + "下达"
                    )
                    yield (
                        "issue_work_order",
                        p,
                        [order],
                        draft[p][: m.start()] + fixed + draft[p][m.end() :],
                    )
        # The submitter and the party commenting on that submission cannot
        # exchange functions mid-clause. Scope replacement to the named verbs.
        pattern = r"(?P<critic>[甲乙]方)有权(?:及时)?对(?P<author>[甲乙]方)(?:所)?提交的[^；。]{0,34}设计稿[^；。]{0,36}提出[^；。]{0,15}修改意见[^；。]{0,7}[，,](?P<editor>[甲乙]方)据此进行修改"
        for p, s in sources.items():
            if p in (lead, sign) or EXCEPT.search(s + draft[p]):
                continue
            m = re.search(pattern, s)
            if not m or (m["critic"], m["author"], m["editor"]) != (
                studio,
                owner,
                owner,
            ):
                continue
            t = draft[p]
            spans = list(re.finditer(pattern, t))
            if len(spans) != 1:
                continue
            span = spans[0]
            for name, party in (
                ("editor", studio),
                ("author", studio),
                ("critic", owner),
            ):
                t = t[: span.start(name)] + party + t[span.end(name) :]
            signoff = one(
                sources,
                r"对"
                + studio
                + r"提交的设计稿，"
                + owner
                + r"可在提交后的(?P<days>[0-9一二三四五六七八九十]+个?工作日)内提出[^。；]{0,16}修改意见",
            )[1]
            # Limit the tail to the same explicitly linked exchange of opinions.
            follow = re.compile(
                r"(?P<r>[甲乙]方)的建议与意见应尊重(?P<a>[甲乙]方)的专业经验[^。；]{0,12}并应考虑(?P<b>[甲乙]方)工作周期[^。；]{0,9}在(?P<c>[甲乙]方)提交设计稿后的(?P<period>\d+个工作日)内提出，以便(?P<d>[甲乙]方)有足够时间"
            )
            if tail := follow.search(t):
                if not signoff:
                    continue
                for name, party in (
                    ("d", studio),
                    ("period", signoff["days"]),
                    ("c", studio),
                    ("b", studio),
                    ("a", studio),
                    ("r", owner),
                ):
                    t = t[: tail.start(name)] + party + t[tail.end(name) :]
                t = t.replace(
                    "直至" + studio + "签字确认方可定稿",
                    "直至" + owner + "签字确认方可定稿",
                )
            if t != draft[p]:
                yield "design_approval", p, [lead, sign], t


def supplier(sources, draft):
    # The contracting supplier, the appointed delivery unit and the receiving
    # unit can differ. Require a direct sale with seller delivery selected.
    for seller, buyer in orientations():
        parties = []
        for kind, party in (("供方", seller), ("需方", buyer)):
            i, m = one(
                sources,
                rf"^{kind}[（(]{party}[）)》][：:](?P<name>[^，,。；]{{2,50}}?公司)[，,]",
            )
            if not i or m["name"] not in flat(draft[i]):
                break
            parties.append((i, m["name"]))
        if len(parties) != 2 or parties[0][1] == parties[1][1]:
            continue
        (a, send), (b, get) = parties
        deal, _ = one(sources, buyer + "购买" + seller + "产品")
        if not deal or any(
            re.search("代为交货|第三方交货|委托交货|委托发货|实际供货单位|委托生产", s)
            for s in sources.values()
        ):
            continue
        for p, s in sources.items():
            if (
                EXCEPT.search(s)
                or "交货方法" not in s
                or not re.search(r"按下列第[（(]1[）)]项执行[：:][（(]1[）)]" + seller + "送货", s)
            ):
                continue
            wrong = "交货单位：" + get
            if not (
                s.count(wrong) == 1
                and draft[p].count(wrong) == 1
                and seller + "送货" in draft[p]
                and "接货单位" in s
            ):
                continue
            yield (
                "delivery_unit",
                p,
                [a, b],
                draft[p].replace(wrong, "交货单位：" + send, 1),
            )


def recovered(sources, draft):
    """Source contradictions already repaired in other channels. Avoid generic swaps."""
    ids = list(sources)
    for i, p in enumerate(ids):
        s = sources[p]
        t = flat(draft[p])
        if s == t or EXCEPT.search(s + t):
            continue
        prev = ids[i - 1] if i else None
        header = sources.get(prev, "")
        for a, b in orientations():
            if (
                re.search(a + r"(?:其他)?(?:权利义务|义务)$", header)
                and (a + "支付服务费用") in s
                and "向" + a + "支付服务费用" in s
                and "向" + b + "支付服务费用" in t
            ):
                q = next(
                    (q for q, v in sources.items() if a + "支付合同总额" in v and b + "完成" in v),
                    None,
                )
                if q and q != p:
                    yield "fee_recipient", p, [prev, q], draft[p]
            if re.search(a + r"义务$", header):
                if (
                    "提交营业执照副本" in s
                    and "招聘岗位" in s
                    and b + "应向" + a + "提交" in s
                    and a + "应向" + b + "提交" in t
                ):
                    q = next(
                        (
                            q
                            for q, v in sources.items()
                            if a + "需要提供委托职位" in v and b + "应按" + a in v
                        ),
                        None,
                    )
                    if q:
                        yield "employer_materials", p, [prev, q], draft[p]
                if (
                    "资料和协助" in s
                    and b + "须与" + a + "合作并为" + a in s
                    and a + "须与" + b + "合作并为" + b in t
                ):
                    yield "cooperation_duty", p, [prev], draft[p]
            if (
                a + "承担范围" in s
                and "自然损耗" in s
                and "非因" + b + "原因" in s
                and "由" + b + "负责免费维修" in s
                and "由" + a + "负责免费维修" in t
            ):
                yield "repair_allocation", p, [], draft[p]
            if (
                "质量不符" in s
                and "次品率" in s
                and a + "违约：" in header
                and b + "应负责返工或更换" in s
                and a + "应负责返工或更换" in t
            ):
                q = next(
                    (q for q, v in sources.items() if "抽检" in v and a + "应负责返工或更换" in v),
                    None,
                )
                if q and q != p:
                    yield "defect_responsibility", p, [q, prev], draft[p]
            if (
                "广告安装前" in s
                and b + "需把广告样品内容交" + a in s
                and a + "需把广告样品内容交" + b in t
            ):
                q = next(
                    (q for q, v in sources.items() if "广告项目由" + a + "独家制作" in v),
                    None,
                )
                k = next((q for q, v in sources.items() if a + "负责办理与广告" in v), None)
                if q and k:
                    yield "advertising_approval", p, [q, k], draft[p]


def draft_order(sources, draft):
    """Resolve conflicting prerequisites introduced or left in an edited clause."""
    for p, text in draft.items():
        raw = sources[p]
        if raw == flat(text) or EXCEPT.search(raw + text):
            continue
        other = "\n".join(s for i, s in draft.items() if i != p)
        # Do not conflate approval copies with files explicitly released on payment.
        payment = re.search(
            r"(?P<studio>[甲乙]方)在收到(?:相应款项|尾款)后，将(?:所有涉及之|全部)设计文件移交(?:于|给)(?P<owner>[甲乙]方)；"
            r"(?P=owner)支付尾款前，(?P=studio)应已交付全部设计成果并经(?P=owner)验收合格；",
            text,
        )
        if payment and payment["studio"] != payment["owner"]:
            owner, studio = payment["owner"], payment["studio"]
            rights = owner + r".{0,15}支付全部服务费用后.{0,25}所有权"
            q, _ = one(sources, rights)
            if (
                q is not None
                and q != p
                and re.search(rights, flat(draft[q]))
                and "支付尾款前" not in raw
                and "设计文件移交" in raw
                and not re.search(
                    r"验收稿|预览稿|带水印|验收副本|仅供验收|(?:付清|收齐|结清|收到尾款).{0,15}(?:源文件|交付)|源文件.{0,15}(?:付清|尾款)",
                    other + "\n" + raw,
                )
            ):
                revised = re.sub(
                    r"^(?:项目)?(?:[A-Za-z0-9]{1,10}系统|全部|所有|本项目)设计完成，(?="
                    + owner
                    + r"须向"
                    + studio
                    + r"支付合同剩余尾款)",
                    "全部设计工作完成并经" + owner + "验收合格后，",
                    text[: payment.start()],
                    count=1,
                )
                if revised != text[: payment.start()]:
                    revised += (
                        f"{studio}应于{owner}支付尾款前将包括全部设计文件在内的设计成果移交给{owner}验收；"
                        + text[payment.end() :]
                    )
                    yield "design_settlement", p, [q], revised
                    continue
        # Silence on this round of feedback is distinct from signed final approval.
        review = re.search(
            r"(?P<client>[甲乙]方)可在提交后的\d+个工作日内提出认可、异议或修改意见，"
            r"(?P<late>逾期提出的意见无效，否则视为(?P=client)已确认相关工作成果)；"
            r"(?P<studio>[甲乙]方)需在(?P=client)签字确认相关工作成果确认函后方可定稿",
            text,
        )
        if (
            review
            and review["client"] != review["studio"]
            and "设计稿" in raw
            and "否则视为" in raw
            and re.search(review["client"] + r".{0,10}签字确认.{0,5}定稿", other)
        ):
            revised = text.replace(
                review["late"],
                "逾期未提出异议或修改意见的，视为对本轮设计稿无异议",
                1,
            )
            yield "approval_sequence", p, [], revised
            continue
        # The invoice comes after this very payment. A different installment or
        # an express invoice-first condition requires a separate analysis.
        refusal = "拒绝支付对应未开票部分的款项"
        if (
            refusal in text
            and "拒绝支付任何款项" in raw
            and re.search(r"供方应在收到货款后\d+天内开具等额.{0,8}发票给需方", raw)
            and re.search(r"供方应在收到货款后\d+天内开具等额.{0,8}发票给需方", text)
            and "需方有权" + refusal in text
            and "供方应予重新开具" in text
            and not re.search(
                r"先票|先开票|先行开具|发票.{0,8}后.{0,10}付|收到发票|后续款项|下一期",
                text + "\n" + other + "\n" + raw,
            )
        ):
            yield (
                "post_payment_invoice",
                p,
                [],
                text.replace(
                    refusal,
                    "要求供方补开或重开发票，但不得以此拒付按约应先支付的货款",
                    1,
                ),
            )


def plan(pars, draft):
    draft = {p: draft.get(p, s) for p, s in pars.items()}
    edits = {}
    proof = []
    groups = []
    sources = {p: flat(s) for p, s in pars.items()}
    for search in (design, supplier, recovered):
        for mode, p, links, t in search(sources, draft):
            if p in edits:
                continue
            group = sorted(set([p, *links]))
            groups.append(group)
            if draft[p] != t:
                edits[p] = t
            proof.append(dict(mode=mode, p=p, links=group, edited=p in edits))
    for mode, p, links, text in draft_order(sources, draft):
        if p not in edits:
            edits[p] = text
            proof.append(dict(mode=mode, p=p, links=sorted([p, *links]), edited=True))
    for p, t in draft.items():
        for before, after, context in [
            ("设计他人著作权", "涉及他人著作权", r"肖像权.{0,4}图文资料"),
            ("必需返修或重新包装", "必须返修或重新包装", r"包装不符合"),
            ("作出纪录", "作出记录", r"交接手续.{0,12}双方签字"),
            ("合同签定", "合同签订", r"合同签定(?:时|地)"),
        ]:
            if before in pars[p] and before in t and re.search(context, t):
                edits[p] = edits.get(p, t).replace(before, after)
                proof.append(
                    dict(
                        mode="word_usage",
                        p=p,
                        links=[p],
                        edited=True,
                        before=before,
                        after=after,
                    )
                )
    return groups, edits, proof
