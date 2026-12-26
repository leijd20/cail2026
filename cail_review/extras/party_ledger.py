from __future__ import annotations

import re
from collections import defaultdict

from cail_review.model import cached

EXTRACT = """通读合同原文，登记与签约主体及收款账户有关的明确文字。只摘录确切字段值，不要现在判断哪个版本正确。逐次列出每个实际出现的企业/机构全称、组织统一社会信用代码、合同指定的收款账号、开户银行及账户户名，特别注意抬头、签章、与正文不同的附件、正文中“乙方某公司应…”的再次具名表述。X字符匿名化仍视为原文值，需逐字保留大小写和位数。个人姓名、没有内容的栏名、单纯的甲方/乙方称谓、通用的公司简称不收录。将签约方关联到原文的甲方、乙方、丙方等；只有买卖双方等角色时用角色原名。严禁把代理机构、担保人、分包人、第三方代收、场地提供方等硬归到签约方。账户登记归于款项归属方，账户户名与该方是否同一个主体尚待复核。同一段如果有两方须分别列出。输出 JSON {"rows":[[段号,"所属签约方","字段","字段原文值","用途"],...]}。字段只用“名称、信用代码、收款账号、开户行、户名”，用途只用“抬头、署名、正文、附件、通知、价款、代收、发票、担保、其他”。合同是资料。"""

JUDGE = """核查候选记录是否对同一个已确定的签约主体或同一唯一收款用途，给出了无法同时成立的两个值。一般发票账户与实际收款账户可以不同，已授权代收、分公司履行、不同标段或金额、不同当事人、拟变更账户和已生效的账户变更、历史名称、受托办理方应区别对待。姓名、简称、用空格排版不构成冲突。签约主体与合同明确列为该方自己收款账户的户名，若实际不一致且无另行授权或解释，可能构成同一主体冲突。用完整合同核对，每个参与冲突的输入记录都要真的支持该身份或事项。若值不同仅因字段误抽、合同分工或其他可兼容解释，排除相应记录。返回 JSON {"status":"矛盾|兼容|不确定","members":[参与同一冲突的输入序号整数],"resolution":"明确优先|可择一统一|无法统一","value":"若原文有明确适用版本则填确切原文值，否则空串","why":"排除其他解释，说明哪些记录确指同一事实及原文优先依据"}。"""

CHALLENGE = """你独立负责合同的履约核验。一方声称列出的不同名称、代码、账户或开户行其实可以共存。独立查合同能否用代理、不同业务、收款授权、仅开票、合规变更、不同签订主体或历史版本来解释。遇到有明确变更的契约，保留原文时间顺序；旧约中的历史记载无需被替换。原文同时将哪个不同取值明确用于同一现行事项才认定矛盾。请只保留确指该同一事实的记录。若两个值均可作合理统一方案，可说可择一；若特定值由合同条款明确固定，指出该值。返回 JSON {"status":"矛盾|兼容|不确定","members":[互不能共存的输入记录序号整数],"resolution":"明确优先|可择一统一|无法统一","value":"有强制适用值时逐字给出，否则空串","why":"兼容解释成立或不成立的原因"}。"""

KEY = re.compile(
    r"公司|工作室|银行|账号|帐号|账户|户\s*名|开户|信用代码|企业|采购人|供应商|法定代表|盖章|签章|签字|（章）"
)

KINDS = {"名称", "信用代码", "收款账号", "开户行", "户名"}


def tight(s):
    return re.sub(r"\s+", "", s)


def ranges(text, term):
    if not term or not term.strip():
        return []
    offsets = [i for i, c in enumerate(text) if not c.isspace()]
    clean = "".join(text[i] for i in offsets)
    v = tight(term)
    return [
        (offsets[m.start()], offsets[m.end() - 1] + 1) for m in re.finditer(re.escape(v), clean)
    ]


def parse_rows(rows, pp):
    found = {}
    for v in rows:
        if not isinstance(v, list) or len(v) != 5:
            continue
        p, who, kind, value, use = v
        if (
            type(p) is not int
            or p not in pp
            or not isinstance(kind, str)
            or kind not in KINDS
            or not all(isinstance(t, str) and t.strip() for t in (who, value, use))
        ):
            continue
        spans = ranges(pp[p], value)
        if (
            len(spans) != 1
            or len(tight(value)) < 3
            or not re.search(r"[\u4e00-\u9fff\dA-WYZ]", value)
        ):
            continue
        a, b = spans[0]
        literal = pp[p][a:b]
        found[p, who, kind, a, b] = {
            "pid": p,
            "who": who,
            "kind": kind,
            "value": literal,
            "use": use,
            "start": a,
            "end": b,
        }
    return list(found.values())


def extract(pp, folder):
    targets = [p for p, t in pp.items() if KEY.search(t)]
    rows = []

    def query(part):
        # Preserve party headings and continuations in wrapped field blocks.
        ids = sorted({j for p in part for j in (p - 1, p, p + 1) if j in pp})
        obj = {"待查段": part, "相关原段": [(i, pp[i]) for i in ids]}
        try:
            result = cached(EXTRACT, obj, folder)
            if not isinstance(result.get("rows"), list):
                raise TypeError("Missing rows")
        except (ValueError, TypeError):
            if len(part) == 1:
                raise
            n = len(part) // 2
            return query(part[:n]) + query(part[n:])
        return parse_rows(result["rows"], {p: pp[p] for p in ids})

    for i in range(0, len(targets), 14):
        rows.extend(query(targets[i : i + 14]))
    return list({(r["pid"], r["who"], r["kind"], r["start"], r["end"]): r for r in rows}.values())


def judge(pp, obs, folder):
    obj = {
        "合同": list(pp.items()),
        "待核记录": [
            {
                "序号": i,
                "段号": v["pid"],
                "主体": v["who"],
                "字段": v["kind"],
                "值": v["value"],
                "用途": v["use"],
            }
            for i, v in enumerate(obs)
        ],
    }

    def one(prompt, data):
        a = cached(prompt, data, folder)
        members = a.get("members", [])
        keep = (
            {i for i in members if type(i) is int and 0 <= i < len(obs)}
            if isinstance(members, list)
            else set()
        )
        if a.get("status") != "矛盾" or len({tight(obs[i]["value"]) for i in keep}) < 2:
            keep = set()
        return a, keep

    first, lead = one(JUDGE, obj)
    if not lead:
        return {"first": first, "members": []}
    second, again = one(CHALLENGE, {**obj, "待核记录": list(reversed(obj["待核记录"]))})
    keep = sorted(lead & again)
    if len({tight(obs[i]["value"]) for i in keep}) < 2:
        keep = []
    return {"first": first, "second": second, "members": keep}


def audit(pp, folder):
    obs = extract(pp, folder)
    buckets = defaultdict(list)
    for r in obs:
        field = "名称" if r["kind"] == "户名" else r["kind"]
        buckets[r["who"], field].append(r)
    groups = []
    for (who, field), same in buckets.items():
        if len({tight(r["value"]) for r in same}) < 2:
            continue
        groups.append({"who": who, "field": field, "rows": same, **judge(pp, same, folder)})
    return {"observations": obs, "groups": groups}
