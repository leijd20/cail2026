from __future__ import annotations

import re
from difflib import SequenceMatcher

PATTERNS = (
    (
        r"签(?P<bad>定)(?=(?:本|该|此|书面|正式|上述|以下|采购|租赁|补充|服务|交易|项目)*(?:合同|协议|订单|委托书))",
        "订",
        "execution",
    ),
    (r"(?P<bad>板)本", "版", "version"),
    (
        r"必(?P<bad>需)(?=经(?:过)?[^，。；;]{1,15}(?:同意|批准|许可|授权|确认|审核|核准|审查|签字))",
        "须",
        "modal",
    ),
    (
        r"必(?P<bad>需)(?=在[\d零一二三四五六七八九十百]{1,6}(?:个)?(?:工作日|小时|天|日|月)内)",
        "须",
        "modal",
    ),
    (
        r"(?P<bad>预)期(?=(?:交货|交付|支付|付款|归还|交还|提交|交租|缴纳))",
        "逾",
        "late",
    ),
    (
        r"(?P<bad>使)用(?=(?:中华人民共和国|中国)(?:有关|相关|现行)?(?:法律|民法典))",
        "适",
        "governing",
    ),
    (r"期(?P<bad>眼)(?=内|届满|自|开始|终止|结束|为|至|另行|规定|截止)", "限", "term"),
)

RULES = [(re.compile(pat), good, kind) for pat, good, kind in PATTERNS]

QUOTED = re.compile(r"《[^》]*》|“[^”]*”|「[^」]*」|『[^』]*』|【[^】]*】|\"[^\"\n]*\"")

SENT = re.compile(r"[^。；;!！?？\n]+")


def supported(s, m, kind):
    left = s[: m.start()]
    right = s[m.end() :]
    if kind == "version":
        if re.search(
            r"古籍|刻本|抄本|馆藏|影印|古书|古刻|拓本|雕版|文献编目|清刻|明刻|宋刻|原刻",
            s,
        ):
            return False
        return bool(
            re.search(
                r"(?:软件|文档|文件|译文|图纸|原文|最新|有效|电子|修订|更新|交付|提交|发布|设计稿|初稿|终稿)(?:的)?$",
                left,
            )
        )
    if kind == "modal":
        return not re.match(r"经(?:费|营|济|验|贸|办人)", right)
    if kind == "governing":
        return bool(
            re.search(r"本合同|本协议|争议|诉讼|争端|法院|仲裁|管辖|解释|纠纷", left)
        ) and bool(
            re.match(
                r"(?:中华人民共和国|中国)(?:有关|相关|现行)?(?:法律|民法典)(?:法规)?(?:[，、,]|$)",
                right,
            )
        )
    if kind == "late":
        return (
            not re.search(
                r"预计|预算|预估|预期值|预测|估计|预报|计划|预期(?:交货|交付|支付|付款)(?:日期|日|时间|目标|安排)|不产生违约|不是违约|不构成违约",
                s,
            )
            and bool(re.search(r"违约金|每逾期|迟延|解除(?:本)?合同|承担违约责任|赔偿损失", right))
            and bool(
                re.match(
                    r"(?:交货|交付|支付|付款|归还|交还|提交|交租|缴纳)[^，,]{0,22}(?:[，,]|$)",
                    right,
                )
            )
        )
    return True


def sites(s):
    out = {}
    quoted = [m.span() for m in QUOTED.finditer(s)]
    for sent in SENT.finditer(s):
        clause = sent[0]
        for pat, good, kind in RULES:
            for m in pat.finditer(clause):
                a = sent.start() + m.start("bad")
                if any(i <= a < j for i, j in quoted) or not supported(clause, m, kind):
                    continue
                out[a] = (good, kind)
    return out


def paragraph(src, draft):
    selected = sites(src)
    if not selected:
        return [], draft
    current = sites(draft)
    spans = SequenceMatcher(None, src, draft, autojunk=False).get_opcodes()
    chars = list(draft)
    edits = []
    for a, (good, kind) in sorted(selected.items()):
        for op, i, j, k, l in spans:
            if not i <= a < j:
                continue
            if op == "equal":
                t = k + a - i
                if current.get(t) != (good, kind):
                    break
                chars[t] = good
            elif op == "replace" and j - i == l - k == 1 and draft[k] == good:
                t = k
            else:
                break
            edits.append(
                {
                    "position": a,
                    "draft_position": t,
                    "old": src[a],
                    "new": good,
                    "kind": kind,
                    "already_fixed": draft[t] == good,
                }
            )
            break
    return edits, "".join(chars)


def plan(pp, cur, typo, other, policy):
    if policy not in {"all", "clean", "one_other"}:
        raise ValueError(policy)
    locations = set()
    wanted = {}
    evidence = {}
    for p, src in pp.items():
        ops, after = paragraph(src, cur[p])
        if not ops:
            continue
        pure = list(src)
        for r in ops:
            pure[r["position"]] = r["new"]
        subst = "".join(pure)
        # Count the other draft edits that a spelling label could expose to a scorer.
        clean = "".join(after.split())
        ref = "".join(subst.split())
        residual = sum(
            op != "equal"
            for op, *_ in SequenceMatcher(None, ref, clean, autojunk=False).get_opcodes()
        )
        add = policy == "all" or residual <= (1 if policy == "one_other" else 0)
        if p not in typo and add:
            locations.add(p)
        if after != cur[p] and (add or p in typo or p in other):
            wanted[p] = after
        evidence[p] = {
            "edits": ops,
            "other_edit_spans": residual,
            "added_location": p in locations,
            "changed_text": p in wanted,
        }
    return locations, wanted, evidence
