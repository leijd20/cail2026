from __future__ import annotations

import re
from dataclasses import dataclass

from cail_review.rules import fixed_installments
from cail_review.rules.rematch import apply_form_changes, indices

MISSING = "missing_element"

SKIP = re.compile(
    r"另有约定|另行约定|原约定已|不适用|无需提前|无需通知|无须通知|无须提前|作废|示例|仅供参考|无需另行|由双方另行|见附件|按附件|具体以|不受期限|不受时间|按(?:照)?(?:本合同)?第.{1,6}条|不设期限"
)

WHEN = r"(?:[一二三四五六七八九十百两\d]+(?:个)?(?:自然|工作)?(?:日|天|小时|周|月|年)|次日|当日|当天|即日|当场|立即|即时|同步|在合理期限内|【[^】]{0,18}(?:天数|日数|期限|时间)[^】]{0,5}】)"

DATE = re.compile(WHEN)


@dataclass(frozen=True)
class Gap:
    name: str
    target: str
    period: str
    competing: str
    context: str = ""
    prior: str = ""


GAPS = (
    Gap(
        "renewal_request",
        r"(?:应当?[于在]|在)(?:本合同|租赁期|租期)(?:届满|期满|满)前()，?(?:向[甲乙]方提出(?:书面)?(?:续租)?(?:申请|要求)|书面通知[甲乙]方)",
        "30日",
        r"续租申请|租赁期(?:届)?满前|租期届满前|本合同期满前|续租(?:通知|期限)|继续承租",
        r"续租|继续承租|继续租赁|继续租用",
    ),
    Gap(
        "request_before_reply",
        r"(?:有意|要求|希望|拟)(?:在租赁期满后)?续租的，(?:应当?|须)()书面通知[甲乙]方",
        "于租赁期满前30日",
        r"(?:有意|希望|拟)续租|书面通知[甲乙]方.{0,6}续租|续租申请期限|续租通知期限",
        r"期满前.{0,20}书面答复",
    ),
    Gap(
        "renewal_letter",
        r"(?:需|拟|要求)继续租用[^，。；]{0,10}的，(?:应当?|须)()向[甲乙]方发出书面协商函",
        "于租赁期满前30日",
        r"协商函|续租申请期限|续租通知期限|租期届满前",
        r"续租",
    ),
    Gap(
        "nonrenewal",
        r"(?:无再出租意愿|不再出租)的，(?:应当?|需|须)()(?:书面)?告知[甲乙]方",
        "至少提前30日",
        r"无再出租意愿|不再出租.*?告知|不续租通知|不再续租",
        r"租赁期满|租期届满",
    ),
    Gap(
        "exceptional_termination",
        r"解除方应当?()（立即解除情形除外）向(?:对方|另一方)送达《(?:合同)?解除通知书》",
        "在解除事由发生后5个工作日内",
        r"解除方应|解除通知期限|解除事由发生后|提前.{0,10}送达《合同解除通知书》",
    ),
    Gap(
        "advance_termination",
        r"提前()发出书面通知予以终止",
        "30日",
        r"提前.{0,16}(?:书面通知.{0,4}终止|终止合同)|终止通知期",
        r"提出终止合同",
        r"提前" + WHEN + r"[^。；]{0,12}书面通知",
    ),
    Gap(
        "notice_change",
        r"(?:变更(?:联系方式|送达地址|地址)|(?:收货)?地址变更)的?，(?:[甲乙供需]方)?(?:应当?|须)(?:提前|事先)()书面通知(?:对方|[甲乙供需]方)",
        "3个工作日",
        r"变更(?:联系方式|送达地址|地址)|(?:收货)?地址变更|联系方式发生变化",
        r"送达地址|快递|运费|交货地点|有效送达|书面通知一经",
    ),
    Gap(
        "receiving_agent",
        r"变更(?:指派人员|收货人|履约代表)的，(?:应当?|须)提前()书面通知对方",
        "3个工作日",
        r"变更(?:指派人员|收货人|履约代表)|变更授权|更换收货人",
        r"授权文件|授权委托书",
    ),
    Gap(
        "delivery_advice",
        r"提前()书面通知[甲乙供需]方具体(?:交货|交付)日期",
        "3日",
        r"提前.{0,10}通知.{0,8}(?:提货时间|交货日期|交付日期)|交货通知期限|交付通知期限",
    ),
    Gap(
        "delay_advice",
        r"(?:迟延|延迟|延期)交货的，(?:应|须)提前()书面通知[甲乙供需]方",
        "3日",
        r"(?:迟延|延迟|延期)交货.{0,13}通知|延期通知",
        r"书面同意|否则.{0,6}违约",
    ),
    Gap(
        "special_service",
        r"(?:工作时间内|工作日内)提前()通知[甲乙]方(?=，否则)",
        "1个工作日",
        r"非工作时间|标准工作时间以外|另行预约|加班通知",
        r"工作时间以外.{0,45}有权拒绝",
    ),
    Gap(
        "force_majeure",
        r"(?:受影响(?:一)?方|不能完全履行本合同义务时，)应当?()通知(?:对方|另一方)(?=[，。；])",
        "在不可抗力发生后3日内",
        r"不可抗力.{0,24}通知|受影响(?:一)?方.{0,15}通知|不可抗力通知期限",
        r"不可抗力",
    ),
    Gap(
        "latent_defect",
        r"应(?:当)?在发现(?:隐蔽)?缺陷后()书面通知[甲乙供需]方",
        "7日内",
        r"发现(?:隐蔽)?缺陷|发现隐蔽质量|隐蔽缺陷通知",
        r"隐蔽质量|隐蔽缺陷",
    ),
    Gap(
        "invoicing",
        r"(?:应当?|须)在(?:供货|交货|交付)后()向[甲乙供需]方(?:提供|开具)(?:等额)?(?:有效)?增值税发票",
        "5个工作日内",
        r"开票期限|开具.{0,9}发票|交货后.{0,8}提供.{0,7}发票|供货后.{0,8}提供.{0,7}发票",
        r"收到发票后|未按约定开具发票",
    ),
    Gap(
        "acceptance_balance",
        r"验收合格后()付(?:清剩余|剩余|尾款|\d{1,2}[%％]货款)",
        "7个工作日内",
        r"尾款|验收合格后|余款支付期限|付清货款",
        r"调试完毕|安装完成",
    ),
    Gap(
        "payment_cycle",
        r"支付时间[：:][甲乙供需]方应于每季度()支付当期(?:服务费|租金|货款)",
        "最后一个工作日",
        r"季度支付|季度末支付|季度费用支付|每季度.{0,15}日前|每季付款|季度付款|支付时间",
    ),
    Gap(
        "complaint_reply",
        r"[甲乙]方(?:须|应当?)()给出处理结果并反馈",
        "在收到投诉后3个工作日内",
        r"收到投诉|服务投诉|投诉处理|答复期限",
        r"投诉",
    ),
    Gap(
        "remedy_before_deduction",
        r"[甲乙]方须()无偿整改。整改后仍不达标",
        "在收到整改通知后7日内",
        r"整改期限|整改期|无偿整改|重新整改",
        r"验收.{0,35}不达标",
        r"(?:给予|享有).{0,10}" + WHEN + r"的整改期",
    ),
    Gap(
        "proof_window",
        r"通知(?:对方|另一方|其他各方)，?并(?:应当?)?在()，?(?:向(?:对方|另一方))?(?:提交|提供|出具)",
        "15日内",
        r"提供(?:相关)?证明|提交证明|出具证明|不可抗力.{0,6}证明",
        r"不可抗力",
    ),
    Gap(
        "notice_after_change",
        r"(?:自|从|在)变更(?:之日)?(?:起|后)()以?(?:书面形式|书面)通知(?:另一方|对方)",
        "3日内",
        r"变更之日起|变更后.{0,12}书面(?:形式)?通知|通知期限",
        r"地址|电子邮箱|联系方式|联系人|收件人",
    ),
    Gap(
        "handover",
        r"验收合格后()，(?:[甲乙供需]方|买受人)(?:应当?)?向(?:[甲乙供需]方|出卖人)支付(?:剩余)?(?:合同|货款)",
        "5个工作日内",
        r"验收合格后|支付余款|尾款支付|支付期限",
    ),
    Gap(
        "inspection_feedback",
        r"(?:并|应当?|须)在()将验收结果(?:书面)?通知",
        "3日内",
        r"验收期限|验收结果.{0,4}通知|验收异议",
        r"逾期|验收期限|应在|验收不合格",
    ),
    Gap(
        "advance_delivery",
        r"提前交货的，(?:[甲乙供需]方|出卖人|卖方)(?:应当?|须)提前()通知",
        "3日",
        r"提前交货|提前送货",
    ),
    Gap(
        "refund",
        r"(?:应当?|须)?(?:自|于)(?:收到|接到)?(?:[甲乙供需]方|委托人|受托人)?(?:书面|解除合同)通知(?:送达之日起|后)()(?:按本合同约定)?(?:予以)?退还",
        "7个工作日内",
        r"退款期限|通知后.{0,18}退还|通知送达之日起.{0,12}退还",
    ),
)


def compact(s):
    return re.sub(r"\s+", "", s)


def exempt(s):
    # An independent negotiation of fees or renewal terms does not set the
    # advance-notice interval. Keep a veto if the time is actually reserved.
    s = re.sub(r"由双方另行(?:商议|协商)(?=续租事宜)", "", s)
    s = re.sub(
        r"(?:服务费|费用|价款|报酬)(?:由双方)?另行(?:商议|协商|约定)(?=[。；，]|$)",
        "",
        s,
    )
    return bool(SKIP.search(s))


def conflicting(gap, pp, p, match):
    span = match[0]
    start = match.start(1) - match.start()
    completed = re.compile(
        re.escape(span[:start]) + WHEN + r"(?:内|前|之前)?" + re.escape(span[start:])
    )
    for q, t in pp.items():
        if completed.search(t):
            return True
        if (
            not (q == p and span in t)
            and not re.search(gap.competing, t)
            and not (gap.name == "proof_window" and "不可抗力" in t)
        ):
            continue
        for clause in re.split(r"[；。;\n]", t):
            if (
                not (q == p and span in clause)
                and not re.search(gap.competing, clause)
                and not (gap.name == "proof_window" and "不可抗力" in clause)
            ):
                continue
            if exempt(clause):
                return True
            if gap.name == "delivery_advice":
                # The recipient's pickup window starts only after notice.
                clause = re.sub(
                    r"[，,][甲乙供需]方应在接到通知后" + WHEN + "内完成提货", "", clause
                )
                if "提前" in clause:
                    clause = clause[clause.index("提前") :]
            if q == p and span in clause:
                clause = clause.replace(span, "", 1)
            if DATE.search(clause) and re.search(
                r"提前"
                + WHEN
                + r"|"
                + WHEN
                + r"(?:前|之前|内|以前)|(?:期满|届满)前"
                + WHEN
                + r"|收到.{0,10}后"
                + WHEN
                + r"|(?:期限|通知期|截止日)[为：:]?"
                + WHEN
                + r"|当日|当天|立即通知|同步通知|不迟于|截止至|最迟",
                clause,
            ):
                return True
    return False


def lease_days(pp):
    return [
        int(n)
        for s in pp.values()
        for n in re.findall(r"租赁期限(?:（有效期）)?(?:共计|为|共|计|：)(\d{1,4})天", s)
    ]


def plan(pars, current, missing):
    raw = {p: compact(s) for p, s in pars.items()}
    draft = {p: compact(s) for p, s in current.items()}
    edits = {}
    adds = set()
    audit = {}
    for p, s in raw.items():
        if not s or p in missing:
            continue
        for gap in GAPS:
            hits = list(re.finditer(gap.target, s))
            if len(hits) != 1:
                continue
            m = hits[0]
            scope = "".join(raw.get(q, "") for q in range(p - 1, p + 2))
            if gap.context and not re.search(gap.context, scope):
                continue
            part = (
                re.split("[。；;]", s[: m.start()])[-1]
                + m[0]
                + re.split("[。；;]", s[m.end() :])[0]
            )
            if exempt(part) or conflicting(gap, raw, p, m):
                continue
            quote = m[0]
            term = gap.period
            if gap.name.startswith("renewal") or gap.name in {
                "request_before_reply",
                "nonrenewal",
            }:
                days = lease_days(draft)
                if len(set(days)) > 1 or (days and days[0] < 7):
                    continue
                if days and days[0] <= 60:
                    term = term.replace("30日", "3日")
            value = draft[p]
            at = m.start(1) - m.start()
            completed = quote[:at] + term + quote[at:]
            if completed in value and completed not in s and quote not in value:
                # The upstream editor can already have filled this interval
                # while reviewing a different problem in the same paragraph.
                term = None
            elif gap.prior and re.search(gap.prior, value) and not re.search(gap.prior, s):
                term = None
            elif value.count(quote) == 1 and not conflicting(gap, draft, p, m):
                at = value.index(quote) + m.start(1) - m.start()
                offsets = [i for i, x in enumerate(current[p]) if not x.isspace()]
                offset = offsets[at - 1] + 1
                before = current[p][:offset]
                if gap.name == "notice_change" and value[:at].endswith("事先"):
                    before = current[p][: offsets[at - 2]] + "提前"
                edits[p] = before + term + current[p][offset:]
            else:
                continue
            adds.add(p)
            record = audit.setdefault(gap.name, dict(changed=[], checks=[]))
            record["changed"].append(p)
            record["checks"].append(dict(p=p, proposal=term, retained=term is None))
            break
    return adds, edits, audit


def apply_periods(cid, pars, result, *, audit=None):
    labels, records = indices(result["localization"], result["revision"])
    current = {p: records.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    marked = {p for p in pars if MISSING in labels.get((cid, p), set())}
    adds, edits, details = plan(pars, current, marked)
    flagged = {p for p in pars if "inconsistency" in labels.get((cid, p), set())}
    if len(flagged) >= 2:
        amounts, proof = fixed_installments.reconcile(pars, {**current, **edits}, flagged)
        if amounts:
            edits.update(amounts)
            details["fixed_installments"] = dict(changed=sorted(amounts), checks=[proof])
    if audit is not None:
        audit.update(details)
    return apply_form_changes(cid, pars, result, adds, edits)
