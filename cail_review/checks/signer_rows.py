from __future__ import annotations

import re
from itertools import pairwise

PARTY = re.compile(
    r"甲方|乙方|供方|需方|出租[方人]|承租[方人]|买受人|出卖人|委托[方人]|受托[方人]|采购[人方]|供货[方商]|供应商|卖方|买方|寄存人|保管人|保证人|债权人|使用单位|船舶单位|赠与人|受赠人|派遣单位|用工单位|中介人|被委托方"
)

EXCLUDE = re.compile(
    r"[，。；;]|账户|开户行|联系方式|送达|签字|签章|盖章|职责|权利|义务|签约代表|经办人|联系人|联系电话|统一社会信用代码"
)

ID_VALUE = re.compile(r"[0-9A-Za-z][0-9A-Za-z\-*＊×]{7,23}")

ROLE_START = re.compile(
    r"^[甲乙丙]方|^(?:出租|承租|供货|采购|供应|买受|出卖|委托|受托|保证|赠与|受赠|寄存|保管|供|需|买|卖)[方人商]?"
)

ID = re.compile(
    r"^(?:统一社会信用代码(?:证号)?|社会信用统一代码或工商登记注册号|纳税人识别号|营业执照注册号(?:（组织机构代码）)?|身份证号码或统一社会信用代码|(?:居民)?身份证(?:件)?号(?:码)?|证件号码|证件(?:名称|类型)[：:].{0,38}(?:证件号码|证号))(?=[:：])"
)

INLINE_ROLE = re.compile(
    r"[:：][0-9A-Za-zXx*＊×-]{8,24}(?P<header>[甲乙]方(?:[（(][^（）()]{1,20}[）)])?[:：].+)$"
)

TYPE = re.compile(r"^(?:证件类型|证件名称)[：:]")

FIELDS = re.compile(r"^(?:[\u4e00-\u9fff/（）()]{1,20})[：:]")

END = re.compile(r"^根据|^依据|^鉴于|^第一条|^一[、.](?!\d)|^双方.{0,12}协议|^本合同[的系为]")

COMPANY = re.compile(
    r"公司|企业|合作社|银行|学校|医院|机关|中心|事业单位|事务所|办事处|政府|协会|研究院|专业社"
)

INDIVIDUAL = re.compile(r"^[\u3400-\u9fffXx某]{2,4}$")


def clean(s):
    return re.sub(r"[\s*#>]+", "", s)


def boundary(s):
    a, sep, b = (
        re.split(r"([：:])", clean(s), maxsplit=1) if re.search(r"[：:]", s) else ("", "", "")
    )
    if (
        not sep
        or len(a) > 27
        or EXCLUDE.search(a)
        or not PARTY.search(a)
        or not ROLE_START.search(a)
    ):
        return None
    return a, b


def kind(s):
    s = clean(s)
    if not s:
        return ""
    if ID.match(s):
        return "id"
    if TYPE.match(s):
        return "type"
    return (
        re.split(r"[：:]", s)[0] if FIELDS.match(s) and len(s) < 140 and not END.match(s) else None
    )


def kind_person(owner):
    title, value = owner
    name = re.split(r"[(（,，;；。]|(?:统一社会信用代码|证件号码|地址)[：:]", value)[0]
    if re.search("会员姓名|劳动者姓名|自然人姓名", title):
        return "person"
    if COMPANY.search(name) or COMPANY.search(title):
        return "org"
    if INDIVIDUAL.fullmatch(name) or re.search("个人|自然人|会员姓名|劳动者|申请人", title):
        return "person"
    return None


def tables(pp):
    low = min(pp)
    blocks = []
    entries = []
    for p, s in pp.items():
        if p - low > 54:
            break
        field = clean(s)
        suffix = INLINE_ROLE.match(field, ID.match(field).end()) if ID.match(field) else None
        if suffix:
            entries.extend([(p, field[: suffix.start("header")]), (p, suffix["header"])])
        else:
            entries.append((p, s))
    for i, (p, s) in enumerate(entries):
        if p - low > 37:
            break
        h = boundary(s)
        if not h:
            continue
        fields = []
        for q, row in entries[i + 1 : i + 18]:
            if boundary(row):
                break
            k = kind(row)
            if k is None:
                break
            fields.append((q, k))
        blocks.append((p, h, fields, i))
    return blocks


def propose(pp):
    out = {}
    for left, right in pairwise(tables(pp)):
        if left[1][0] == right[1][0] or left[3] + len(left[2]) + 1 != right[3]:
            continue
        for own, peer in ((left, right), (right, left)):
            oh, who, rows, _ = own
            ph, other, other_rows, _ = peer
            if (
                not rows
                or any(k == "id" for _, k in rows)
                or re.search(r"(?:证件号码|信用代码|身份证号)[：:]", who[1])
            ):
                continue
            # Remove trailing layout rows only when an actual identifier precedes them.
            peers = [p for p, k in other_rows if k == "id"]
            if len(peers) != 1:
                continue
            ref = peers[0]
            j = other_rows.index((ref, "id"))
            if j >= len(rows) or rows[j][1] != "":
                continue
            q = rows[j][0]
            if sum(not k for _, k in rows[: j + 1]) > 1:
                continue
            a = kind_person(who)
            b = kind_person(other)
            own_type = next((p for p, k in rows[:j] if k == "type"), None)
            if a and b and a != b and not own_type:
                continue
            concordant = [
                p for (p, k), (_, l) in zip(rows, other_rows) if k and k == l and k != "id"
            ]
            if any(k and l and k != l for (_, k), (_, l) in zip(rows, other_rows)):
                continue
            if a != b and not concordant and not own_type:
                continue
            if not (a and a == b or own_type or concordant):
                continue
            out.setdefault(q, []).append(
                {
                    "p": q,
                    "party": who[0],
                    "h": oh,
                    "peer_header": ph,
                    "peer_pid": ref,
                    "field_label": re.split(r"[：:]", pp[ref], maxsplit=1)[0].strip(" *#"),
                    "paired_anchors": concordant,
                    "own_type": own_type,
                }
            )
    return [v[0] for v in out.values() if len(v) == 1]


def permitted_value(v, pp):
    out = v.get("second", {})
    p = out.get("source")
    val = out.get("value")
    quote = out.get("quote")
    if (
        type(p) is not int
        or p not in pp
        or p in {v["p"], v["peer_pid"], v["peer_header"]}
        or not isinstance(val, str)
        or not ID_VALUE.fullmatch(val)
        or len(set(val.upper().replace("X", "").replace("-", ""))) < 3
        or not isinstance(quote, str)
        or val not in quote
        or quote not in pp[p]
    ):
        return ""
    if re.search(r"代理(?:商|人)|另行委托|曾用|无效|旧证|开户银行", pp[p]):
        return ""
    owner = next((h for pid, h, _, _ in tables(pp) if pid == v["h"] and h[0] == v["party"]), None)
    if not owner:
        return ""
    role = PARTY.findall(owner[0])
    name = re.split(r"[（(，,；;。]|(?:统一社会信用代码|证件号码|地址)[：:]", owner[1])[0]
    other_roles = {r for _, h, _, _ in tables(pp) for r in PARTY.findall(h[0])} - set(role)
    field = re.compile(
        r"(?:统一社会信用代码|纳税人识别号|营业执照注册号|证件号码|身份证号码|工商登记注册号)"
        r"(?:为|[：:])(" + ID_VALUE.pattern + r")(?![a-zA-Z0-9])"
    )
    attributed = set()
    found_source = False
    for q, line in pp.items():
        for clause in re.split(r"[；;。\n]", clean(line)):
            if any(r in clause for r in other_roles) or re.search(
                r"代理[商人]|旧证|曾用|已注销", clause
            ):
                continue
            for m in field.finditer(clause):
                prefix = clause[: m.start()]
                if any(r in prefix for r in role) or (len(name) >= 3 and name in prefix):
                    attributed.add(m[1])
                    found_source |= q == p and m[1] == val
    return val if found_source and attributed == {val} else ""
