from __future__ import annotations

import hashlib
import math
import re

NUMBER = r"(?:[1-9]\d{0,2}|[一二两三四五六七八九十百][零一二三四五六七八九十百]{0,3})"

UNIT = r"(?:个?工作日|个?自然日|个?日历日|日|天|个?小时|周|个月)"

DURATION = re.compile(NUMBER + UNIT + r"(?:之?[内前后])?(?![岁\d年月号])")

EXISTING = re.compile(
    r"(?:第|自|在|于|提前|最迟|不超过|至少)?"
    + NUMBER
    + UNIT
    + r"|[【_□]|及[时時]|立即|即时|当[日天场]|随时|尽快|届时|[次翌]日|[0-9]+[年月]|约定期限内"
)

BREAK = re.compile(r"[^。；！？\r\n]+")

ANCHOR = re.compile(
    r"应当|必须|须|应|需|可|有权|提前|最迟|至少|不迟于|至迟|在|自|于|起的?|后的?|前的?|期满|逾期|届满|结束|到达|收讫|收到|完成|超过|满|届时"
)

PARTIES = re.compile(
    r"甲方|乙方|丙方|丁方|买受人|出卖人|买方|卖方|需方|供方|购买方|采购方|供应商|承租人|出租人|委托人|受托人|出租方|承租方|定作人|承揽人|对方|另一方|一方"
)

TERM = re.compile(r"[0-9０-９]+|[一两二三四五六七八九十百零]+(?=[个日天周年月])")

VERBS = re.compile(
    r"通知|送达|告知|改正|提出|处理|验收|安排|书面|提交|提供|支付|交付|发出|返还|退还|补足|办理|退回|维修|开具|完成|履行|交纳|交还|改正|说明|报告|申请|仍未|协商|结清|答复|整改|结算|异议|核对|更换"
)


def text(s):
    return re.sub(r"[\s*_]", "", s.replace("**", "")).replace(",", "，").replace(";", "；")


def norm(s):
    return TERM.sub("数", PARTIES.sub("某方", s.replace("应当", "应").replace("必须", "应")))


def sites(s):
    for section in BREAK.finditer(s):
        t = section[0]
        for match in ANCHOR.finditer(t):
            if match.end() == len(t):
                continue
            i = match.end()
            left, right = t[max(0, i - 34) : i], t[i : i + 36]
            yield section.start() + i, left, right


def valid(left, right):
    if (
        not right
        or EXISTING.match(right)
        or re.match(r"日内|天内|个工作日|[：:）】]|以上|以内|以外|不少于", right)
    ):
        return False
    if re.search(
        r"(?:适用|适应|对应|供应|响应|用于|基于|位于|鉴于|关于|属于|高于|低于|等于|大于|小于|有关于|所需|无需|不需|不应|无须|需要|可以|尽可|下列|尚需|不超过|最多|不得超过|按照|以上|以下|优先于|适用于|介于|源自|还需)$",
        left,
    ):
        return False
    return not re.match(
        r"(?:付未付|付款项|收款|承担|当[在于自]|当向|求|要|用|以|照|该|当按|者|此|者为|者应|及其|限|间|关|内|往|的|年|至|等|则|认|含|[/）])",
        right,
    )


def feats(left, right):
    l = norm(left)[-25:]
    r = norm(right)[:25]
    out = {"L" + l[-i:] for i in range(1, min(6, len(l)) + 1)}
    out.update("R" + r[:i] for i in range(1, min(6, len(r)) + 1))
    out.update("X" + l[-i:] + "|" + r[:j] for i in (1, 2, 3) for j in (1, 2, 3))
    for k, t in (("a", l[-11:]), ("b", r[:11])):
        for size in (2, 3):
            out.update(k + t[i : i + size] for i in range(len(t) - size + 1))
    for k, t in (("prior", l), ("next", r)):
        out.update(k + v for v in VERBS.findall(t))
        if re.search(r"数[个年月日天时周]", t):
            out.add(k + "time")
        if re.search(r"期限|期间|逾期|届满|之前|之后|之日起|催告|签订|收到|到达", t):
            out.add(k + "event")
    if re.match(r"[,，]", r):
        out.add("pause")
    if VERBS.match(r.lstrip("，")):
        out.add("immediate_action")
    if re.search(r"应(?:在|于)|提前|最迟|至少|之日起|后$|满前", l):
        out.add("event_head")
    return sorted(out)


def score(model, left, right):
    z = model["bias"] + sum(
        model["weights"].get(hashlib.sha256(f.encode()).hexdigest()[:24], 0.0)
        for f in feats(left, right)
    )
    return 1 / (1 + math.exp(-z))


def rank(model, paragraph):
    s = text(paragraph)
    return sorted(((score(model, l, r), i) for i, l, r in sites(s) if valid(l, r)), reverse=True)
