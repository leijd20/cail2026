from __future__ import annotations

import re
from collections import defaultdict

PARTIES = (
    "甲方",
    "乙方",
    "丙方",
    "丁方",
    "出租人",
    "承租人",
    "定作人",
    "承揽人",
    "保管人",
    "存货人",
    "发包人",
    "承包人",
    "委托人",
    "受托人",
    "采购人",
    "供应商",
    "买受人",
    "出卖人",
    "订货方",
    "销货方",
    "购货方",
    "供货方",
    "购货单位",
    "供货单位",
    "使用单位",
    "船舶单位",
    "出租方",
    "承租方",
    "委托方",
    "受托方",
    "发包方",
    "承包方",
    "买方",
    "卖方",
    "供方",
    "需方",
    "供电人",
    "用电人",
    "供电方",
    "用电方",
)

ROLE = (
    "(?:"
    + "|".join(
        r"[ \u3000]*".join(map(re.escape, n)) for n in sorted(PARTIES, key=len, reverse=True)
    )
    + ")"
)

PRIMARY = re.compile(r"[甲乙丙丁]\s*方")

LABEL = re.compile(
    r"(?P<owner>"
    + ROLE
    + r")\s*(?P<more>(?:[（(][^()（）:：；。|\n]{1,22}[)）》]|签字盖章|签章|盖章|签字|签名|签约名称|单位名称|公司全称|登记全称|名称|全称|\*|\s){0,6})[:：]\s*[* \t]*"
)

ENTITY = re.compile(
    r"(?:[A-Za-z0-9Ｘ×＊\u4e00-\u9fff（）()·&－\-]{1,70}?)(?:有限责任公司|股份有限公司|有限公司|专业合作社|合作社|总公司|公司|中学|小学|大学|医院|研究院|事务所|管理局|委员会|服务中心|中心|银行|商行)(?:[\u4e00-\u9fff]{0,9}?(?:分公司|分行|支行|营业部))?"
)

BLANK = re.compile(r"【[^】]{0,32}】|_{2,}|待填写|待补充")

BLOCK = re.compile(r"例如|示例|样例|历史|曾用|原名|作废|变更前|代理签章|仅供参考|仅供存档")


def clean(s):
    return re.sub(r"[\s*]", "", s)


def parse(pp):
    obs = []
    aliases = defaultdict(set)
    for p, text in pp.items():
        for m in LABEL.finditer(text):
            label_end = m.end()
            tag = re.match(r"[（(](?:盖章|章|签章|公章|签字盖章)[)）][ \t*]*", text[label_end:])
            if tag:
                label_end += len(tag[0])
            val = ENTITY.match(text, label_end) or BLANK.match(text, label_end)
            if val is None:
                continue
            value = val[0]
            if BLANK.fullmatch(value) and not re.search(r"名称|全称|单位名|企业名|公司名", value):
                continue
            if value.startswith(
                (
                    "本合同",
                    "双方",
                    "该方",
                    "如未",
                    "根据",
                    "上述",
                    "拟由",
                    "本条",
                    "关于",
                    "授权",
                    "【请参见",
                )
            ):
                continue
            if BLOCK.search(text[max(0, m.start() - 12) : m.start()]):
                continue
            # Partial or suffixed organization names are not safe substitution sites.
            tail = text[val.end() : val.end() + 14]
            if re.match(r"[A-Za-z0-9]", tail):
                continue
            if re.match(r"[\u4e00-\u9fff]", tail) and not re.match(
                r"统一社会信用代码|法定代表人|签订|住所|地址|联系|注册|电话|委托代理人|开户|以下简称|代表|税号",
                tail,
            ):
                continue
            if re.match(r"[\u4e00-\u9fff]{1,10}(?:分公司|分行|支行)", tail):
                continue
            label = clean(m["owner"])
            extra = m["more"]
            ab = PRIMARY.findall(extra) or PRIMARY.findall(label)
            if not ab:
                suffix = re.match(
                    r"\s*[（(](?:以下)?(?:简称|称为|称)?\s*([甲乙丙丁]\s*方)[）)]", tail
                )
                if suffix:
                    ab = [suffix[1]]
            role = clean(ab[0]) if len(set(ab)) == 1 else label
            if role != label:
                aliases[label].add(role)
            use = "署名" if tag or re.search(r"章|签字|签名", extra) else "登记"
            obs.append(
                {
                    "p": p,
                    "owner": role,
                    "label": label,
                    "value": value,
                    "a": val.start(),
                    "b": val.end(),
                    "use": use,
                    "blank": BLANK.fullmatch(value) is not None,
                }
            )
    for o in obs:
        ns = aliases.get(o["owner"], ())
        if len(ns) == 1:
            o["owner"] = next(iter(ns))
    return obs


def branch_alias(name):
    m = re.fullmatch(
        r"(.+?)(?:股份有限公司|有限责任公司|有限公司)(.{1,10}(?:分行|支行|分公司))",
        name,
    )
    return m[1] + m[2] if m else name


def applicable(pp):
    rows = parse(pp)
    kept = []
    for r in rows:
        p = r["p"]
        text = pp[p]
        prefix = text[: r["a"]].rsplit("；", 1)[-1].rsplit(";", 1)[-1][-46:]
        if re.search(
            r"[（(][^()（）]{0,12}(?:代理签章|成员签章|接收盖章|签收)[^()（）]{0,6}[)）]",
            prefix,
        ):
            continue
        prev = pp.get(p - 1, "")
        if (
            re.search(r"下栏|下列|以下|下页|下表|附件|此后|本页", prev)
            and re.search(
                r"更名|名称变更登记|历史|旧合同|曾经担任|前期服务合同|受托单位|代理人|受托|代收|分支机构|分公司签收|标段单独订约|独立份额|独立签署|单独签字|另[一项份]+.*合同",
                prev,
            )
            and not re.search(r"未生效|未予同意|尚未|未签|未获|未达成", prev)
        ):
            continue
        kept.append(r)
    return kept


def groups(source, current):
    def bucket(records):
        by = defaultdict(list)
        for r in records:
            by[r["p"], r["owner"]].append(r)
        return by

    old = bucket(applicable(source))
    now = bucket(parse(current))
    by = defaultdict(list)
    for key, rs in now.items():
        # Omissions in one version should not bind a different signatory or a different instance.
        if len(rs) != 1 or len(old.get(key, [])) != 1:
            continue
        r = rs[0]
        s = old[key][0]
        by[r["owner"]].append(
            {
                **r,
                "source": s["value"],
                "source_a": s["a"],
                "source_b": s["b"],
                "source_blank": s["blank"],
            }
        )
    pending = {}
    for owner, rows in by.items():
        if len({branch_alias(r["value"]) for r in rows}) > 1 and len({r["p"] for r in rows}) > 1:
            pending[owner] = rows
    return pending, by
