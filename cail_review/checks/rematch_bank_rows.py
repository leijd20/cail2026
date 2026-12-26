from __future__ import annotations

import re
from dataclasses import dataclass

LABELS = {
    "holder": r"(?:单位名称|账户名称|帐户名称|开户名称|开户名|户名|收款人名称)",
    "account": r"(?:(?:银行|收款|开户)?[账帐]号|银行[账帐]户)",
    "bank": r"(?:开户银行|开户行|银行名称)",
}

LABEL = re.compile(
    r"^(?:" + "|".join("(?P<" + k + ">" + v + ")" for k, v in LABELS.items()) + r")[：:]"
)

HEADER = re.compile(
    r"(?:收款(?:银行)?(?:[账帐]户|[账帐]号)?(?:信息|资料)?|银行[账帐]号信息|收款[账帐]号信息|支付至以下指定[账帐]户|(?:指定|唯一)收款[账帐]户)(?:信息|情况)?(?:为|如下|情况如下)?[：:]?$"
)

REFERENCE = re.compile(
    r"(?:另[附见]|详见|见附件|参见|以.{0,16}(?:为准|所列)|采用.{0,16}(?:附件|本合同第)|同上|另行(?:书面)?通知|现金收款|现金支付)"
)

EXTRA_FIELD = re.compile(r"^(?:银行行号|行号|联行号|开户网点|账户类型|币种|备注)[：:]")

STANDALONE = re.compile(
    r"^(?:[（(]?[一二三四五六七八九十\d.、]+[.)）．、]?|第[一二三四五六七八九十\d]+条)?(?:[甲乙丙]方)?(?:银行)?(?:收款[账帐]户|收款信息|收款[账帐]号|银行[账帐]号信息)[：:]?$"
)


def clean(s):
    return re.sub(r"[\s*#]", "", s)


def kind(text):
    m = LABEL.match(clean(text))
    return m.lastgroup if m else None


@dataclass(frozen=True)
class BankGap:
    header: int
    blank: tuple
    missing: tuple


def other_payment_option(paragraphs, p):
    """The numbered transfer option is inactive when the selection names another one."""
    option = re.match(r"^(\d+)[、.．]", clean(paragraphs[p]))
    if not option:
        return False
    earlier = "".join(clean(paragraphs.get(i, "")) for i in range(max(1, p - 4), p))
    choice = re.findall(r"收款方式为以下第(\d+)种", earlier)
    return bool(choice and option[1] != choice[-1])


def gaps(paragraphs):
    found = []
    for p, text in sorted(paragraphs.items()):
        header = clean(text)
        if not HEADER.search(header) or not (
            header.endswith(("：", ":")) or STANDALONE.fullmatch(header)
        ):
            continue
        if REFERENCE.search(header):
            continue
        # A populated but unselected alternative account is optional in some loan forms.
        if other_payment_option(paragraphs, p):
            continue
        blank, fields = [], []
        k = p + 1
        while k in paragraphs:
            s = clean(paragraphs[k])
            if not s:
                blank.append(k)
            elif field := kind(s):
                # Compound field lines can satisfy several fields in the same paragraph.
                if sum(bool(re.search(pat + r"[：:]", s)) for pat in LABELS.values()) != 1:
                    break
                fields.append(field)
            else:
                break
            k += 1
        missing = tuple(sorted({"bank", "account"} - set(fields)))
        if not (
            missing
            and "holder" in fields
            and len(missing) == len(blank)
            and len(set(fields)) == len(fields)
            and len(fields) + len(blank) == 3
        ):
            continue
        # An additional account detail row changes what the blank rows can represent.
        # A narrative after a partial block may point to an alternative payment method.
        next_line = clean(paragraphs.get(k, ""))
        if (
            EXTRA_FIELD.match(next_line)
            or LABEL.match(next_line)
            or REFERENCE.search(next_line[:80])
        ):
            continue
        found.append(BankGap(p, tuple(blank), missing))
    return found


def already_designated(paragraphs, group):
    """Require an explicit link to a complete account, not merely another bank in the file."""
    target = clean(paragraphs[group.header])
    block = range(group.header, group.header + 4)
    holders = [
        re.split(r"[：:]", clean(paragraphs[p]), maxsplit=1)[-1].rstrip("；;，,。")
        for p in block
        if kind(paragraphs.get(p, "")) == "holder"
    ]
    parties = set(re.findall(r"([甲乙丙]方)(?:的)?(?:唯一|指定)?(?:银行)?收款", target))
    for p, text in paragraphs.items():
        if p in block:
            continue
        s = clean(text)
        if not (
            re.search(r"(?:开户行|开户银行)(?:为|系|[：:])[^，,；;。]{2,}", s)
            and re.search(r"(?:银行)?[账帐]号(?:为|系|[：:])[0-9Xx＊*]{5,}", s)
        ):
            continue
        if not re.search(
            r"仅以一个账户|唯一.{0,10}[账帐]户|均指该[账帐]户|下(?:文|列).{0,8}[账帐]户",
            s,
        ):
            continue
        if any(len(h) >= 4 and h in s for h in holders) or (
            parties and parties == set(re.findall(r"[甲乙丙]方", s))
        ):
            return True
        # A forward reference introducing the immediately following block is local evidence.
        if (
            0 < group.header - p <= 5
            and "下列账户" in s
            and not parties
            and len(
                re.findall(
                    r"(?:收款|转账).{0,10}[:：]",
                    "".join(clean(paragraphs.get(i, "")) for i in range(p + 1, group.header)),
                )
            )
            == 0
        ):
            return True
    return False
