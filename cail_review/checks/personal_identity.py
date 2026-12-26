from __future__ import annotations

import re

HEADER = re.compile(
    r"^\s*(?P<role>[甲乙丙]方)\s*[（(](?:会员|学员|投保人|委托人|借款人|客户|承租人|自然人)?姓名[）)]\s*[:：]\s*"
    r"(?P<company>[^，。；;：:\s（）()]{2,60}(?:公司|企业|合作社))\s*$"
)

ID_VALUE = r"[A-Za-z0-9*＊×]{8,24}"

ID_ROW = re.compile(r"(?:居民)?身份证(?:件)?号(?:码)?\s*[:：]\s*(" + ID_VALUE + r")\s*$")

PERSON = r"[\u3400-\u9fff]{2,5}(?:·[\u3400-\u9fff]{1,5})?"

SIGN = re.compile(
    r"\s*([甲乙丙]方)\s*(?:[（(]本人[）)])?\s*(?:签名|签字)\s*[:：]\s*("
    + PERSON
    + r")\s*[。；;]?\s*$"
)

BILL = re.compile(
    r"(?P<role>[甲乙丙]方)(?:的)?(?:开票信息|开票资料|发票信息)\s*[:：]\s*"
    r"(?:姓名|个人姓名)\s*[:：]\s*(?P<name>" + PERSON + r")\s*[；;，,]\s*"
    r"(?:纳税人识别号\s*[/／]\s*)?(?:居民)?身份证(?:件)?号(?:码)?\s*[:：]\s*(?P<id>"
    + ID_VALUE
    + r")(?![\w*＊×])"
)

UNSAFE_SCOPE = re.compile(
    r"另(?:一份?|份)(?:合同|协议)|(?:示例|样例|范例|作废|失效|旧版?|原版|原有|变更前|第三方|代办|代理人)(?:的)?[甲乙丙]?方?(?:的)?(?:签名|签字|开票|发票|资料)"
    r"|(?:信息|资料)(?:仅供参考|仅为示例|已失效|已作废)|(?:示例|样例|作废|失效)[：:].{0,12}[甲乙丙]方"
    r"|(?:姓名|签约主体|签约方|会员|学员|开票资料|开票信息).{0,10}(?:现变更为|更名为|由.{1,10}变更为)|补充协议约定.{0,12}(?:变更|取代)"
)

PLACEHOLDER = {"待补充", "待填写", "姓名", "签名", "无", "本人签字", "未填写"}


def plan(pars, draft, eligible):
    targets = [(p, HEADER.fullmatch(pars[p])) for p in sorted(eligible) if p in pars]
    targets = [(p, m) for p, m in targets if m]
    if not targets:
        return {}, []
    if any(UNSAFE_SCOPE.search(t) for body in (pars, draft) for t in body.values()):
        return {}, []
    edits, proofs = {}, []
    for p, header in targets:
        role = header["role"]
        q = next((k for k in sorted(pars) if k > p and pars[k].strip()), None)
        own = ID_ROW.fullmatch(pars[q].strip()) if q is not None else None
        if not own or draft[q].strip() != pars[q].strip():
            continue
        id_value = own[1]
        if sum(ch.isdigit() for ch in id_value) < 4:
            continue
        witnesses = []
        for body in (pars, draft):
            signatures = [
                (k, s[2]) for k, t in body.items() if (s := SIGN.fullmatch(t)) and s[1] == role
            ]
            bills = [
                (k, m["name"], m["id"])
                for k, t in body.items()
                for m in BILL.finditer(t)
                if m["role"] == role
            ]
            if not signatures or not bills:
                break
            names = {s for _, s in signatures}
            names.update(s for _, s, _ in bills)
            if len(names) != 1 or any(i != id_value for _, _, i in bills):
                break
            name = names.pop()
            if name in PLACEHOLDER or len({p, q, signatures[0][0], bills[0][0]}) != 4:
                break
            witnesses.append((name, signatures[0][0], bills[0][0]))
        if len(witnesses) != 2 or witnesses[0] != witnesses[1]:
            continue
        current = HEADER.fullmatch(draft[p])
        if not current or current["role"] != role or current["company"] != header["company"]:
            continue
        name, signature, billing = witnesses[0]
        a, b = current.span("company")
        edits[p] = draft[p][:a] + name + draft[p][b:]
        proofs.append(
            {
                "pid": p,
                "role": role,
                "id_pid": q,
                "signature_pid": signature,
                "billing_pid": billing,
            }
        )
    return edits, proofs
