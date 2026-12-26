from __future__ import annotations

import re
from collections import defaultdict

from cail_review.rules.clause_numbers import apply_conflicts
from cail_review.rules.concise_fields import PAYMENT
from cail_review.rules.field_blocks import (
    AVOID,
    HOLDER,
    MISSING,
    remove_headings,
    tight,
)
from cail_review.rules.rematch import apply_form_changes, indices

TITLE = re.compile(
    r"(?:收款(?:账户|账号)?(?:信息)?|银行账号信息情况|银行账户信息|指定账户|"
    r"通过银行转账方式支付款项)(?:如下)?[：:]?(?:（[^）]{1,16}）)?$"
)

RESERVED = re.compile(
    r"代收|另行指定|另附|见附件|备选|备用|多账户|选填|另有账户|沿用|另见|以.+?账户为准"
)

DUMMY = r"(?:【(?:[甲乙]方|收款方)?(?:收款)?(?:开户银行|开户行|银行账号|账号|银行账户|待填写)】|[Xx×＊*_]{3,}|待填写)"

BANK = r"开户银?行[:：](?:" + DUMMY + r"|(?:中国)?[Xx×＊*]{2,}银行[Xx×＊*]{2,}支行)"

ACCOUNT = r"(?:银行)?[账帐]号[:：]" + DUMMY

BANK_STUB = re.compile(
    r"(?:"
    + BANK
    + r"[，,；;、。]?"
    + ACCOUNT
    + r"|"
    + ACCOUNT
    + r"[，,；;、。]?"
    + BANK
    + r")[。；;]?"
)

OPENING = re.compile(r"([甲乙]方)[：:]([^；，。：:()（）]{2,38}(?:公司|合作社|中心|事务所))")

CREDITOR = re.compile(r"([甲乙]方)(?:的)?唯一(?:结算|收款)账户")

OMIT = re.compile(r"另行约定|另行协商|详见附件|以附件为准|仅供参考|示例|未选用|不适用|作废")


def bank_rows(source, draft, marked):
    """If the model appended two stubs to the header, give each its actual source row."""
    orig = {p: tight(v) for p, v in source.items()}
    for h, line in orig.items():
        if not TITLE.search(line) or h not in marked or not draft[h].startswith(source[h]):
            continue
        rows = range(h + 1, h + 4)
        if any(p not in orig for p in rows) or orig.get(h + 4) == "":
            continue
        gaps = [p for p in rows if not orig[p]]
        holders = [p for p in rows if re.fullmatch(HOLDER, orig[p])]
        if len(gaps) != 2 or len(holders) != 1 or not set(gaps) <= marked:
            continue
        name = holders[0]
        if any(tight(draft[p]) for p in gaps) or draft[name] != source[name]:
            continue
        context = "".join(orig.get(i, "") for i in range(h - 1, h + 5))
        if (
            AVOID.search(context)
            or RESERVED.search(context)
            or re.search(
                r"(?:[账帐]号|开户银行|开户行|收款银行)[：:][^\s]{2,}",
                context.replace(line, "", 1),
            )
        ):
            continue
        stub = tight(draft[h][len(source[h]) :]).removeprefix(orig[name]).lstrip("；，。")
        if not BANK_STUB.fullmatch(stub):
            continue
        x, y = gaps
        yield (
            {h: source[h], x: "开户行：" + PAYMENT, y: "账号：" + PAYMENT},
            [h, name, x, y],
        )


def beneficiaries(source, draft, conflicts):
    """A unique settlement account can disambiguate a duplicated party name."""
    raw = {p: tight(v) for p, v in source.items()}
    rows = [(p, m[1], m[2]) for p in sorted(raw)[:18] if (m := OPENING.fullmatch(raw[p]))]
    if (
        len(rows) != 2
        or len({v for _, _, v in rows}) != 1
        or {s for _, s, _ in rows} != {"甲方", "乙方"}
    ):
        return
    heads = [(p, m[1]) for p, v in raw.items() for m in CREDITOR.finditer(v)]
    if len(heads) != 1:
        return
    h, recipient = heads[0]
    a, b = sorted(rows, key=lambda row: row[1] != recipient)
    beneficiary, other = a[0], b[0]
    if beneficiary not in conflicts:
        return
    holders = [p for p, v in raw.items() if re.fullmatch(HOLDER, v)]
    if len(holders) != 1 or not h < holders[0] <= h + 3:
        return
    holder = holders[0]
    if re.split(r"[:：]", raw[holder], 1)[1] != a[2] or any(
        source[p] != draft[p] for p in [h, other]
    ):
        return
    if draft[holder] != source[holder] and not (
        holder in conflicts
        and re.fullmatch(
            r"(?:户名|开户名称|账户名称|公司全称|单位名称)[：:]【"
            + recipient
            + r"(?:公司全称|公司名称|名称)】",
            tight(draft[holder]),
        )
    ):
        return
    if any(
        AVOID.search(v)
        or re.search(r"代收|第三人收款|委托收款|更名|关联公司|同一主体|分公司|更换账户", v)
        for v in raw.values()
    ):
        return
    if any(a[2] in v for p, v in raw.items() if p not in {h, beneficiary, other, holder}):
        return
    if not any("甲方委托乙方" in v for v in raw.values()) or not any(
        re.fullmatch(r"甲方[：:]乙方[：:]", v) for v in list(raw.values())[-15:]
    ):
        return
    current = tight(draft[beneficiary])
    if current == raw[beneficiary] and other not in conflicts:
        return
    if current != raw[beneficiary] and not re.fullmatch(
        recipient + r"[:：]【" + recipient + r"(?:公司全称|公司名称|名称)】", current
    ):
        return
    role = "委托单位" if b[1] == "甲方" else "受托单位"
    yield (
        {
            beneficiary: source[beneficiary],
            holder: source[holder],
            other: b[1] + "：" + f"本合同{b[1]}签章所示的{role}（全称以印章为准）",
        },
        [beneficiary, other, h, holder],
    )


def designation(original, text, all_text):
    if (
        "【乙方现场代表姓名】" in original
        and re.search(r"乙方义务|乙方职责", all_text)
        and not re.search(
            r"现场代表(?:为|[：:])[^【，。；\s]{2,8}|委派[^【，。；\s]{2,5}担任现场代表",
            all_text,
        )
    ):
        text = re.sub(
            r"委派(?:乙方现场代表|【乙方现场代表姓名(?:，由乙方在(?:开工前|合同签订时)(?:书面指定|填写))?】)"
            r"作为现场代表，(?=须持有)",
            "乙方应在开工前书面指定现场代表并将姓名通知甲方。现场代表",
            text,
        )
    if "电子邮箱" in original and "@" not in all_text and "@" not in text:
        for party in ("甲方", "乙方", "供货方", "采购方"):
            if f"【{party}送达邮箱】" not in original:
                continue
            text = re.sub(
                rf"({party}[：:]\s*)(?:待双方确认后填写|【{party}送达邮箱】|[A-Za-zX×]{{2,26}}(?:有限公司|专业合作社))(?=[；;）)])",
                rf"\1由{party}在首次电子送达前书面指定",
                text,
            )
        for party in ("供货方", "采购方"):
            slot = f"{party}送达联系人：【{party}送达联系人】，电话：【{party}送达电话】"
            if slot in original and not re.search(
                r"(?:联系人|电话)[：:][^【，,；。\n]{2,32}", all_text
            ):
                text = text.replace(slot, f"{party}送达联系人及电话由{party}在签约时书面确认")
    for party in ("甲方", "乙方"):
        fax = f"【{party}送达传真】"
        if fax in original and not re.search(r"传真(?:号码)?[:：]?[0-9]{3}", all_text):
            text = text.replace(fax, f"由{party}在签约时书面指定")
        key = f"{party}送达地址、联系电话及电子邮箱"
        if f"【{key}】" in original and not re.search(
            r"@|(?:电话|手机|地址|住所|住址)[：:][^【，,。；;\n]{3,}", all_text
        ):
            for target in [
                f"{party}【{key}】",
                key + f"以本合同首部载明的{party}联系信息为准",
            ]:
                text = text.replace(target, key + f"由{party}在签约时书面指定")
    if (
        "首页载明的地址、电话、电子邮箱" in original
        and "@" not in all_text
        and all(
            f"{party}送达信息：电子邮箱以{party}在首次电子送达前" in text
            for party in ("甲方", "乙方")
        )
    ):
        text = text.replace(
            "合同首页载明的地址、电话、电子邮箱为有效送达方式",
            "本条所列地址、电话及按本条确认的电子邮箱为有效送达方式",
        )
    if "【供方生产场地地址】" in original and not re.search(
        r"(?:生产场地|厂址|生产地址)[：:为][^【，。；\n]{3,}", all_text
    ):
        text = text.replace("【供方生产场地地址】", "由供方在提货前书面告知需方")
    return text


def consistency(original, text, full):
    if "【提货完成天数】" in original and not re.search(r"(?:完成提货|提货期限).{0,10}\d+日", full):
        text = text.replace("接到通知后【提货完成天数】日内完成提货", "接到通知后3日内完成提货")
    if "【装修违约金比例，不超过30%】" in original:
        if not re.search(
            r"装修违约金(?:比例|为|按).{0,5}\d+%",
            full.replace("【装修违约金比例，不超过30%】", ""),
        ):
            text = re.sub(r"【装修违约金比例，不超过30%(?:，具体比例：待填写)?】", "10%", text)
        # Reconcile a draft which simultaneously requires compensation and says gratis.
        if (
            "甲方选择装饰装修无偿归甲方所有的，应向乙方支付相应折价补偿" in text
            and "折价补偿" not in original
        ):
            text = text.replace("装饰装修无偿归甲方所有", "装饰装修归甲方所有")
    return text


def quality_slots(original, text, full):
    """Proposed commercial terms only. Leave literal supplied values and exceptions alone."""
    if re.search(r"质量指标另定|另定质量|补充质量标准|按样品为准|以样品为准|另行商定比例", full):
        return text
    if (
        re.search(r"GB/T1354[-—]2018《大米》", tight(original))
        and re.search(r"规格[：:][^。\n]{0,48}一级(?:\n|[，。；,]|$)", full)
        and not re.search(r"优质(?:籼|粳|大)?米|糯米|糙米|二级|三级", full)
    ):
        for key, val in [("碎米率", "10"), ("水分", "14.5")]:
            slot = "【" + key + "上限】"
            if (
                slot not in original
                or full.count(slot) != 1
                or re.search(
                    key + r"(?:率|含量)?(?:上限|限值)?(?:[：:为≤]|不超过|不得超过)?[0-9.]+[%％]",
                    full,
                )
            ):
                continue
            text = re.sub(
                r"(" + key + r"上限为)" + re.escape(slot) + r"[%％]?",
                r"\g<1>" + val + "%",
                text,
            )
    if "外三元生猪" in full and "活体" in full:
        if "【背膘厚度上限】" in original and not re.search(
            r"背膘.{0,10}\d+(?:\.\d+)?(?:毫米|厘米|mm|cm)", full, re.I
        ):
            text = re.sub(r"背膘厚度上限为【背膘厚度上限】(?=。|；)", "背膘厚度上限为20毫米", text)
        if "【常规抽检比例】" in original and not re.search(r"抽检.{0,8}\d+(?:\.\d+)?[%％]", full):
            text = re.sub(
                r"抽检比例为【常规抽检比例】(?=[，,；;])",
                "抽检比例为每批交货数量的5%",
                text,
            )
    return text


def apply_review(cid, pars, result, *, audit=None):
    labels, records = indices(result["localization"], result["revision"])
    current = {p: records.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    marked = {p for p in pars if MISSING in labels.get((cid, p), set())}
    conflicts = {p for p in pars if labels.get((cid, p)) == {"inconsistency"}}
    full = "\n".join(tight(s) for s in pars.values())
    proof = defaultdict(list)
    changes = {}
    drop = set()
    pairs = []

    def put(rule, edits, refs):
        if changes.keys() & edits.keys():
            return
        for p, v in edits.items():
            if v != current[p]:
                changes[p] = v
                proof[rule].append(dict(p=p, links=refs))

    isolated = {p for p in marked if labels.get((cid, p)) == {MISSING}}
    for fields, links in bank_rows(pars, current, isolated):
        put("relocate_bank", fields, links)
        drop.add(links[0])
    for fields, links in beneficiaries(pars, current, conflicts):
        if labels.get((cid, links[1])) and links[1] not in conflicts:
            continue
        put("beneficiary", fields, links)
        pairs.append(tuple(links[:2]))
    for p in sorted(marked):
        s, v = pars[p], current[p]
        if "【" not in s or OMIT.search(s + v):
            continue
        designation_text = designation(s, v, full)
        t = consistency(s, designation_text, full)
        if t != v:
            put("designation" if t == designation_text else "settlement", {p: t}, [p])
        if not re.search("碎米率上限|水分上限|背膘厚度上限|常规抽检比例", s):
            continue
        other = "\n".join(tight(x) for q, x in current.items() if q != p and x != pars[q])
        u = quality_slots(s, v, full + "\n" + other)
        if u != v:
            put("quality_proposal", {p: u}, [p])
    if audit is not None:
        audit.update(
            {k: dict(changed=[v["p"] for v in rows], checks=rows) for k, rows in proof.items()}
        )
    if not changes:
        return result
    out = apply_conflicts(cid, pars, result, pairs, {})
    out = apply_form_changes(cid, pars, out, set(), changes)
    return remove_headings(out, drop)
