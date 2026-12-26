from __future__ import annotations

import re

ALIASES = {
    "contact": "联系人|联络人",
    "phone": "联系电话|电话|手机号码|手机",
    "address": "联系地址|送达地址|通讯地址|通信地址|住所地|住所|地址",
    "email": "电子邮箱|电子邮件|联系邮箱|邮箱|E-mail",
    "chat": "微信号|微信",
    "postcode": "邮政编码|邮编",
    "fax": "传真号码|传真",
    "bank": "开户银行|开户行",
    "account": "银行账号|银行账户|账号|账户",
    "holder": "开户名称|账户名称|户名",
    "identity": "居民身份证号码|身份证号码",
    "tax": "纳税人识别号|统一社会信用代码",
    "representative": "法定代表人|法人代表",
    "proxy": "委托代理人|授权代理人",
    "position": "职务|职位",
}

LABEL = {label.lower(): kind for kind, expr in ALIASES.items() for label in expr.split("|")}


def normalized(s):
    return re.sub(r"[\s*#]+", "", s)


WORDS = {
    **LABEL,
    "收件人": "contact",
    "指定联系人": "contact",
    "收件单位": "unit",
    "单位名称": "unit",
    "送达人": "contact",
    "文书送达地址": "address",
    "证件号码": "ident",
    "证件类型": "ident_type",
    "注册地址/住所地": "residence",
    "住所地": "residence",
    "邮件地址": "email",
    "指定电子邮箱": "email",
    "传真电话": "fax",
    "联系电话及传真": "phone_fax",
}

NAME = re.compile(
    "(" + "|".join(map(re.escape, sorted(WORDS, key=len, reverse=True))) + ")[：:]",
    re.IGNORECASE,
)

ROLE = re.compile(
    r"^(?:[（(]?[一二三四五六七八九十0-9.、]+[.)）．、]?)?(甲方|乙方|供方|需方)(?:[（(][^（）()]{1,14}[）)])?(?:本合同项下)?(?:联系方式|送达信息|送达方式|通知信息|基本信息)?(?:[：:]([^；;。]{0,70}))?$"
)

OPPOSITE = [{"甲方", "乙方"}, {"供方", "需方"}]


def header(s):
    m = ROLE.fullmatch(normalized(s))
    return m[1] if m else None


def shape(s):
    v = normalized(s)
    found = list(NAME.finditer(v))
    if not found or found[0].start() != 0 or len(v) > 190:
        return ()
    return tuple(WORDS[m[1].lower()] for m in found)


def columns(pp, start):
    rows = []
    for p in range(start + 1, start + 19):
        if p not in pp or header(pp[p]):
            break
        form = shape(pp[p])
        if not form and pp[p].strip():
            break
        rows.append((p, form))
    return rows


LABELS = {
    **WORDS,
    "手机号码": "phone",
    "开户账号": "account",
    "银行帐号": "account",
    "帐号": "account",
    "银行账户名称": "holder",
    "指定收款账户名称": "holder",
    "开户名": "holder",
    "联系方式": "contact_method",
    "联系手机": "phone",
    "法定代表人或负责人": "representative",
    "法定代表人/负责人": "representative",
    "注册地址": "address",
    "通讯地址": "address",
    "电子信箱": "email",
    "证件号码": "identity",
    "身份证号": "identity",
    "证件类型": "ident_type",
}

SLOT = re.compile(
    "(" + "|".join(map(re.escape, sorted(LABELS, key=len, reverse=True))) + ")[：:]",
    re.IGNORECASE,
)

PARTY = re.compile(
    r"^(?:[（(]?[一二三四五六七八九十0-9.、]{1,5}[)）.、．]?)?(?:"
    r"甲方|乙方|[供需买卖]方|出租[方人]|承租[方人]|委托[方人]|受托[方人]|"
    r"买受人|出卖人|赠与人|受赠人|采购[方人]|供货[方人]|用人单位|劳动者)"
)

NOTICE = re.compile("送达|收件资料|通知信息|联系信息|联系方式")

BANK = re.compile("收款|银行[账帐][号户]|汇款|开户行")

SIGN = re.compile("签字|签章|盖章|签订日期|签署日")

MARK = re.compile(r"^[>*#|·•\s-]+")

SEPARATE = re.compile(r"^[=_—\-*|\\ ]{3,}$")


def row_shape(s):
    t = MARK.sub("", normalized(s)).strip("|")
    if not t:
        return "blank", ()
    hits = tuple(dict.fromkeys(LABELS[m[1].lower()] for m in SLOT.finditer(t)))
    role = PARTY.match(t)
    if (
        role
        and (len(t) < 28 or ("：" in t[:28] or ":" in t[:28]))
        and not any(x in t[:26] for x in "，。；")
    ):
        first = SLOT.search(t)
        if first is None or first.start() > role.end() + 1:
            return "party", hits
    if hits and len(t) <= 240 and SLOT.search(t).start() <= 16:
        return "field", hits
    if len(t) <= 130 and BANK.search(t) and re.search("如下|以下|指定|账户信息|收款信息", t):
        return "bank", ()
    if len(t) <= 120 and NOTICE.search(t) and (len(t) <= 36 or "如下" in t or "以下" in t):
        return "notice", ()
    if len(t) <= 50 and SIGN.search(t):
        return "signature", ()
    if SEPARATE.fullmatch(t):
        return "rule", ()
    return ("short" if len(t) <= 26 else "prose"), ()
