from __future__ import annotations

import re

FIELDS = {
    "name": r"单位名称|购方名称|购买方名称|企业名称|公司名称|开户名称|户名|名称|发票抬头",
    "tax": r"(?:单位)?纳税人识别号(?:[（(](?:税号|统一社会信用代码)[）)])?|统一社会信用代码|税号",
    "bank": r"开户银行(?:名称)?|开户行(?:名称)?|银行名称",
    "account": r"(?:银行|开户行?|结算)?[账帐]号|银行[账帐]户",
    "address": r"(?:单位|注册|公司|经营|联系|开票)?地址",
    "phone": r"(?:单位|联系|固定|开票)?电话(?:号码)?",
}

NAMES = {
    "name": "单位名称",
    "tax": "纳税人识别号",
    "bank": "开户行",
    "account": "银行账号",
    "address": "地址",
    "phone": "电话",
}

PREFIX = re.compile(
    r"^(?:(?:第?[一二三四五六七八九十0-9.（）()、]+[、.)）条款]?))?(?:[甲乙丙]方|购买方|购方|需方|买方|采购人|委托方)?(?:增值税(?:专用|普通)?发票|发票|开票)(?:基本)?(?:资料|信息)(?:为|如下|如下所示)?[：:]?$"
)

LABEL = re.compile(
    r"(?:^|[；;，,、/])\s*(" + "|".join(f"(?:{v})" for v in FIELDS.values()) + r")[：:]"
)

EXPLICIT = re.compile(
    r"专(?:用发)?票|开票.{0,20}(?:开户行|银行账号)|(?:开户行|银行账号).{0,20}开票"
)

LIMITED = re.compile(
    r"(?:开票|发票|本项目|本栏|上述资料|其余资料|其余栏位).{0,40}(?:只需|仅(?:需|填|使用)|免填|无需登记|无须登记|以(?:另附|附件)|可留空)|改为.{0,12}普通发票"
)

PAIRS = {
    "地址及电话": ("address", "phone"),
    "地址、电话": ("address", "phone"),
    "地址电话": ("address", "phone"),
    "单位地址及电话": ("address", "phone"),
    "开户行及账号": ("bank", "account"),
    "开户银行及账号": ("bank", "account"),
}


def clean(s):
    return re.sub(r"[\s*#]+", "", s)


def field_names(line):
    text = clean(line)
    title = re.split("[：:]", text, 1)[0]
    first = PAIRS.get(title)
    if first:
        return set(first)
    hits = list(LABEL.finditer(text))
    if not hits or hits[0].start() != 0:
        return set()
    names = {k for m in hits for k, pattern in FIELDS.items() if re.fullmatch(pattern, m[1])}
    if "bank" in names and re.search(
        r"(?:^|[^0-9Xx*＊])(?:[0-9Xx*＊][- ]?){9,}(?![0-9Xx*＊])", text
    ):
        names.add("account")
    if "account" in names and re.search(
        r"(?:银行|信用社).{0,20}(?:支行|分行|营业部)",
        text.partition("：")[2] or text.partition(":")[2],
    ):
        names.add("bank")
    return names


def supplanted(pp, h):
    target = clean(pp[h])
    roles = {p for p in ("甲方", "乙方") if p in target}
    for s in pp.values():
        s = clean(s)
        for clause in re.split("[。；;]", s):
            if re.search(
                r"(?:其他|其它|另一|上期)(?:项目|交易|订单|业务)|(?:示例|举例|参考案例)",
                clause,
            ):
                continue
            named = {p for p in ("甲方", "乙方") if p + "开票" in clause}
            if roles and named and roles.isdisjoint(named):
                continue
            if re.search(
                r"(?:本项目|本次(?:交易|结算)|本合同|双方).{0,25}(?:免票结算|免予开票|无需开票|不再开票|无须开票)",
                clause,
            ):
                return True
            if re.search(
                r"(?:原表|本表|前表|该表|上表|开票栏|开票资料|专票表).{0,15}(?:作废|废止|停止使用|撤销|取消使用)",
                clause,
            ) and not re.search(
                r"(?:若|如因|如果|除非|不得|不可|不能|未予|尚未).{0,20}(?:作废|废止|撤销|停止使用|取消使用)",
                clause,
            ):
                return True
            if LIMITED.search(clause) or re.search(
                r"(?:开票资料表?|发票资料表?|开票栏|专票表|该表|其余栏位).{0,12}"
                r"(?:已(?:经)?(?:停用|作废|取消)|仅供(?:存档|参考)|无需填写|均已取消|不再适用)",
                clause,
            ):
                return True
    return False


def proposals(pp):
    out = []
    for h, s in pp.items():
        if not PREFIX.fullmatch(clean(s)):
            continue
        printed = set()
        blank = []
        k = h + 1
        conflict = False
        while k in pp and k <= h + 8:
            if not pp[k].strip():
                blank.append(k)
            elif keys := field_names(pp[k]):
                if keys & printed:
                    conflict = True
                printed.update(keys)
            else:
                break
            k += 1
        if (
            conflict
            or not {"name", "tax"} <= printed
            or not 1 <= len(blank) <= 4
            or k - h - 1 not in (5, 6)
        ):
            continue
        needs = FIELDS.keys() - printed
        if not needs or not needs & {"bank", "account"}:
            continue
        why = "每行独列或可识别的合并栏"
        if len(needs) != len(blank):
            if len(blank) != 1 or len(needs & {"bank", "account"}) != 1 or k - h - 1 != 5:
                continue
            needs = needs & {"bank", "account"}
            why = "精简表中已列有一项银行字段"
        # Two identifiers followed by trailing space are insufficient without an active detailed invoice context.
        if len(printed) == 2 and not any(
            EXPLICIT.search(pp.get(q, "")) for q in range(max(1, h - 6), h)
        ):
            continue
        veto = supplanted(pp, h)
        out.append(
            {
                "h": h,
                "blank": blank,
                "need": sorted(NAMES[k] for k in needs),
                "printed": sorted(NAMES[k] for k in printed),
                "basis": why,
                "limited": veto,
            }
        )
    return out


SCOPE = """你是发票经办人，请就问题里的购买方开票资料逐字段做可执行性核对。表内的开户银行不是银行账号，签约信息、收款路径、第三方的相似资料不能代替本次购买方开票信息。有明确的同一购买方同一用途完整附件取代本表，或只需名称税号、已取消、表内其他栏内嵌该值时，应判为可省。合同确实采用本表，表内未提供这些字段，且无等效资料、简式或免填时，报告本表启用且缺证。不要裁决哪一行、也不用谈法律要求。输出 {"rows":[{"h":整数,"use":"本表启用|另表替代|简式或未启用|不确定","absent":["逐项原样返回经核对本表确实没有的候选字段名"],"reference":支持本表生效或被替代的连续原文短句,"source":短句所在的单个整数段号}]}。"""

RECONSTRUCT = """校验一张可能有缺行的开票信息表，表格前后的空段只按文档原段号计数。请独立为所提字段集合寻找反证，例如收款、签署、开票三者是否混淆，银行号是否在开户行同行，表格是否为精简版，附近是否存在多余排版空行。一张单字段逐行列示、已存单位名称和税号并确认用于开票的表，若现存开户银行而账号位置出现一行空缺，可结合邻接位置确认。一张多行整段删失的表仅在专票或合同要求详单且空行数、已列字段支持具体缺失字段集合时确认。不要凭一般习惯替普通发票补全栏，不猜数值。输出 {"rows":[{"h":表头整数,"positions":[有依据的原空行号],"fields":[被删字段集合，同义词按输入的候选名称原样写],"reason":"为何是缺行或留白"}]}。"""


def judgment_for(rows, heading):
    if not isinstance(rows, list):
        return {}
    matches = [
        v for v in rows if isinstance(v, dict) and type(v.get("h")) is int and v["h"] == heading
    ]
    return matches[0] if len(matches) == 1 else {}


def countercheck(pp, rows, query):
    if not rows:
        return []
    payload = {
        "材料": list(pp.items()),
        "待核": {
            "开票信息表": [
                {
                    "h": r["h"],
                    "空段": r["blank"],
                    "已印": r["printed"],
                    "候选缺栏": r["need"],
                }
                for r in rows
            ]
        },
    }
    reply = [query(prompt, payload).get("rows", []) for prompt in (SCOPE, RECONSTRUCT)]
    for r in rows:
        v, w = [judgment_for(arr, r["h"]) for arr in reply]
        q = v.get("source")
        quote = v.get("reference")
        r["scope"] = v
        r["restore"] = w
        r["scope_supported"] = (
            type(q) is int
            and q in pp
            and isinstance(quote, str)
            and len(quote.strip()) >= 3
            and quote in pp[q]
            and bool(re.search("发票|开票|专票", quote))
        )
        r["accepted"] = (
            not r["limited"]
            and r["scope_supported"]
            and v.get("use") == "本表启用"
            and same(v.get("absent"), r["need"])
            and same(w.get("positions"), r["blank"])
            and same(w.get("fields"), r["need"])
        )
    return verify_effect(pp, rows, query)


CHANGE = re.compile(
    r"替代|取代|替换|代替|作废|停用|留档|存档|归档|不作依据|不适用|改为|另附|变更|修订|修改|废止|仅作|免票|以.{0,32}为准|无[须需]|停止使用|从.{0,15}系统.{0,12}调取|撤销|另行提供|不再|不必|停止开具|另行通知"
)

BILLING = re.compile(
    r"发票|开票|购票|专票|普通票|纸表|原表|本表|以上表|前表|上述表|资料表|前附.{0,8}表|购方.{0,12}资料"
)

EFFECT = """你负责核对合同及补充协议的效力。输入仅有一张购买方开票资料表的表头、启用它的约定，及完整后续段落及较早的变更线索。请按适用项目、角色、交易、时间与生效条件作判断：本单据交付时，经办人究竟还要不要以这张原表填全后的资料作为开票依据？当前表仅存档、已被另一附件或系统取代、已免票或只用名称税号，即判原详表失效。旧项目停用、仅收款账户注销、弃用替代方案、普通的发票开错重开责任，若没有改变当前表则继续使用。务必检查后文是否已经改换受票主体、改凭其他单据核算或另有有效资料，随后给出可定位的证据。若后续都是无关约定，则可引用原表或启用条文。输出 {"decision":"继续使用原详表|原详表已失效|无法判断","p":最能判明最终状态的原段号整数,"quote":"从该候选段内逐字引用一处完整含义证据"}。"""


def effective_changes(pp, r):
    # A later assignment or waiver can change the buyer without ever naming the invoice table.
    end = r["h"] + 1
    while end in pp and (not pp[end].strip() or field_names(pp[end])):
        end += 1
    return {
        p: s
        for p, s in pp.items()
        if s.strip() and (p >= end or (p < r["h"] and BILLING.search(s) and CHANGE.search(s)))
    }


def verify_effect(pp, rows, query):
    for r in rows:
        if not r["accepted"]:
            continue
        choices = effective_changes(pp, r)
        if not choices:
            continue
        h = r["h"]
        context = [
            (p, pp[p])
            for p in range(max(min(pp), h - 5), h + 1)
            if p in pp and (p == h or BILLING.search(pp[p]))
        ]
        decision = query(
            EFFECT,
            {"原表及条款": context, "需判断影响的合同段落": list(choices.items())},
        )
        evidence = {**dict(context), **choices}
        q = decision.get("p")
        quote = decision.get("quote")
        r["effect"] = decision
        r["accepted"] = (
            decision.get("decision") == "继续使用原详表"
            and type(q) is int
            and q in evidence
            and isinstance(quote, str)
            and len(quote.strip()) >= 4
            and quote in evidence[q]
        )
    return rows


def same(values, expected):
    return (
        isinstance(values, list)
        and len(values) == len(expected)
        and all(type(t) is type(expected[0]) for t in values)
        and set(values) == set(expected)
    )


def accepted(rows):
    return [r for r in rows if r.get("accepted")]


def repairs(rows, draft):
    return {
        r["blank"][0]: r["need"][0] + "：____"
        for r in accepted(rows)
        if len(r["blank"]) == 1 and not draft[r["blank"][0]].strip()
    }
