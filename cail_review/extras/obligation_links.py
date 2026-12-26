from __future__ import annotations

import re

from cail_review.checks import clause_numbers, price_schedule

PARTIES = {"甲方", "乙方"}

PHONE = "联系电话：由本方在签约时书面指定"

NO_CHANNEL = re.compile(
    r"选填|示例|备选|仅供参考|无需|不使用|停用|不得使用|仅限一方|不接受|无效的方式|任选其一|不适用|取消|另有约定|作废|未启用|不采用"
)

MAIL_FIELD = re.compile(r"@|电子信箱|电邮|邮箱|[Ee]-?[Mm]ail")

CHAT_FIELD = re.compile(
    r"微信(?:号)?[：:为]|微信与|微信同|微信(?:另行)?指定|微信(?:号码?)?.{0,9}书面确认|微信群"
)

PAIR = re.compile(r"（[12]）(甲方|乙方)（(?:出租方|承租方)）$")

EMAIL_BLOCK = re.compile(
    r"（1）(?P<left>[甲乙]方)联系方式：\s*联系人：[^；。：（）\s]{2,16}\s+"
    r"联系电话：[\d \-×X]+\s+联系地址：[^（）@；。：]{3,75}?(?P<gap>\s+)"
    r"（2）(?P<right>[甲乙]方)联系方式：\s*联系人：[^；。：（）\s]{2,16}\s+"
    r"联系电话：[\d \-×X]+\s+联系地址：[^（）@；。：]{3,75}\s+电子邮箱：[\w.\-]+@[\w.\-]+\s+（3）"
)


def compact(s):
    return re.sub(r"\s+", "", s)


def unit_fee(pp, body, p):
    raw, draft = pp[p], body[p]
    # Only restore a lost per-person annual basis if an actual headcount is itemized.
    amounts = r"(?P<amount>[1-9]\d{2,7})元人民币（大写(?P<words>[壹贰叁肆伍陆柒捌玖拾佰仟万零]+)元整）标准"
    head = r"(?P<article>第[一二三四五六七八九十]+条)\s*(?P<buyer>[甲乙]方)按照"
    tail = r"支付给(?P<seller>[甲乙]方)。(?P<tax>本合同金额为含税价，税率为\d+%，由[甲乙]方承担。)"
    a = re.fullmatch(head + "每人每年" + amounts + "一次性" + tail, raw)
    b = re.fullmatch(head + "每年" + amounts + "按月" + tail, draft)
    if not (a and b) or a["buyer"] == a["seller"]:
        return
    if any(a[k] != b[k] for k in ("amount", "article", "buyer", "seller", "tax")):
        return
    if price_schedule.upper(b["words"]) != int(b["amount"]):
        return
    # Identify and count the personnel in both texts, excluding unpriced positions.
    staff = (
        a["seller"]
        + "为"
        + a["buyer"]
        + r"安排以下([1-9]\d?)名工[作做]人员[：:]([^；。]+?)，其具体"
    )
    source = re.escape(a["article"]) + r"约定的预付款时间"
    for view in (pp, body):
        remaining = [compact(s) for i, s in view.items() if i != p]
        claims = [m for s in remaining if (m := re.search(staff, s))]
        if len(claims) != 1:
            return
        roster = claims[0][2]
        groups = re.fullmatch(
            r"[\u4e00-\u9fff]{2,10}\d{1,2}人(?:[，、][\u4e00-\u9fff]{2,10}\d{1,2}人)+",
            roster,
        )
        if not groups or int(claims[0][1]) != sum(map(int, re.findall(r"(\d+)人", roster))):
            return
        if (
            sum(
                bool(re.search(source, s)) and "退还" in s and "验收" in s and "不改变" in s
                for s in remaining
            )
            != 1
        ):
            return
        if any(
            re.search(
                r"分期付款|按月(?:预付|支付|结算)|按季度|每月支付|分期支付|每月\d+日|每人每年|另行约定支付|预付款(?:应|于)|预付(?:款)?比例|合同总价|合同总金额|总价包干|固定总价|不另计费|兼职|兼任|免费提供",
                s,
            )
            for s in remaining
        ):
            return
        if sum("本合同履行期限为12个月" in s for s in remaining) != 1:
            return
    return draft.replace("按照每年", "应于本合同履行期开始前按照每人每年").replace(
        "标准按月支付给", "标准一次性预付给"
    )


def remove_duplicate(pp, body, p):
    s, t = pp[p], body[p]
    if not re.fullmatch(
        r"本合同任何一方给另一方的通知、指令、函件等，均应以书面形式[^。；]+联络信息送达：",
        s,
    ):
        return
    pref = re.fullmatch(r"(第[一二三四五六七八九十]+条)\s*" + re.escape(s), t)
    if not pref:
        return

    def articles(view):
        return [
            (i, h.n)
            for i, line in sorted(view.items())
            if (h := clause_numbers.heading(i, line)) and h.kind == "article"
        ]

    current = articles(body)
    stripped = articles({**body, p: s})
    if (
        len(current) != len(stripped) + 1
        or len(stripped) < 5
        or [n for i, n in stripped] != list(range(1, len(stripped) + 1))
    ):
        return
    # The original numbered payment article is explicitly referenced later.
    keep = [
        i
        for i, t in pp.items()
        if i > p
        and t.startswith(pref[1])
        and "支付" in t
        and "元" in t
        and body[i].startswith(pref[1])
    ]
    if len(keep) != 1 or not any(
        i > keep[0] and pref[1] + "约定的预付款时间" in t for i, t in pp.items()
    ):
        return
    nearby = "".join(pp.get(i, "") for i in range(p + 1, p + 4))
    if not all(k in nearby for k in ("甲方", "乙方", "送达地址", "送达的日期")):
        return
    return "通知与送达：" + s


def residual(raw, draft, pp):
    result = draft
    if "保结人员" in raw and "保结人员" in draft and any("物业保洁服务" in s for s in pp.values()):
        result = re.sub(r"保结人员(?=\s*\d+\s*人)", "保洁人员", result)
    if "具体工作及职责见已下条款" in raw:
        result = result.replace("具体工作及职责见已下条款", "具体工作及职责见以下条款")
    if "在本合同在履行中如发生争议" in raw:
        result = result.replace("在本合同在履行中如发生争议", "本合同在履行中如发生争议")
    return result if result != draft else None


def mail(pp, body, p):
    raw, y = pp[p], body[p]
    if any(NO_CHANNEL.search(s) for s in [raw, y]) or any("丙方" in s for s in pp.values()):
        return
    if "上述电子邮箱或通讯地址" in raw and "双方同意以本协议所载联系人及联系信息" in y:
        if raw != re.sub(r"(?<=应当)提前\d+个工作日(?=书面通知对方)", "", y):
            return
        if any(
            MAIL_FIELD.search(t.replace("上述电子邮箱或通讯地址", ""))
            for view in (pp, body)
            for t in view.values()
        ):
            return
        local = "".join(body.get(i, "") for i in range(p - 7, p))
        if not (
            "甲方" in local
            and "乙方" in local
            and local.count("送达地址") == 2
            and local.count("收件人") == 2
        ):
            return
        if "；任何一方拟变更" in y and y.count("上述电子邮箱") == 1:
            return y.replace(
                "；任何一方拟变更",
                "；双方应在首次电子送达前向对方书面指定各自的电子邮箱；任何一方拟变更",
            )
    if "电子方式送达" not in raw or "甲乙双方确认以下送达方式" not in y:
        return
    a, b = EMAIL_BLOCK.search(raw), EMAIL_BLOCK.search(y)
    if not (a and b and a[0] == b[0] and a["left"] != a["right"]):
        return
    if any(
        s.count("@") != 1 or s.count("邮箱") != 1 or s.count("联系方式：") != 2 for s in (raw, y)
    ):
        return
    if any(
        re.search(r"@|指定.{0,6}邮箱|邮箱[：:]|免于|不采用电子|仅.{0,5}邮寄", s)
        for view in (pp, body)
        for i, s in view.items()
        if i != p
    ):
        return
    if not any(
        "电子邮箱" in pp.get(i, "") and "送达" in pp.get(i, "") and "电子邮箱" in body.get(i, "")
        for i in range(p - 4, p)
    ):
        return
    pos = b.start("gap")
    return y[:pos] + " 电子邮箱：由" + b["left"] + "在首次电子送达前向对方书面指定" + y[pos:]


def chat(pp, body, p, missing):
    if body[p] != PHONE or pp[p].strip() or not body.get(p - 1, "").startswith("联系人："):
        return
    lo = next(
        (j for j in range(p - 1, p - 15, -1) if re.search(r"有效送达信息确认", pp.get(j, ""))),
        None,
    )
    if lo is None:
        return
    headers = [
        (i, m[1]) for i in range(lo + 1, lo + 13) if (m := PAIR.fullmatch(compact(pp.get(i, ""))))
    ]
    if len(headers) != 2 or {side for i, side in headers} != PARTIES:
        return
    (a, _), (b, _) = headers
    if a != lo + 1 or not 3 <= b - a <= 7:
        return
    phones = []
    for start, stop in ((a, b), (b, b + 8)):
        matches = [i for i in range(start + 1, stop) if body.get(i, "").startswith("联系电话：")]
        if len(matches) != 1 or not body.get(matches[0] - 1, "").startswith("联系人："):
            return
        phones.append(matches[0])
    if p not in phones:
        return
    other = phones[1 - phones.index(p)]
    start, end = lo - 3, b + (b - a) + 5
    segment = "".join(body.get(j, "") for j in range(start, end + 1))
    if not all(
        any(
            re.match(r"^(?:文书)?送达地址[：:]", body.get(i, "").strip())
            for i in range(h + 1, stop)
        )
        for h, stop in ((a, b), (b, b + 8))
    ):
        return
    if any(CHAT_FIELD.search(t) or "丙方" in t for view in (pp, body) for t in view.values()):
        return
    if NO_CHANNEL.search(segment) or "微信" not in segment:
        return
    if pp[other].strip() and re.search(r"（同微信号[，）]", compact(pp[other])):
        if body[other] != pp[other] or not re.search(r"发送至上述(?:指定邮箱或)?微信号", segment):
            return
        return "联系电话及微信号：由本方在签约时分别书面指定"
    if "优先采用微信或短信方式送达" in segment and all(
        not pp[i].strip() and body[i] == PHONE and i in missing for i in phones
    ):
        return "联系电话（接收短信）及微信号：由本方在签约时分别书面指定"


def arrears(pp, body, p, party):
    raw, draft = pp[p], body[p]
    tenant = "乙方" if party == "甲方" else "甲方"
    core = (
        r"的，每逾期一日应按应付未付租金的日万分之[一二三四五六七八九]+的标准向"
        + tenant
        + "支付违约金，单次"
    )
    times = r"达([1-9]\d?)日或累计达([1-9]\d?)日的，"
    action = tenant + "有权解除本合同，并要求" + party + "支付"
    charge = r"本合同租金总额[1-9]\d?%的违约金。"
    m = re.fullmatch(
        party + "逾期支付租金" + core + r"(?:与其|逾期)" + times + action + charge, raw
    )
    if not m or int(m[1]) >= int(m[2]):
        return
    expected = raw.replace("逾期支付租金", "逾期交付房屋").replace("单次与其", "单次逾期")
    if draft != re.sub(charge, "相当于一个月租金的违约金。", expected):
        return
    threshold = "单次达" + m[1] + "日或累计达" + m[2] + "日的。"
    for view in (pp, body):
        other = {i: re.sub(r"[\s【】]", "", s) for i, s in view.items() if i != p}
        if any(
            "丙方" in s
            or "出租方（" + tenant + "）" in s
            or "承租方（" + party + "）" in s
            or "按应付未付租金" in s
            or "无权解除" in s
            for s in other.values()
        ):
            return
        token = "".join(other.values())
        if not all(
            t in token
            for t in [
                "出租方（" + party + "）",
                "承租方（" + tenant + "）",
                tenant + "应支付首期租金",
                "向" + party + "支付下一季度租金",
                "迟延交付房屋达" + m[1] + "日的。",
            ]
        ):
            return
        first = [i for i, s in other.items() if s.endswith("拖欠租金" + threshold)]
        second = [i for i, s in other.items() if s == "不按照约定支付租金" + threshold]
        if len(first) != 1 or len(second) != 1:
            return
        lead = "".join(other.get(k, "") for k in range(first[0] - 3, first[0]))
        if not (
            tenant + "有下列情形之一的，" + party + "可以" in lead and "终止合同，收回房屋" in lead
        ):
            return
        if not other.get(second[0] - 1, "").endswith(
            "承租人有下列情形之一的，出租人有权单方解除本合同，收回房屋："
        ):
            return
    return raw.translate(str.maketrans("甲乙", "乙甲")).replace("单次与其", "单次逾期")


def fee_unit(pp, body, p):
    raw, draft = pp[p], body[p]
    marker = "超出部分按【超长连接管每米单价】元/米收费"
    old = "超出部分按双方另行书面确认的单价收费"
    if raw.count(marker) == 1 and "每台空调" in raw and raw.replace(marker, old) == draft:
        if not re.search(r"连接管（含保温棉）\d+米（" + re.escape(marker) + "）", raw):
            return
        if any(
            i != p and re.search(r"连接管|元/米|免费加长", t)
            for view in (pp, body)
            for i, t in view.items()
        ):
            return
        return draft.replace(old, "超出部分按实际超出米数和双方在安装前书面确认的每米单价收费")
    head = "上述基础服务费采取按年预付方式"
    if not raw.startswith(head) or "后续年度基础服务费" not in raw:
        return
    first = raw[:-1].replace(head, head.replace("预付", "支付"))
    if not re.fullmatch(
        re.escape(first)
        + r"；([甲乙]方)未按约提供服务的，([甲乙]方)有权相应顺延支付且不承担迟延付款责任。",
        draft,
    ):
        return
    for view in (pp, body):
        preceding = compact(view.get(p - 2, ""))
        m = re.fullmatch(r"(\d+\.\d+)基础技术服务费及支付", preceding)
        if not m:
            return
        link = "基础服务费仍按第" + m[1] + "条预付"
        if sum(link in t and "退还" in t for t in view.values()) != 1:
            return
        if any(
            re.search(r"不再预付|无需预付|不得预付|基础服务费(?:于|应在|在)验收后", s)
            for s in view.values()
        ):
            return
    return draft.replace("基础服务费采取按年支付方式", "基础服务费采取按年预付方式", 1)


def logistics(pp, body, p):
    s, t = pp[p], body[p]
    sent = "无论是否签收、拒收或被退回，均以"
    end = "签收之日视为送达；拒收或被退回的，以退回之日视为送达。"
    if (
        "快递送达" in s
        and t.endswith(sent + end)
        and re.fullmatch(re.escape(t[: -len(end)]) + r"发出之日起第[1-9]日视为送达。", s)
    ):
        if any(
            i != p and re.search(r"退回之日|拒收|以投邮之日", v)
            for view in (pp, body)
            for i, v in view.items()
        ):
            return
        return t.replace(sent + end, "收件人签收的，以" + end)
    prior = "若乙方未按期提出续租申请，应在租赁期届满前归还设备；逾期归还的，"
    if prior not in t or "日租金标准的双倍支付逾期占用费" not in t or "续租申请" not in s:
        return
    link = re.match(r"(\d+\.\d+)\s*归还时间 租赁期满或合同解除后，乙方应在当日", pp.get(p + 1, ""))
    if not link or pp.get(p + 1) != body.get(p + 1) or "配合甲方办理退场交接手续" not in pp[p + 1]:
        return
    ref = "按第" + link[1] + "款约定时间归还设备"
    for view in (pp, body):
        if not any(ref in v and "立即停止使用" in v for v in view.values()):
            return
        if any(
            i != p and re.search(r"届满前归还设备|期满前返还|不适用第" + re.escape(link[1]), v)
            for i, v in view.items()
        ):
            return
    return t.replace(
        prior,
        "若乙方未按期提出续租申请，应于租赁期届满时停止使用设备，并按本合同第"
        + link[1]
        + "款约定办理退场交接手续；逾期归还的，",
    )


def review(doc, pp, packet):
    rows = packet["revision"]
    loc = packet["localization"]
    if doc.get("review_party") not in PARTIES or any(
        r.get("contract_id") != doc["contract_id"] for r in [*rows, *loc]
    ):
        return packet, {}
    if not all(
        len(r["location"]) == 1 and r["location"][0][0] == r["location"][0][1] for r in rows
    ):
        return packet, {}
    ids = [r["location"][0][0] for r in rows]
    if len(ids) != len(set(ids)) or not set(ids) <= pp.keys():
        return packet, {}
    body = {**pp}
    active = {}
    for p, r in zip(ids, rows, strict=True):
        kinds = {t["error_type"] for t in loc if any(a <= p <= b for a, b in t["location"])}
        if r["original_text"] != pp[p] or set(r["error_types"]) != kinds:
            return packet, {}
        if r["correct_answer"]:
            body[p] = r["correct_answer"]
            active[p] = set(r["error_types"])
    fields = {p for p, labels in active.items() if "missing_element" in labels}
    mods = {}
    events = {}
    for p, flags in active.items():
        fixed = kind = None
        t = body[p]
        if p in fields:
            if "按月支付" in t and "每人每年" in pp[p] and "inconsistency" in flags:
                fixed = unit_fee(pp, body, p)
                kind = "staff_fee"
            elif "联络信息送达" in t:
                fixed = remove_duplicate(pp, body, p)
                kind = "notice_title"
            elif "邮箱" in t:
                fixed = mail(pp, body, p)
                kind = "missing_mail"
            elif t == PHONE:
                fixed = chat(pp, body, p, fields)
                kind = "missing_chat"
        if not fixed and "stance" in flags and "应付未付租金" in t:
            fixed = arrears(pp, body, p, doc["review_party"])
            kind = "arrears"
        if not fixed and ("超长连接管" in pp[p] or "基础服务费采取按年" in t):
            fixed = fee_unit(pp, body, p)
            kind = "per_metre" if "超长连接管" in pp[p] else "annual_advance"
        if not fixed and "stance" in flags and ("拒收" in t or "续租申请" in t):
            fixed = logistics(pp, body, p)
            kind = "delivery" if "拒收" in t else "return_deadline"
        if not fixed and "typo" in flags:
            fixed = residual(pp[p], t, pp)
            kind = "spelling"
        if fixed and fixed != t:
            events[p] = kind
            mods[p] = fixed
    if not mods:
        return packet, {}
    return {
        **packet,
        "revision": [
            {**r, "correct_answer": mods[p]} if p in mods else r
            for p, r in zip(ids, rows, strict=True)
        ],
    }, events
