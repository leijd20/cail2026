from __future__ import annotations

import re
from collections import defaultdict

from cail_review.checks.judgment_pair import ordered

DEADLINE = "期限"

ACCOUNT = "收款账号"

CONSEQUENCE = re.compile(
    r"视[为同作]|即[为属]|推定|默认(?:同意|通过|认可)|自动(?:放弃|丧失|失效|生效)|(?:丧失|放弃)(?:该项)?(?:异议|解除|索赔|续约)权"
)

HOLDER = re.compile(
    r"户\s*名|账户(?:的)?名称|帐户(?:的)?名称|账\s*号名称|开户(?:名称|单位|名)|收款单位|收款人"
)

BANK = re.compile(r"开户(?:银\s*行|行)|开\s*户\s*银\s*行")

PAY = re.compile(r"汇至|汇入|转账|转帐|指定.{0,8}(?:账号|账户)|收款|支付|付款|划入|结算账户")

MARK = re.compile(r"【([^【】]{1,40})】|\[([^\[\]]{1,40})\]")


def slots(t):
    return {x[1] or x[2] for x in MARK.finditer(t)}


LATE = re.compile(
    r"逾期|届满|超过(?:约定|规定|上述|前述)(?:的)?(?:期限|时间|时限|日期)|(?:约定|规定|定规|验收|检验|检查|异议|催告|上述|该|此)(?:的)?(?:时间|期限|期间|期)内|[日天]内.{0,14}(?:仍|未)|(?:[日天]后).{0,6}仍未|[到期]满前"
)

BANK_NUM = re.compile(
    r"(?:银行)?(?:账\s*[号戶户]|帐\s*[号户])(?:号码)?\s*(?:[：:]|为|是)\s*[【\[]?\s*(?:[0-9０-９XxＸ＊*][ \t\-]*){5,}"
)

OWNER = re.compile(
    r"(?P<role>甲方|乙方|丙方|丁方|出卖人|买受人|出租人|承租人|委托人|受托人|发包人|承包人|供方|需方|买方|卖方|采购人|供应商)(?:的|指定的|收款)?(?:户\s*名|账户名称|收款单位|开户名称)\s*[：:]"
)


def timer_cues(s):
    cues = []
    for m in CONSEQUENCE.finditer(s):
        l = max(s.rfind(ch, 0, m.start()) for ch in "。！？；;\n") + 1
        end = re.search(r"[。！？；;\n]", s[m.end() :])
        h = m.end() + end.start() if end else len(s)
        condition = s[l : m.start()]
        local = s[max(0, l - 130) : m.start()]
        if re.search(
            r"(?:托管|资金监管|专户监管)协议(?:中|所)?(?:规定|约定|载明)的(?:确认|办理|反馈)?(?:时间|期限|时限)内",
            local,
        ) and not re.search(r"未生效|作废|未签订", local):
            continue
        if re.search(r"致使.{0,25}(?:减少|毁损|灭失|受损)", condition):
            continue
        if not LATE.search(condition[-78:]):
            continue
        if re.match(r".{0,3}违约(?:责任|行为)?(?:$|[，。、])", s[m.end() : h]):
            continue
        cues.append(s[max(l, m.start() - 95) : min(h, m.end() + 30)].strip())
    return list(dict.fromkeys(cues))


def bank_cues(s):
    if not (BANK.search(s) and HOLDER.search(s)):
        return []
    owners = list(OWNER.finditer(s))
    out = []
    if owners:
        for i, m in enumerate(owners):
            h = owners[i + 1].start() if i + 1 < len(owners) else len(s)
            g = re.split(r"[。！？\n]", s[m.start() : h], maxsplit=1)[0].rstrip("；;")
            header = s[max(0, m.start() - 105) : m.start()]
            if re.search(
                r"(?:仅(?:作|为|供|用于)?|只作).{0,12}(?:开票|发票|税务)|不(?:作|作为|用于).{0,10}(?:付款|收款|收付款|汇款|转账|结算)",
                header,
            ) and not re.search(r"(?:但|另行|同时).{0,16}(?:指定收款|向其汇款)", header):
                continue
            if BANK.search(g) and not BANK_NUM.search(g):
                out.append((m["role"], g))
    elif PAY.search(s) and not BANK_NUM.search(s):
        out.append(("", s.strip()[:230]))
    return out


def queries(pp, covered):
    groups = []
    for p, s in pp.items():
        if p in covered:
            continue
        for cue in timer_cues(s):
            groups.append({"p": p, "kind": DEADLINE, "cue": cue, "owner": ""})
        for who, cue in bank_cues(s):
            groups.append({"p": p, "kind": ACCOUNT, "cue": cue, "owner": who})
    return groups


ASK = """从原合同取值。每项查询的引文标定具体问题，不能换成同段其他事项。期限只问引文不作为触发拟制后果的最迟日期或可计算期限。必须区分义务人和对方、提出异议和处理异议、第一次到场和补救期限、起点和终点。例如“收到异议后负责处理”只能说明起点，“收到后当场处理”才是明确终点。对于“逾期不答复视为同意”不能用‘逾期’作为期限自身。若前文规定的验收期明显统摄提出异议，或明确为同一阶段提供最终日期，则已有期限。收款账号查询只问引文所属的具体收款方，本段下一方的账号不是本方账号。分清是否只备案开票资料、是否真要向该方付款。全文有可执行的专项通知、附件、现场决定机制时保留原约。请回答 JSON {"items":[{"id":查询编号,"mode":"原文有值|已有约定机制|原文既有用途但无值|无需此值|对象不明","who":"需行动者或收款人","act":"对应动作或应收款项","value":"有值时逐字抄出确切期限或号码，其他填空串","evidence_pid":最相关段号,"evidence":"该段内有关截止时间/机制/缺漏的逐字原文"}]}。"""

COUNTER = """你负责证明查询所指条款可以执行。对于每项问题，尽量用原始合同逐字指出可执行的最终时点、时间段、特定事件结束时刻，或该方收款的实际账号。说明它约束谁的什么事项。到达货物、收到通知是起算点；‘逾期’及‘验收期内’是相对表述，须找到确定终点的依据。另一方的期限、整改/退货期限及同段另一个账户都不是当前问题的值。不要把一般可以协商、法定惯例或签约后可以询问当作已确定，但原文明确约定按盖章缴款单或双方签收的定期通知执行可以作为机制。若选择找不到信息，还须确认查询本身是原文真实采用的时限或收款账户；不能因想补一条更公平的规定而报告缺失。输出 JSON {"items":[{"id":查询编号,"mode":"已有准确值|有可执行的替代|确有此项且无值|无需或不清","value":"已有准确值必须抄出对应的期限或账号原文","evidence_pid":证据段整数,"evidence":"逐字原文","who":"责任主体","act":"准确动作","reason":"辨明有无适用的同一主体、阶段和具体动作的条款"}]}。"""

RESOLVE = """核实一个声称已经给出的答案是否能解决引文的具体问题。对“逾期未XX视为YY”，能否根据该答案得出XX的最迟时点？对于转账能否依该答案向正确收款方汇付该款项？检索同条和其他条款，若确实覆盖同一阶段、主体和动作或提供真正可执行的途径，保留。仅在引文明确需要的字段在全文仍未给出时选“本项仍缺”。主体和适用范围无法确定时选“无法区分”。输出 JSON {"items":[{"id":查询编号,"decision":"确能执行|本项仍缺|无需补充|无法区分","p":缺口引文所在段号或据以执行的段号,"quote":"该段确切连续原文","explain":"判断期限终点或账号如何对应本项"}]}。"""


def asnum(v):
    if isinstance(v, (int, str)) and str(v).isascii() and str(v).isdigit() and len(str(v)) < 6:
        return int(v)


def indexed(data):
    items = data.get("items")
    res = defaultdict(list)
    if not isinstance(items, list):
        return {}
    for x in items:
        if isinstance(x, dict) and (i := asnum(x.get("id"))) is not None:
            res[i].append(x)
    return {i: ls[0] for i, ls in res.items() if len(ls) == 1}


def cited(v, pp, pkey="evidence_pid", skey="evidence"):
    p = asnum(v.get(pkey))
    s = v.get(skey)
    return p in pp and isinstance(s, str) and len(s.strip()) >= 3 and s in pp[p]


def mismatched_action(target, answer, pp):
    if target["kind"] != DEADLINE or not re.search(r"异议|意见|答复|反馈", target["cue"]):
        return None
    value = answer.get("value")
    p = asnum(answer.get("evidence_pid"))
    if (
        p not in pp
        or not isinstance(value, str)
        or not re.search("日|天", value)
        or value not in pp[p]
    ):
        return None
    contexts = [pp[p][m.start() : m.end() + 18] for m in re.finditer(re.escape(value), pp[p])]
    different = r"(?:完成|负责|办理|进行|予以|安排|重新)?(?:整改|返修|退还|退换|更换|退货|返工|付款|汇款|补交)"
    if all(re.match(different, s[len(value) :].lstrip(" 内的")) for s in contexts):
        return {"段号": p, "期限及其后直接受约束的动作": contexts}
    return None


def support_context(pp, t):
    patterns = (
        r"期限|验收|最[迟后]|截止|届满|意见|反馈|异议|结束|最终|解除权|处理|整改|通知书|当场|行使"
        if t["kind"] == DEADLINE
        else r"账户|帐户|户名|账\s*号|帐\s*号|付款|付费|收款|代收|押金|款项|汇入|缴款|缴费|开票|现金"
    )
    marker = re.compile(patterns)
    spans = []
    for p, s in pp.items():
        if p == t["p"]:
            continue
        for m in re.finditer(r"[^。！？\n]{3,}(?:[。！？]|(?=\n)|$)", s):
            text = m[0].strip()
            if not marker.search(text):
                continue
            if t["kind"] == ACCOUNT and len(text) > 350:
                shots = [
                    text[max(0, x.start() - 54) : x.end() + 95] for x in marker.finditer(text)
                ][:10]
            else:
                shots = [text[:500]]
            spans.extend((p, v) for v in shots)
    # Keep explicit mechanisms, monetary/date values and the closest related records.
    strong = re.compile(
        r"通知(?:书|所载)|缴费指引|最终日期|截止|闭馆|之时|当场|共同签|专用账号|账号为|[0-9零一二三四五六七八九十]+\s*(?:个?\s*工作)?[日天]|\d[\dXx\s]{7,}"
    )
    words = set(re.findall(r"[\u4e00-\u9fff]{2}", t["cue"]))
    ordered = sorted(
        enumerate(spans),
        key=lambda v: (
            -bool(strong.search(v[1][1])),
            -sum(k in v[1][1] for k in words),
            abs(v[1][0] - t["p"]),
            v[0],
        ),
    )
    return [[p, s] for _, (p, s) in ordered[:32]]


EXTERNAL = """所问语句经初查可能缺少必要字段。你的工作是从编号的其他条文中找出能实际解答本项的原文，目标段只说明要找什么。期限须同一主体及同一动作，允许真正适用的当场核验、期满前、专用表格或已约定的书面通知机制。不要把整改期限、异议答复期限、其他批次手续作为提出异议的期限。账号须为该笔款的收款人或经授权的代收方；若已有可执行的缴款指引和收款通知流程也可作答；仅账户变更的通知渠道与付款前提供收款信息是两件事。只返回提取结果，找不到就返回空数组。JSON {"witnesses":[{"line":能完全解答的其他条文编号,"answer":"该条文中逐字抄录的具体期限、时点、账号或有效安排","relation":"解释该条约束谁的什么行为、为何覆盖所问情形"}]}。最多3条，单纯相关不足以返回。"""


def external_witnesses(pp, t, ask):
    others = support_context(pp, t)
    if not others:
        return []
    raw = ask(
        EXTERNAL,
        {
            "问题类型": t["kind"],
            "主体": t["owner"],
            "所问原文": t["cue"],
            "目标段": pp[t["p"]],
            "可供取证的其他条文": [[i, s] for i, (p, s) in enumerate(others, 1)],
        },
    ).get("witnesses")
    if not isinstance(raw, list):
        return None
    validated = []
    clock = re.compile(
        r"(?:[0-9０-９零一二三四五六七八九十百两]+.{0,4}(?:工作日|日|天|小时|月|周|时)|当[日天场]|当月|同日|前夕|当次|前\s*$|截止|结[束清]|签字|计划.{0,12}载|通知.{0,15}(?:载明|指明)|届满日)"
    )
    bank = re.compile(
        r"[0-9XxＸ][0-9XxＸ\s*\-]{4,}[0-9XxＸ]|现金|免付|无需支付|(?:缴费|付款|缴款|汇款|支付).{0,8}(?:通知|指引)|(?:通知|凭证).{0,12}(?:指定|所列|载明)"
    )
    for r in raw:
        if not isinstance(r, dict):
            continue
        j = asnum(r.get("line"))
        a = r.get("answer")
        if not j or j > len(others) or not isinstance(a, str) or not a.strip():
            continue
        p, s = others[j - 1]
        if a in s and (clock if t["kind"] == DEADLINE else bank).search(a):
            validated.append({"p": p, "answer": a, "evidence": s, "relation": r.get("relation")})
    return validated


def evaluate(pp, covered, ask, *, parallel_pool=None):
    targets = queries(pp, covered)
    reviews = []
    accepted = []
    for start in range(0, len(targets), 4):
        qs = {i: t for i, t in enumerate(targets[start : start + 4], 1)}

        def data(ids, qs=qs):
            return [
                {
                    "id": i,
                    "段号": qs[i]["p"],
                    "需确认": qs[i]["kind"],
                    "限定主体": qs[i]["owner"],
                    "原约定引文": qs[i]["cue"],
                }
                for i in ids
            ]

        ctx = {"原合同": list(pp.items()), "查询": data(qs)}
        forward, backward = ordered(
            ask,
            (ASK, ctx),
            (COUNTER, {"需查询条款": data(reversed(qs)), "全文": list(pp.items())}),
            parallel_pool,
        )
        first = indexed(forward)
        second = indexed(backward)
        challenged = []
        for i, t in qs.items():
            a = first.get(i, {})
            b = second.get(i, {})
            one = a.get("mode") == "原文既有用途但无值" and cited(a, pp)
            two = b.get("mode") == "确有此项且无值" and cited(b, pp)
            different = [m for v in (a, b) if (m := mismatched_action(t, v, pp))]
            if not (one or two or different):
                continue
            if a.get("mode") == "无需此值" or b.get("mode") == "无需或不清":
                continue
            # A specific blank in the directly referenced, already localized field is the locus of that omission.
            if any(
                asnum(v.get("evidence_pid")) in covered and slots(v.get("value") or "")
                for v in (a, b)
            ):
                continue
            challenged.append(i)
        if not challenged:
            continue
        claims = [
            {
                "id": i,
                "原引文": qs[i]["cue"],
                "查询": qs[i]["kind"],
                "核对数字直接修饰的动作": [
                    m
                    for v in (first.get(i, {}), second.get(i, {}))
                    if (m := mismatched_action(qs[i], v, pp))
                ],
                "已有答案主张": [
                    {
                        "value": v.get("value"),
                        "段号": v.get("evidence_pid"),
                        "原文": v.get("evidence"),
                    }
                    for v in (first.get(i, {}), second.get(i, {}))
                    if v.get("mode") in ("原文有值", "已有约定机制", "已有准确值", "有可执行的替代")
                ],
            }
            for i in challenged
        ]
        decisions = indexed(ask(RESOLVE, {"原合同": list(pp.items()), "核对": claims}))
        for i in challenged:
            v = decisions.get(i, {})
            t = qs[i]
            ok = (
                v.get("decision") == "本项仍缺"
                and asnum(v.get("p")) == t["p"]
                and cited(v, pp, "p", "quote")
            )
            check = {}
            if ok:
                check = external_witnesses(pp, t, ask)
                ok = check == []
            reviews.append(
                {
                    **t,
                    "before": first.get(i),
                    "challenge": second.get(i),
                    "decision": v,
                    "last": check,
                    "accepted": ok,
                }
            )
            if ok:
                accepted.append(t)
    return {"scanned": len(targets), "accepted": accepted, "reviews": reviews}
