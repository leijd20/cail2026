from __future__ import annotations

import re
from datetime import date

from cail_review.checks.duty_checks import EXCEPT, flat
from cail_review.checks.event_deadlines import SPAN

DATE = r"(\d{4})年(\d{1,2})月(\d{1,2})日"

LIMIT = rf"(?:{SPAN}|当日|当天|次日|同时|立即|详见附件|以.{{1,8}}为准|另有约定)"


def season(lines):
    dates = []
    for p, s in lines.items():
        for m in re.finditer(
            r"(?:本合同|本协议)自"
            + DATE
            + r"起生效，于"
            + DATE
            + r"[（(](?:采摘季|收购季)结束[）)]失效",
            s,
        ):
            try:
                a, b = date(*map(int, m.groups()[:3])), date(*map(int, m.groups()[3:]))
            except ValueError:
                continue
            if a < b:
                dates.append((p, a, b))
    return dates[0] if len(dates) == 1 else None


def fills(p, s, t, src, working):
    other = "\n".join(v for pp in (src, working) for i, v in pp.items() if i != p)

    def blocked(topic, margin=24):
        return bool(
            re.search(
                rf"(?:{topic}).{{0,{margin}}}{LIMIT}|{LIMIT}.{{0,{margin}}}(?:{topic})",
                other,
            )
        )

    def pack(mode, replacements, kind="proposal", links=()):
        entries = [(a, b) for a, b in replacements if a in t]
        if not entries or any(t.count(a) != 1 for a, _ in entries):
            return
        result = t
        for before, after in entries:
            result = result.replace(before, after, 1)
        if result != t:
            return result, dict(mode=mode, kind=kind, p=p, links=list(links), replacements=entries)

    if "收购期间自【收购起始日期】至【收购终止日期】" in s:
        span = season(src)
        if (
            span
            and span == season(working)
            and not re.search("收购起始|收购截止|收购开始|收购期为|收购期间自", other)
        ):
            q, a, b = span

            def fmt(x):
                return f"{x.year}年{x.month:02d}月{x.day:02d}日"

            return pack(
                "season",
                [("【收购起始日期】至【收购终止日期】", fmt(a) + "至" + fmt(b))],
                "bounded_proposal",
                [q],
            )

    if (
        "【初稿/修改稿/终稿要求】" in s
        and "【设计技术参数】" in s
        and "平面设计" in s
        and "品牌视觉" in t
        and "海报" in t
    ):
        if not re.search("分辨率|[dD][pP][iI]|尺寸[应为]|交付版本|按附件.{0,5}规格", other):
            return pack(
                "design_format",
                [
                    (
                        "【初稿/修改稿/终稿要求】",
                        "初稿、修改稿各一份及终稿一份（含可编辑源文件）",
                    ),
                    (
                        "【设计技术参数】",
                        "海报A2、PDF、300dpi，标识按等比例矢量源文件交付",
                    ),
                ],
            )
    if (
        "【创意提案次数】" in s
        and "沟通对接方式" in s
        and not re.search("提案次数|提案不少于|仅限.{0,8}沟通", other)
    ):
        return pack(
            "design_meetings",
            [
                ("【创意提案次数】", "2次"),
                ("【会议或线上方式】", "线上会议"),
                ("【书面或线上回执方式】", "双方书面回执"),
            ],
        )
    if "【免费修改次数及范围】" in s and "【初稿提交时间】" in s and "【终稿提交时间】" in s:
        if (
            not re.search(
                "免费修改|初稿提交|完成初稿|终稿提交|终稿交付|额外修改|另收修改费",
                other,
            )
            and "确认" in other
        ):
            # A quote only becomes binding after written approval. Remediation
            # of defective work never consumes a paid change request.
            return pack(
                "design_revisions",
                [
                    ("【免费修改次数及范围】", "原需求内3次，修正不合格项不限次数"),
                    ("【额外修改计费标准】", "双方事前书面确认的逐项报价"),
                    ("【初稿提交时间】", "需求书面确认后5个工作日内"),
                    ("【终稿提交时间】", "修改意见书面确认后5个工作日内"),
                ],
            )
    if (
        "【设计作品许可使用范围】" in s
        and "专有使用权" in s
        and "署名权" in s
        and "第三方购得的设计素材" in other
        and not re.search(
            "仅限.{0,10}(?:境内|地域)|不得.{0,6}修改设计|禁止修改|许可使用期限", other
        )
    ):
        return pack(
            "design_rights",
            [
                (
                    "【设计作品许可使用范围】",
                    "全球范围、作品权利保护期内，甲方可自行或委托修改，保留乙方署名，第三方素材依原授权使用",
                )
            ],
        )

    if "【全部产品交付截止日期】" in s and "【各批次交货期限】" in s and "首批交货时间为，" in s:
        if not re.search(
            "交货计划|首批交货|交付截止|每批交货日|交货日期以|交付日程|分批交货时间|交货期为",
            other,
        ) and not blocked("完成全部产品的交付|交货时间"):
            if all(
                x in t
                for x in (
                    "【全部产品交付截止日期】",
                    "【各批次交货期限】",
                    "首批交货时间为，",
                )
            ):
                return pack(
                    "batch_schedule",
                    [
                        ("在【全部产品交付截止日期】前", "在合同生效后30日内"),
                        (
                            "【各批次交货期限】",
                            "需方书面指定的到货日，均不得晚于上述截止日",
                        ),
                        ("首批交货时间为，", "首批交货时间为合同生效后10日内，"),
                        ("每批交货前提前书面通知", "每批交货前3日书面通知"),
                    ],
                )
    if (
        "【抽样检测比例】" in s
        and "【内在质量问题异议期限】" in s
        and "数量异议应于货到当日提出" in s
    ):
        if re.search(
            "抽样检测比例|检验批次比例|外观异议期|内在质量异议|验收期限为|到货后.{0,12}完成验收",
            other,
        ):
            return
        warranty = [
            i
            for i, u in src.items()
            if "质量保证期限按产品包装标示的保质期执行" in u
            and "质量保证期限按产品包装标示的保质期执行" in working[i]
        ]
        returns = [
            (i, m[1])
            for i, u in src.items()
            if (m := re.search(r"供方应自需方通知之日起(" + SPAN + r")内负责退货或更换", u))
            and m[0] in working[i]
        ]
        if (
            len(warranty) == len(returns) == 1
            and "签收仅表示数量清点" in other
            and "质量异议应于货到" in t
        ):
            k, days = returns[0]
            return pack(
                "quality_acceptance",
                [
                    ("货物到达后完成验收", "货物到达后7日内完成验收"),
                    (
                        "货到后的约定期限内完成数量及外观质量验收",
                        "货到当日完成数量及外观质量验收",
                    ),
                    (
                        "质量异议应于货到后【质量异议期限】内提出",
                        "可经抽检发现的质量异议应于货到后7日内提出",
                    ),
                    (
                        "质量异议应于货到提出",
                        "可经抽检发现的质量异议应于货到后7日内提出",
                    ),
                    ("【抽样检测比例】", "每批数量的10%（不足一件按一件计）"),
                    (
                        "【内在质量问题异议期限】",
                        "自发现之日起7日内，质保期内的索赔权不受影响",
                    ),
                    (
                        "供方在约定期限内换货或退货",
                        "供方自收到需方通知之日起" + days + "内换货或退货",
                    ),
                ],
                "bounded_proposal",
                [warranty[0], k],
            )

    if (
        "【全部产品交货截止日期】" in s
        and "全部产品交付至" in s
        and not re.search(
            r"交货期为|交货截止|交货时间为|交货日期为|交付日程|交付期限为|交货计划|分批交货|交货安排详见",
            other,
        )
        and not blocked("将全部产品交付|完成全部交货|最迟交货")
    ):
        return pack("delivery_date", [("于【全部产品交货截止日期】前", "于合同生效后15日内")])
    if (
        re.search(r"交货时间[：:]。?$", s)
        and "收到款后安排生产" in other
        and "作定金" in other
        and not blocked("交货时间|交货期|安排生产|交货日|完成交付")
    ):
        return pack(
            "deposit_production",
            [
                ("供方收到定金后____日内交货", "供方收到定金后30日内交货"),
                ("交货时间：。", "交货时间：供方收到定金后30日内交货。"),
            ],
        )
    if (
        "【包装材质】" in s
        and "大米" in t
        and "每袋净重" in s
        and any(re.search(r"产品名称[：:](?:进口)?大米", v) for v in working.values())
        and any("大米购销合同" in v or "《大米》" in v for v in src.values())
        and not re.search("包装材料|内袋|外袋|编织袋|包装材质", other)
    ):
        return pack("bag_material", [("【包装材质】", "食品接触用聚乙烯内袋和编织外袋")])

    if (
        "向乙方支付租赁保证金人民币" in s
        and "按本条第（1）款约定时间足额缴纳租赁保证金" in other
        and not blocked("支付租赁保证金|保证金缴纳时间|保证金缴纳期限|租赁保证金支付")
    ):
        if re.fullmatch(
            r"[（(]1[）)]甲方向乙方支付租赁保证金人民币[\d,.]+元[（(]大写：[^）)]+[）)]。",
            s,
        ):
            return pack(
                "security_due",
                [
                    (
                        "甲方向乙方支付租赁保证金人民币",
                        "甲方应于本合同签订当日向乙方支付租赁保证金人民币",
                    )
                ],
            )
    if "垫付" in s and "逾期返还" in s and not blocked("垫付方|偿还垫付|返还垫付|垫付款"):
        return pack(
            "expense_reimbursement",
            [("收到相关缴费凭据后向垫付方返还", "收到相关缴费凭据后5日内向垫付方返还")],
        )
    if "《工作任务单》后确认任务接收" in s and not blocked("工作任务单|接收任务|任务接收"):
        return pack(
            "work_order_receipt",
            [
                (
                    "《工作任务单》后确认任务接收",
                    "《工作任务单》后1个工作日内确认任务接收",
                )
            ],
        )
    if "差旅住宿费发票" in s and "进行审核并结算" in s and not blocked("差旅|报销|差旅结算"):
        return pack(
            "travel_invoice",
            [("由甲方对费用的合理性", "由甲方在收到发票后5个工作日内对费用的合理性")],
        )
    if (
        "按周期交付" in s
        and "工作报告" in s
        and not re.search(
            "定期按|交付周期|报告周期|每[月周季度年].{0,14}(?:交付|报告)|按[月季周].{0,15}交付",
            other,
        )
    ):
        if "每季度支付当期服务费用" in other:
            return pack("periodic_report", [("按周期交付", "于每季度末交付当季")])
    if (
        "出具验收意见" in s
        and "逾期" in s
        and "限期整改" in s
        and not blocked("验收意见|核验期限|整改期限|完成整改")
    ):
        return pack(
            "reprocessing",
            [
                ("收到交付材料出具验收意见", "收到交付材料后5个工作日内出具验收意见"),
                ("限期整改重处理", "应在收到整改通知后5个工作日内整改并重新处理"),
            ],
        )
    if (
        "服务周期结束后开展整体终验" in s
        and "最终结算" in s
        and not blocked("整体终验|最终验收|终验期限")
    ):
        return pack(
            "final_acceptance",
            [("服务周期结束后开展整体终验", "服务周期结束后10个工作日内开展整体终验")],
        )
    if (
        "货物到达指定地点后的约定期限内完成外观验收" in s
        and "内在质量检测验收期限" in s
        and not blocked("外观验收|外观检测|外观异议")
    ):
        return pack(
            "visual_acceptance",
            [
                (
                    "货物到达指定地点后的约定期限内完成外观验收",
                    "货物到达指定地点后3日内完成外观验收",
                )
            ],
        )
    if (
        "解除合同" in s
        and "逾期未行使的视为放弃" in s
        and "解除权应" not in t
        and not re.search("解除权.{0,18}(行使|期限)|解除事由|行使解除权", other)
    ):
        if re.search("守约方有权书面通知对方解除合同", s):
            return pack(
                "exercise_right",
                [
                    (
                        "逾期未行使的视为放弃",
                        "解除权应自知道或应当知道解除事由之日起30日内行使，逾期未行使的视为放弃",
                    )
                ],
            )
    if (
        "解除合同通知的一方" in s
        and "逾期不答复" in s
        and not blocked("书面答复|变更通知|答复期限|变更或解除")
    ):
        return pack(
            "amendment_reply",
            [
                (
                    "解除合同通知的一方，应做出书面答复",
                    "解除合同通知的一方，应在收到通知后7日内做出书面答复",
                )
            ],
        )


def plan(pars, draft, missing):
    edits = {}
    proof = []
    src = {p: flat(s) for p, s in pars.items()}
    working = {p: flat(s) for p, s in draft.items()}
    for p in sorted(missing):
        if p not in pars or EXCEPT.search(src[p] + working[p]):
            continue
        fill = fills(p, src[p], draft[p], src, working)
        if fill:
            text, details = fill
            edits[p] = text
            proof.append(details)
    return edits, proof
