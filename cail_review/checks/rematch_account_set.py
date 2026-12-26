from __future__ import annotations

import re

from cail_review.checks.rematch_bank_rows import (
    BankGap,
    already_designated,
    clean,
    kind,
    other_payment_option,
)

HEAD = re.compile(r"收款|转入下|支付至以下|汇入下|转账.{0,18}账户|收款账户资料")

FIELDS = {"bank": "开户行", "account": "账号", "holder": "户名"}


def what(s):
    return kind(s) or ("account" if re.match(r"^(?:银行卡|结算)[账帐]号[：:]", clean(s)) else None)


def transfer_heading(text):
    """A bank-transfer instruction or a receiving-account heading with a party qualifier."""
    s = clean(text)
    qualified = re.search(
        r"(?:收款信息|收款[账帐]户|结算信息)[（(](?:[甲乙丙]方|收款人|出租人|承包人)?"
        r"(?:唯一|指定|专用)(?:结算|收款|银行)[账帐][户号][）)][：:]?$",
        s,
    )
    instruction = re.search(
        r"(?:应当?|须|必须|仅可)(?:通过|采用|以)(?:银行)?(?:转[账帐]|汇款)"
        r"(?:方式)?(?:支付|缴纳|汇付)(?:上述|本合同项下|本期)?(?:款项|租金|价款|货款|服务费)[：:]$",
        s,
    )
    return bool(qualified or instruction)


def groups(pp, *, alternative_headings=False):
    out = []
    for p, text in pp.items():
        heading = clean(text).rstrip("：:")
        recognized = HEAD.search(heading[-70:]) and (
            text.strip().endswith((":", "："))
            or re.search(r"(?:收款(?:银行)?[账帐]户|收款信息)$", heading)
        )
        if not recognized and not (alternative_headings and transfer_heading(text)):
            continue
        if not all(q in pp for q in range(p + 1, p + 4)):
            continue
        if other_payment_option(pp, p):
            continue
        rows = [pp[q] for q in range(p + 1, p + 4)]
        kinds = [what(s) for s in rows]
        active = [k for k in kinds if k]
        if (
            "holder" not in active
            or len(set(active)) != len(active)
            or any(s.strip() and not k for s, k in zip(rows, kinds, strict=True))
        ):
            continue
        # Compound rows can contain the complete account. A trailing fourth field
        # or padding beyond this three-row form makes the set non-identifiable.
        if any(
            len(re.findall(r"(?:户名|账[户号]|开户行|开户银行|账号)[：:]", clean(s))) > 1
            for s in rows
        ):
            continue
        missing = {"account", "bank"} - set(kinds)
        blank = tuple(q for q in range(p + 1, p + 4) if not pp[q].strip())
        if not blank or len(blank) != len(missing):
            continue
        if p + 4 in pp and (not pp[p + 4].strip() or what(pp[p + 4])):
            continue
        g = BankGap(p, blank, tuple(sorted(missing)))
        out.append(
            {
                "p": p,
                "blank": list(blank),
                "need": sorted(FIELDS[k] for k in missing),
                "known_equivalent_route": already_designated(pp, g),
            }
        )
    return out


LOOK = """你是付款经办人。核对所问收款信息栏对应的交易、收款人及有效支付路径。全文中若已有同一账户、附件、明确另行指定的机制，或合同选定另一支付方式，则可执行。其他账户名称相似、同主体开票信息、保证金、另一笔款项不能自动拿来转账。脱敏后仍看得出是账号的原值视为有效。回答哪些字段确实仍未提供且属于此处实际指定的账户。受款户名之外的银行信息在上下文中已经明确列成同一组资料时，开户行和账号均可作为缺少项；不能为纯排版空行增加字段。每栏输出 {"groups":[{"key":"原key","state":"资料残缺|已足够|该栏未启用|可能仅排版|不确定","missing":["开户行","账号"],"elsewhere":可直接使用的另一处段号或null,"why":"该款项如何支付及原文缺的资料"}]}。只判断字段集合，无须推断行序，不生成银行数据。"""

COUNT = """你校对收款表的行数。只数给出的空行，户名等已写的行不在待查范围。逐项核实合同是否已选择此账户、其他段有无同用途的完整账户或有效指定机制。仅为发票和保证金提供的账号不能当然用于货款。考虑这些空行是账户字段、或者只是多余留白。报告在指定空行中尚待载明的不同字段名（开户行、账号），每种只计一次。不必猜哪一个在前。若两个都缺且正有两个空行承载它们，待补字段数就是2，尽管户名已经填写。未选用此支付方式、有同用途的完整账号指引、所有账务信息已经在本栏同一行列齐或普通排版时计0。不能从文本判断的空行计入无法确认。只输出 {"groups":[{"key":"原key","缺的字段":[],"有依据的待补空行数":整数,"无须补或无法确认的空行数":整数,"依据":"全文核对到的资料和对应款项"}]}。"""


def obtain(prompt, data, query):
    groups = query(prompt, data).get("groups")
    if not isinstance(groups, list):
        raise TypeError("Expected account assessments")
    return [i for i in groups if isinstance(i, dict)]


def assess(pp, rows, query):
    if not rows:
        return []
    questions = [
        {
            "key": f"g{g['p']}",
            "账户栏原段": g["p"],
            "组内段号": list(range(g["p"] + 1, g["p"] + 4)),
        }
        for g in rows
    ]
    a = obtain(LOOK, {"合同": list(pp.items()), "账户栏": questions}, query)
    b = obtain(
        COUNT,
        {
            "合同原文": list(pp.items()),
            "待查": [{"key": f"g{g['p']}", "只计这几个空行": g["blank"]} for g in rows],
        },
        query,
    )
    for g in rows:
        key = f"g{g['p']}"
        v = [i for i in a if i.get("key") == key]
        u = [i for i in b if i.get("key") == key]
        g.update(first=v, second=u, accepted=False)
        if len(v) != 1 or len(u) != 1:
            continue
        missing = v[0].get("missing")
        if not isinstance(missing, list) or not all(isinstance(t, str) for t in missing):
            continue
        g["accepted"] = (
            not g["known_equivalent_route"]
            and v[0].get("state") == "资料残缺"
            and set(missing) == set(g["need"])
            and v[0].get("elsewhere") is None
            and isinstance(u[0].get("缺的字段"), list)
            and sorted(str(x) for x in u[0]["缺的字段"]) == sorted(g["need"])
            and str(u[0].get("有依据的待补空行数")) == str(len(g["blank"]))
            and str(u[0].get("无须补或无法确认的空行数")) == "0"
        )
    return rows
