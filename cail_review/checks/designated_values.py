from __future__ import annotations

import re
from dataclasses import dataclass

ROLE = re.compile(r"[甲乙丙丁]方")

EMAIL = r"[A-Z0-9_+.%\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}"

ACCOUNT = r"(?:[0-9Xx＊*][- ]?){8,34}[0-9Xx＊*]"

BANK = r"(?:[\u4e00-\u9fffA-Z0-9]{1,34}(?:银行|支行|分行|信用社|营业部))(?:[\u4e00-\u9fffA-Z0-9]{0,22}(?:支行|分行|营业部))?"

TOKEN = {
    k: re.compile(v, re.IGNORECASE)
    for k, v in (("email", EMAIL), ("bank", BANK), ("account", ACCOUNT))
}

BLANK = re.compile(r"【[^】\n]{0,40}】|_{2,}|待(?:补充|提供|填写)|待填")

LABEL = re.compile(
    r"(?P<email>电子邮箱|电子邮件地址|(?<!电子)邮箱|E-?mail)|(?P<account>银行账\s*[号户]|银[行]?帐\s*号|[账帐]\s*号)|(?P<bank>开户银行|开户行)|(?P<pair>[甲乙丙丁]方)(?=\s*[：:])",
    re.IGNORECASE,
)

SPACE = re.compile(r"[\s：:*]*(?:(?:已(?:书面)?)?(?:变更为|改为|更新为|为)\s*[:：]?\s*)?")

DELIM = re.compile(r"(?=[；;，,。|）)\n]|$)")

PROFILE = re.compile(
    r"地址|住所|邮编|邮政编码|姓名|电话|手机|联系|证件|证号|法定|代理|授权代表|信用代码|传真|电子邮|甲方|乙方|丙方|银行|开户|账|帐|户名|税号|税人|^国籍"
)

PAYER = re.compile(r"收款|结算账户|付款至|支付至|汇入")

NOTICE = re.compile(r"送达|本合同通知|通知邮箱|通知地址|接收通知")

BILL = re.compile(r"发票|开票")

OFF = re.compile(
    r"作废|停用|停止使用|不再使用|旧账户|旧账号|旧邮箱|原收款账号|历史|举例|示例|例如|其他项目|其它项目|另一项目|仅供参考|代理机构"
)

UPDATE = re.compile(
    r"(?:书面|签章|盖章|生效|确认).{0,30}(?:变更|改为|更新|替换)|(?:变更|更新).{0,18}(?:已生效|书面确认)"
)

HEADER_LINK = re.compile(
    r"(?:双方|各方|合同|协议|通知|送达).{0,38}(?:首部|首页|首栏|抬头|第一部分).{0,55}(?:邮箱|电子邮件|联系.{0,4}方式).{0,40}(?:送达|通知|有效)|(?:送达|通知).{0,36}(?:以|使用|发送至).{0,18}(?:首页|首部|第一部分)"
)

INACTIVE = re.compile(
    r"不(?:接受|使用|采用|启用)电子邮件(?:送达)?|(?:邮件|邮箱).{0,8}(?:不启用|不作为送达)|(?:通知|送达)仅(?:限|用)(?:邮寄|快递|专人)"
)

PENDING = re.compile(r"(?:通知|送达).{0,12}(?:邮箱|电子邮件).{0,9}以.{0,8}另行.{0,8}确认为准")

CHANGE_ONLY = re.compile(
    r"如有变更|如需变更|若.{0,12}变更|变更.{0,10}(?:应提前|须提前|应当|应及时)"
)

GUARD = re.compile(
    r"仅供.{0,8}咨询|限于.{0,8}咨询|仅用于.{0,8}发票|仅供.{0,8}开票|发票接收|投标|保证金|其他项目|另一项目|历史|示例|举例|例如"
)

BILL_ONLY = re.compile(r"(?:首部|首页|首栏).{0,12}邮箱.{0,12}仅(?:供|用).{0,12}(?:发票|开票)")

BASIC_ONLY = re.compile(
    r"(?:通知|送达).{0,15}邮箱.{0,25}(?:日常|业务).{0,12}(?:分开登记|无关)|(?:表内|首部|首页).{0,12}邮箱.{0,8}(?:只收|仅收|仅供|只用于).{0,9}(?:发票|日常业务)"
)

PENDING_NOTICE = re.compile(
    r"尚未(?:送达|发出|签收|盖章|确认|生效)|未经(?:签收|确认|盖章)|原(?:邮箱|账号|账户)继续有效"
)

ACTIVE_NOTICE = re.compile(
    r"已经?(?:生效|签收|盖章并送达)|已书面确认|已签章并送达|已经?收到.{0,8}变更通知|双方已.{0,8}确认"
)

CHANGED = re.compile(
    r"(?:账号|账户|开户行|邮箱)(?:已)?(?:变更为|更新为|改为)|已书面确认变更|已生效的书面变更"
)


def change_state(s, following):
    if not CHANGED.search(s):
        return False, False
    decision = s
    if re.search(r"上述|该通知|变更通知|原收款|原账号|原邮箱", following):
        decision += " " + following
    if PENDING_NOTICE.search(decision):
        return False, True
    return bool(ACTIVE_NOTICE.search(decision)), False


@dataclass(frozen=True)
class Field:
    pid: int
    kind: str
    role: str
    use: str
    start: int
    end: int
    value: str
    concrete: bool
    updated: bool = False
    obsolete: bool = False


def previous_header(pars, p):
    for q in range(p - 1, max(min(pars) - 1, p - 15), -1):
        s = pars.get(q, "").strip().strip("*")
        if not s:
            continue
        if len(s) > 170:
            break
        roles = ROLE.findall(s)
        if len(set(roles)) == 1 and (
            PAYER.search(s)
            or NOTICE.search(s)
            or BILL.search(s)
            or re.match(r"^(?:[（(]?\d+[)）.、]?\s*)?[甲乙丙丁]方", s)
        ):
            return s
        if not PROFILE.search(re.sub(r"\s+", "", s)) and not re.search(
            r"公司名称|单位名称|开户名称|纳税人识别号", s
        ):
            break
    return ""


def extract(pars):
    result = []
    for p, s in pars.items():
        if not LABEL.search(s):
            continue
        header = previous_header(pars, p)
        skip = 0
        for m in LABEL.finditer(s):
            if m.start() < skip:
                continue
            k = m.lastgroup
            start = SPACE.match(s, m.end()).end()
            # A bare adjacent field is not its predecessor's value.
            at = s[start:]
            if k == "pair":
                lead = s[max(0, m.start() - 85) : m.start()]
                if not re.search(r"电子(?:邮件|邮箱)|邮箱", lead) or not (
                    BLANK.match(at) or TOKEN["email"].match(at)
                ):
                    continue
                k = "email"
            if k == "email" and at.lower().startswith("e-mail"):
                continue
            pos = s[max(0, m.start() - 110) : m.start()]
            clause = re.split(r"[；;。|\n]", pos)[-1]
            nearby = clause or pos
            who = ROLE.findall(nearby)
            if m.lastgroup == "pair":
                role = m[0]
            elif who:
                role = who[-1]
            else:
                h = ROLE.findall(header)
                role = h[-1] if h else ""
            blank = BLANK.match(at)
            literal = TOKEN[k].match(at)
            if (
                literal
                and k == "bank"
                and (
                    re.search(
                        r"确认|填写|提供|指定|变更|依据|约定|书面|收款人|开户银行|详见",
                        literal[0],
                    )
                    or re.match(r"[a-zA-Z0-9\u4e00-\u9fff]", at[literal.end() :])
                )
            ):
                literal = None
            if not (blank or literal or DELIM.match(at)):
                continue
            v = (blank or literal).group() if blank or literal else ""
            if not role and blank:
                rs = ROLE.findall(v)
                if len(set(rs)) == 1:
                    role = rs[0]
            if not role:
                # Inline bank groups often put the party in the introductory clause.
                hs = ROLE.findall(re.split(r"[。；;]", s[: m.start()])[0])
                role = hs[0] if len(set(hs)) == 1 else ""
            # Do not interpret a discussion of an e-mail channel as a field.
            if not v and not re.match(r"\s*[：:]", s[m.end() :]):
                continue
            same = re.split(r"[。；;]", s[: m.start()])[-1]
            before = s[: m.start()]
            scope = (
                before
                if re.search(r"送达|开票|发票|收款|结算账户|其他项目|首部|通知", before)
                else header
            )
            basis = same or scope
            if not re.search(r"邮箱|送达|通知|收款|结算账户|发票|开票", same):
                basis = scope
            use = (
                "exclude"
                if GUARD.search(same)
                else "billing"
                if BILL.search(basis)
                else "notice"
                if k == "email" and NOTICE.search(basis + s[m.start() : m.end()])
                else "payment"
                if k != "email" and PAYER.search(basis)
                else "basic"
            )
            updated = bool(UPDATE.search(s[:start]) and not CHANGE_ONLY.search(s[:start]))
            effective, pending = change_state(s, pars.get(p + 1, ""))
            updated = effective or (updated and not pending)
            tail = re.split(r"[；;。]", s[start + len(v) :], maxsplit=1)[0]
            retired = bool(
                re.search(r"草案|旧稿|作废版本|历史资料|曾用", same)
                or re.match(r"[，,\s]*(?:已(?:经|明确)?(?:作废|停用|废止)|不再有效)", tail)
            )
            obsolete = pending or retired or bool(OFF.search(same) and not updated)
            result.append(
                Field(
                    p,
                    k,
                    role,
                    use,
                    start,
                    start + len(v),
                    v,
                    bool(literal),
                    updated,
                    obsolete,
                )
            )
            skip = start + len(v)
    return result


def key(f):
    return (
        f.value.replace(" ", "").replace("-", "")
        if f.kind == "account"
        else f.value.lower()
        if f.kind == "email"
        else f.value
    )


UNSIGNED = re.compile(
    r"(?:尚未|仍未|未曾|未予|均未|均未获|未经)(?:双方)?(?:签认|签字|签章|批准|核准|确认)"
)

APPLICATION = re.compile(
    r"(?:收款|划款|转账|账户).{0,8}(?:申请|方案|候选)|(?:拟用|备选).{0,8}(?:账号|账户)"
)

FUTURE_NOTICE = re.compile(
    r"([甲乙丙丁]方)(?:将|拟|应).{0,12}(?:另签|另行签署|另行出具).{0,16}(?:送达|通知).{0,8}(?:确认单|确认书)"
)

MISSING_NOTICE = re.compile(
    r"(?:尚未|暂未|仍未|未曾).{0,8}(?:取得|签署|签发|收到).{0,8}(?:确认单|确认书)"
)


def rejected_payment_lines(pars):
    rejected = set()
    for p, s in pars.items():
        if not APPLICATION.search(s):
            continue
        decision = s
        following = pars.get(p + 1, "")
        if re.search(r"上述|这些|两份|本申请", following):
            decision += " " + following
        if UNSIGNED.search(decision):
            rejected.add(p)
    return rejected


def pending_recipient(target, pars):
    if target.kind != "email" or target.concrete or target.use != "notice":
        return False
    for p in range(target.pid - 1, target.pid - 7, -1):
        clause = pars.get(p, "")
        pending = FUTURE_NOTICE.search(clause)
        if (
            pending
            and pending[1] == target.role
            and MISSING_NOTICE.search(clause + " " + pars.get(p + 1, ""))
        ):
            # A later express designation for this party overrides the pending notice.
            return not any(
                target.role in pars.get(q, "")
                and NOTICE.search(pars[q])
                and TOKEN["email"].search(pars[q])
                for q in range(p + 1, target.pid)
            )
    return False


REQUIRES_CONFIRMATION = re.compile(
    r"(?:仅(?:依|按|以|凭)|只(?:凭|以|按)).{0,24}(?:确认单|确认书|签章凭证).{0,18}(?:确定|划付|付款|为准)|应在付款前另签.{0,12}账户确认书"
)


def unsigned_settlement(target, pars, rejected):
    if target.kind == "email" or target.use != "payment" or target.concrete:
        return False
    for p in rejected:
        if not 0 < target.pid - p <= 6 or target.role not in pars[p]:
            continue
        nearby = " ".join(pars.get(q, "") for q in range(p - 2, p + 1))
        if REQUIRES_CONFIRMATION.search(nearby):
            return not any(
                target.role in pars.get(q, "")
                and PAYER.search(pars[q])
                and TOKEN["account"].search(pars[q])
                for q in range(p + 1, target.pid)
            )
    return False


def select(target, source, text, profiles, rejected):
    if target.use in ("billing", "exclude"):
        return None
    if target.kind == "email":
        if INACTIVE.search(text) or PENDING.search(text) or BILL_ONLY.search(text):
            return None
        allowed = {"notice"}
        if HEADER_LINK.search(text) and not BASIC_ONLY.search(text):
            allowed.add("basic")
    else:
        if target.use != "payment" or DELEGATED.search(text) or NO_WIRE.search(text):
            return None
        allowed = {"payment"}
    found = [
        f
        for f in source
        if f.pid != target.pid
        and (target.kind == "email" or f.pid not in rejected)
        and f.kind == target.kind
        and f.concrete
        and not f.obsolete
        and f.role == target.role
        and f.use in allowed
        and (f.use != "basic" or f.pid in profiles)
    ]
    changed = [f for f in found if f.updated]
    found = changed or found
    if len({key(f) for f in found}) == 1:
        return found[0]
    return None


DELEGATED = re.compile(r"代收|代为收款|债权转让|收款人变更|改由.{0,16}收款|让与.{0,16}债权")

NO_WIRE = re.compile(
    r"(?:仅限|只(?:能|接受)|仅采用)现金(?:支付|结算)|不使用(?:银行)?转账|(?:转账|收款账户)栏(?:不启用|留空)"
)

PAY_HEAD = re.compile(
    r"^(?:[0-9.． ]+)?([甲乙丙丁]方)(?:的)?(?:货款)?收款(?:账户)?信息(?:如下)?[：:]?$"
)


def confirmed_heading_repairs(pars, current, source, eligible, text):
    edits = {}
    evidence = []
    if DELEGATED.search(text) or NO_WIRE.search(text) or CHANGED.search(text):
        return edits, evidence
    for p, s in pars.items():
        if p not in eligible or s == current[p]:
            continue
        a, b = PAY_HEAD.fullmatch(s.strip()), PAY_HEAD.fullmatch(current[p].strip())
        if not a or not b or a[1] == b[1]:
            continue
        # A payee's intact bank and account must each be corroborated outside this block.
        # The other party must have its own different account in the source.
        bykind = {
            k: [
                f
                for f in source
                if p < f.pid <= p + 3
                and f.concrete
                and f.kind == k
                and f.role == a[1]
                and f.use == "payment"
            ]
            for k in ("account", "bank")
        }
        if not all(len(xs) == 1 for xs in bykind.values()):
            continue
        if not all(
            any(
                f.kind == k
                and f.role == a[1]
                and f.use == "payment"
                and f.concrete
                and not p <= f.pid <= p + 3
                and key(f) == key(xs[0])
                for f in source
            )
            for k, xs in bykind.items()
        ):
            continue
        if not any(
            f.role == b[1]
            and f.kind == "account"
            and f.use == "payment"
            and f.concrete
            and key(f) != key(bykind["account"][0])
            for f in source
        ):
            continue
        edits[p] = current[p].replace(b[1], a[1], 1)
        evidence.append(
            {
                "pid": p,
                "kind": "payee",
                "role": a[1],
                "action": "corroborated_payee",
                "add_missing": False,
                "source": bykind["account"][0].pid,
                "previous": b[1],
                "replacement": a[1],
            }
        )
    return edits, evidence


def plan(pars, current, eligible):
    source = extract(pars)
    rejected = rejected_payment_lines(pars)
    text = "\n".join(pars.values())
    heads, proof = confirmed_heading_repairs(pars, current, source, eligible, text)
    current = {**current, **heads} if heads else current
    draft = extract(current)
    profiles = set()
    for p, s in pars.items():
        if re.search(
            r"^\s*(?:#+\s*)?(?:第[一二三四五六七八九十1-9]+[条章节]|一[、.．]|鉴于|依据.{0,24}民法典|双方.{0,8}协商一致)",
            s.strip("*"),
        ):
            break
        profiles.add(p)
    tail_link = re.search(r"第一部分尾部.{0,40}(?:邮箱|电子邮件)", text)
    if tail_link:
        tail = [p for p, s in pars.items() if s.strip().rstrip("：:") == "第一部分尾部"]
        if len(tail) == 1:
            end = next(
                (
                    p
                    for p, s in sorted(pars.items())
                    if p > tail[0] and re.match(r"第二部分", s.strip())
                ),
                max(pars) + 1,
            )
            profiles = {p for p in pars if tail[0] < p < end}
        else:
            profiles = set()
    changes = {}
    for t in source:
        if not t.role or t.use in ("billing", "exclude"):
            continue

        def matches(f, t=t):
            return (f.pid, f.role, f.kind) == (t.pid, t.role, t.kind)

        if sum(map(matches, source)) != 1:
            continue
        fields = [f for f in draft if matches(f)]
        if len(fields) != 1:
            continue
        [f] = fields
        pending_field = pending_recipient(t, pars) or unsigned_settlement(t, pars, rejected)
        witness = None if pending_field else select(t, source, text, profiles, rejected)
        if t.concrete:
            if t.pid not in eligible:
                continue
            if not f.concrete or key(f) == key(t):
                continue
            same = [
                x
                for x in source
                if x.pid != t.pid and x.kind == t.kind and x.concrete and key(x) == key(f)
            ]
            if witness and key(witness) == key(t):
                pass
            elif (
                same
                and all(x.role and x.role != t.role for x in same)
                and not any(x.updated for x in same)
            ):
                witness = t
            else:
                continue
        if witness:
            if t.pid not in eligible and (
                t.concrete
                or t.use not in ("payment", "notice")
                or (t.kind == "email" and not t.value)
            ):
                continue
            if f.concrete and key(f) == key(witness):
                continue
            val = witness.value
            reason = "confirmed"
        elif f.concrete:
            if t.pid not in eligible:
                continue
            seen = [x for x in source if x.concrete and x.kind == f.kind and key(x) == key(f)]
            excluded = all(
                x.role and (x.role != t.role or x.use in ("exclude", "billing") or x.obsolete)
                for x in seen
            )
            occurrences = {p for p, s in pars.items() if f.value.lower() in s.lower()}
            refused_payment = f.kind != "email" and bool(occurrences) and occurrences <= rejected
            blocked = (
                pending_field
                or refused_payment
                or (
                    f.kind == "email"
                    and (
                        INACTIVE.search(text)
                        or PENDING.search(text)
                        or BILL_ONLY.search(text)
                        or (
                            BASIC_ONLY.search(text)
                            and not any(
                                x.use == "notice" and x.role == t.role and not x.obsolete
                                for x in seen
                            )
                        )
                        or (
                            tail_link
                            and all(x.pid not in profiles and x.use != "notice" for x in seen)
                            and all(
                                p not in profiles
                                for p, s in pars.items()
                                if f.value.lower() in s.lower()
                            )
                        )
                    )
                )
            )
            if seen and not (excluded or blocked):
                continue
            if not seen and f.value.lower() in text.lower() and not blocked:
                continue
            if f.kind == "email":
                val = (
                    "未启用"
                    if INACTIVE.search(text)
                    else "以" + t.role + "在首次电子送达前向对方书面确认的邮箱为准"
                )
            else:
                if t.use != "payment" or (
                    not seen and not blocked and f.value.replace(" ", "") in text.replace(" ", "")
                ):
                    continue
                val = (
                    "未启用"
                    if NO_WIRE.search(text)
                    else "以"
                    + t.role
                    + "在首次付款前向付款方书面确认的"
                    + ("开户行" if t.kind == "bank" else "银行账号")
                    + "为准"
                )
            reason = "unsupported_value"
        else:
            continue
        changes.setdefault(t.pid, []).append((f.start, f.end, val))
        proof.append(
            {
                "pid": t.pid,
                "kind": t.kind,
                "role": t.role,
                "action": reason,
                "source": witness.pid if witness else None,
                "add_missing": t.pid not in eligible,
                "previous": f.value,
                "replacement": val,
            }
        )
    out = dict(heads)
    for p, items in changes.items():
        s = current[p]
        right = len(s) + 1
        for start, end, v in sorted(items, reverse=True):
            if end > right:
                raise ValueError("Overlapping fields")
            s = s[:start] + v + s[end:]
            right = start
        if s != current[p]:
            out[p] = s
    return out, proof
