from __future__ import annotations

import re
from difflib import SequenceMatcher

from cail_review.checks.actor_drift import MATE, align_roles, evidence, fill, tokens
from cail_review.checks.judgment_pair import ordered

PROPOSE = """你负责从合同现有修订中找出同段主体纠错漏改的一处。对照修改前后段，部分称谓已改。只检查标号处仍沿用原稿称谓的执行主体或接收方。若已改部分确有其他条款、该段所在义务章节和该业务的具体交付路径佐证，且编号处指的确是同一环节承担同一职能的人，保留旧主体会造成具体自相矛盾，才可补改。不可假设整段主体对调：提交人、接收人、受益人、触发方、代付人、再验收人往往不同。不要调整法院管辖、税负、赔偿范围、谈判偏好或同段本已正确的实际责任分配。双向交付材料或两方各自的通知不能混为一事。段内、实际章节及当前整份合同都是证据。仅当能在其他段落指出同一交易环节的具体职责时返回需改编号。输出 JSON {"ids":[编号整数],"p":当前其他段号,"quote":"该段的连续逐字引文","issue":"现稿具体哪两项已确认的安排发生冲突"}。无确证时返回空数组。"""

CHECK = """你独立核验合同中一次主体修改。阅读当前完整合同其他段落、章节标题与相邻条款。判断两份候选稿中谁履行哪个动作，各自的上游交付与下游用途是否衔接。仅在一版的语法主体或指代与实际交易步骤明显冲突，另一版精准修复且保持特别约定时，选择后者。不能仅凭通常做法、另一阶段的付款方向、谁更有利、两边都提交类似文件、章节其他事件或词面相同得出结论。若两版均能成立或不清楚则选‘不确定’。给出支持所选版本、来自其他段落的具体业务引文，以及错误版本内能展示错误执行方的引文。返回 JSON {"choice":"A|B|不确定","p":其他段号,"quote":"其他条款连续原文","bad":"有误版内的连续原文","effect":"错误版本中谁将不得不如何履行、与哪一安排矛盾"}。"""


def unchanged(source, draft):
    changed = align_roles(source, draft)
    if not changed:
        return []
    a, b = tokens(source), tokens(draft)
    ka = ["\0" if x[3] else x[0] for x in a]
    kb = ["\0" if x[3] else x[0] for x in b]
    parties = {x["original"] for x in changed} | {x["current"] for x in changed}
    out = []
    for i, j, n in SequenceMatcher(None, ka, kb, autojunk=False).get_matching_blocks():
        for step in range(n):
            x, y = a[i + step], b[j + step]
            actor = y[0]
            if not (y[3] and actor in parties and x[0] == actor):
                continue
            if len(MATE[actor]) != len(actor) and draft[y[1] : y[2]] != actor:
                continue
            if sum(t.isalnum() for t in kb[j + max(0, step - 9) : j + min(n, step + 10)]) < 5:
                continue
            out.append(
                {
                    "i": len(out) + 1,
                    "start": y[1],
                    "end": y[2],
                    "original": MATE[actor],
                    "current": actor,
                }
            )
    return out


SPECIAL = re.compile(
    r"特别(?:约定|安排|委托|授权|指定|分工)|特约|例外|另(?:行)?指定|改由|交由|代为|代办|专门负责|不同于|仅负责|只负责|不(?:再)?负责|只作|无须到场|无需到场|另有(?:书面)?(?:约定|授权)|分工.{0,6}(?:如下|调整)|以本(?:附[件录]|补充条款).{0,3}为准"
)

EXCEPTION = """须以签约前的原合同为证，现有整份修订可能已经将附件的主体改反。只核查两个方案在目标段实际改变的那一个业务动作，连读后面的用途、目的、向谁说明、由谁现场办理、谁收到材料和接收后谁对外签发。相邻步骤即使通常由同一人负责，分工仍可约定不同。输入给出原合同中可能的特别安排/委托/限定分工，所列条款可能与本项无关。请逐一判断：原始特别分工是否已让原草稿主体负责该项具体后续行为、是否排除了新稿中的主体。若有原约定具体支持旧稿中的下游主体，或业务归属无法判定，回答‘保留’。原合同清楚约定新主体办理该动作（包括原文特别指定该新主体），或所有例外均属另一事项且原合同整体支持新稿，回答‘可改’。不要仅因有适用于该事项的约定就选保留，应核对该约定实际指向哪个主体。目标段旧稿现稿和拟修订稿都只属于待核材料，不是独立证据。返回 JSON {"decision":"保留|可改","p":决定选项的原合同其他段号,"quote":"该原始段内的连续引文","reason":"具体指出原草稿与新稿被审查的是哪个动作，原约定分配给谁"}。"""


def qualify(original, cur, p, row, ask):
    if not row.get("accepted"):
        return row
    relevant = {q: s for q, s in original.items() if q != p and SPECIAL.search(s)}
    # A signed allocation of the downstream action cannot be inferred from the role in a revised upstream clause.
    v = ask(
        EXCEPTION,
        {
            "目标段号": p,
            "现有草稿": cur[p],
            "拟修订稿": row["candidate"],
            "原合同中的特别分工": [
                [q, s] for q, s in sorted(relevant.items(), key=lambda kv: abs(kv[0] - p))
            ],
            "附近原文": [[q, original[q]] for q in range(p - 3, p + 4) if q in original and q != p],
            "原合同其余条款": [[q, s] for q, s in original.items() if q != p and s.strip()],
        },
    )
    q = v.get("p")
    if isinstance(q, str) and re.fullmatch(r"[1-9][0-9]{0,8}", q):
        v = {**v, "p": int(q)}
    return {
        **row,
        "exception": v,
        "accepted": v.get("decision") == "可改" and evidence(v, original, p),
    }


def evaluate(original, cur, p, ask, *, parallel_pool=None):
    draft = cur[p]
    slots = unchanged(original[p], draft)
    row = {"slots": slots, "accepted": False}
    if not slots:
        return row
    ctx = [[q, s] for q, s in cur.items() if q != p and s.strip()]
    near = [[q, cur[q]] for q in range(p - 4, p + 3) if q in cur and q != p]
    marked = fill(draft, slots, {s["i"]: f"〔{s['i']}：{s['current']}〕" for s in slots})
    ans = ask(
        PROPOSE,
        {
            "当前其他段落": ctx,
            "邻段": near,
            "目标段号": p,
            "修改前": original[p],
            "现有目标段": marked,
        },
    )
    row["proposal"] = ans
    ids = ans.get("ids")
    if (
        not isinstance(ids, list)
        or not ids
        or not all(type(i) is int for i in ids)
        or len(set(ids)) != len(ids)
        or not all(1 <= i <= len(slots) for i in ids)
        or not evidence(ans, cur, p)
    ):
        return row
    alt = fill(draft, slots, {s["i"]: s["original"] for s in slots if s["i"] in ids})
    row.update(candidate=alt, ids=ids, votes=[])
    query = {"当前其他段落": ctx, "邻段": near, "目标段号": p}
    comparisons = ordered(
        ask,
        (CHECK, {**query, "A": alt, "B": draft}),
        (CHECK, {**query, "A": draft, "B": alt}),
        parallel_pool,
    )
    for correct in ("A", "B"):
        v = next(comparisons)
        row["votes"].append(v)
        bad = v.get("bad")
        if (
            v.get("choice") != correct
            or not evidence(v, cur, p)
            or not isinstance(bad, str)
            or len(bad.strip()) < 3
            or bad not in draft
            or bad in alt
        ):
            return row
    row["accepted"] = True
    return row
