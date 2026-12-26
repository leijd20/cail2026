from __future__ import annotations

import re
from collections import defaultdict

from cail_review.checks.event_deadlines import TIME
from cail_review.rules.rematch import apply_form_changes, indices

CLOCK = re.compile(
    TIME
    + r"|[当本]日|即日|即[应须]|同时|即时|小时内|签订时|另行约定|另有约定|以.{1,15}为准|见附件|详见|按第.{1,8}条|前述期限|期限为|【[^】]*(?:期限|日数|天数)[^】]*】"
)

SEPARATE = re.compile(r"[。；;\n]")

COVER = {
    "top_up": r"补(?:足|交|齐|缴)(?:租赁)?(?:押金|保证金)|(?:押金|保证金).{0,6}补(?:足|交|齐|缴)|补足通知|补足期限",
    "rejected": r"更换|换货|退货|退换|拒收后",
    "cure": r"催告|纠正期限|整改期|补救期|宽限期",
    "refund": r"退还.{0,6}(?:款项|货款|已付款|款|价款)|退款|解除后.{0,10}结算",
    "contact": r"变更.{0,8}(?:地址|联系|送达)|(?:地址|联系|送达).{0,8}变更|变更通知",
    "account": r"(?:银行|账户|收款).{0,9}变更|变更.{0,9}(?:银行|账户|收款)|变更通知",
    "delivery_address": r"通知.{0,10}(?:地点|地址)|(?:地点|地址).{0,18}(?:通知|指定|确定)|地址通知",
}

TOP = re.compile(r"(?P<a>[甲乙]方)须在(?P<b>[甲乙]方)书面通知之日起(?P<verb>补足(?:租赁)?保证金)")

REJECT = re.compile(r"验收不合格的，([甲乙供需]方)有权拒收，([甲乙供需]方)应在更换或退货")

CURE = re.compile(r"一方严重违约且经书面催告后仍未纠正的，守约方有权书面通知解除")

REFUND = re.compile(r"合同解除后，([甲乙供需]方)应退还([甲乙供需]方)已付款项并赔偿")

CONTACT = re.compile(r"变更送达地址或联系方式的，应提前书面通知对方，未通知的，原地址仍视为")

ACCOUNT = re.compile(r"账户信息发生变更的，应提前书面通知对方并经对方确认")

DELIVERY = re.compile(r"交付地点为采购方指定的[^。；，]{1,18}，具体地址由采购方书面通知供货方")

ROLE = {"甲方": "乙方", "乙方": "甲方", "供方": "需方", "需方": "供方"}


def covered(texts, key):
    action = re.compile(COVER[key])
    for text in texts:
        for clause in SEPARATE.split(text):
            if not action.search(clause):
                continue
            if (
                key == "delivery_address"
                and re.search(r"送达地址|通讯地址|联系地址", clause)
                and not re.search(r"交[货付]|送货|收货|具体地址", clause)
            ):
                continue
            if key == "top_up":
                # Late-payment penalties and payment of the initial deposit
                # are separate from the deadline to replenish it after notice.
                clause = re.split("每逾期|逾期超过", clause)[0]
                if "通知之日起补足" in clause:
                    clause = clause.split("通知之日起补足", 1)[1]
            if key == "cure" and "解除权应" in clause:
                clause = clause.split("解除权应")[0]
            if key == "rejected" and "质保期内" in clause and "验收" not in clause:
                continue
            if CLOCK.search(clause):
                return True
    return False


def events(src, text, marked, raw, final):
    if m := TOP.search(src):
        if (
            ROLE[m["a"]] == m["b"]
            and "保证金余额低于" in src[: m.start()]
            and src.count(m[0]) == 1
            and not re.search(r"另有约定|另行约定|补足期限|见附件", src)
        ):
            yield "top_up", m[0], m[0].replace("起补足", "起3日内补足")
    if m := REJECT.search(src):
        if ROLE[m[1]] == m[2] and src.count(m[0]) == 1 and "现场验收" in raw:
            for token in ("应在更换或退货", "应负责更换或退货", "应更换或退货"):
                if (old := m[0].replace("应在更换或退货", token)) in text:
                    yield "rejected", old, m[0].replace("应在更换", "应在拒收当日更换")
    if marked and not re.search("另行约定|另有约定|见附件", src):
        if (m := CURE.search(src)) and "解除权" in src:
            yield "cure", m[0], m[0].replace("催告后仍", "催告后15日内仍")
        if (m := REFUND.search(src)) and ROLE[m[1]] == m[2] and "合同自通知送达" in src:
            yield "refund", m[0], m[0].replace("解除后，", "解除后5个工作日内，")
        for key, pat in (("contact", CONTACT), ("account", ACCOUNT)):
            if m := pat.search(src):
                yield key, m[0], m[0].replace("提前书面", "提前3个工作日书面")
    if (m := DELIVERY.search(src)) and all(
        re.search(r"供货方于\d{4}年\d+月\d+日前[^。，；]{0,30}送达采购方指定", doc)
        and doc.count("具体地址由采购方") == 1
        and "分批" not in doc
        and "另行通知" not in doc
        and not re.search(
            r"(?:送货|交付|收货|交货)(?:地点|地址)[：:]|已(?:指定|通知).{0,10}(?:交货|收货)地址",
            doc,
        )
        for doc in (raw, final)
    ):
        yield (
            "delivery_address",
            m[0],
            m[0].replace("采购方书面", "采购方在合同签订时书面"),
        )


def apply_remaining(cid, pars, result, *, audit=None):
    flags, prior = indices(result["localization"], result["revision"])
    current = {p: prior.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    raw, final = ["\n".join(x.values()) for x in (pars, current)]
    proof = defaultdict(list)
    wanted = {}
    add = set()
    for p, src in pars.items():
        marked = "missing_element" in flags.get((cid, p), ())
        draft = current[p]
        for key, old, new in events(src, draft, marked, raw, final):
            if draft.count(old) != 1 or final.count(old) != 1 or covered((raw, final), key):
                continue
            draft = draft.replace(old, new)
            if not marked:
                add.add(p)
            proof[key].append(dict(p=p, old=old, new=new, added=not marked))
        if (
            marked
            and src.rstrip().endswith("，")
            and draft.rstrip().endswith("，")
            and "提前书面通知" in src
            and re.search(r"提前\d+日书面通知.{1,15}交货日期，$", draft.rstrip())
            and re.match(r"第?[一二三四五六七八九十百]+[条、]", pars.get(p + 1, "").strip())
        ):
            draft = draft.rstrip()[:-1] + "。"
            proof["end"].append(dict(p=p, old="，", new="。", added=False))
        if draft != current[p]:
            wanted[p] = draft
    if audit is not None:
        audit.update(proof)
    return apply_form_changes(cid, pars, result, add, wanted)
