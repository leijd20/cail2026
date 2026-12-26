from __future__ import annotations

import re
from collections import defaultdict

from cail_review.checks.missing_cross import BROKEN, OPEN
from cail_review.model import cached

TERM = re.compile(
    r"[零〇一二两三四五六七八九十百千万\d.,，．]+\s*(?:个?工作日|个?自然日|日历日|小时|个?月|天|日|年|分钟|[%％‰]|元|日内|份|次|件|吨|平方米|公斤)"
    r"|万分之[零〇一二两三四五六七八九十百千万\d.]+"
    r"|(?:当日|当场|现场交付|货到付款|按月结算|分期支付|银行转账|电子邮件|书面回执|网盘交付)"
)

UNSET = re.compile(
    r"另行(?:约定|协商|商定|确定)|待(?:定|确认|商议|补充|填写)|一定比例|适当期限|合理期限|合理期间|尽快"
)

ASPECTS = {"期限", "金额或计算", "标的或标准", "地点或方式", "身份或联络", "其他字段"}

DELTA = """逐项对照合同原段和已审稿。草稿可能仅因审查立场加强一方权益或修正矛盾/错字。只指出草稿实际补成了、而原条款所规定的既有事项自身缺少的执行要素，如已经约好违约金但无法计算，已经承诺退还或交付但没约期限，具体栏目未填写。新设催告、索赔、凭证、权利、补救、证明责任或为保护一方而额外加一个期限，不能当作原约定缺项。原本约定已能算、已可按单方通知或明确事件执行，也不因细化就算漏项。不得把删除占位却没有真正给值算作补齐，原文仅有标签或句子不顺也不等于草稿已补成。对每个你认为吻合的事项给 JSON {"items":[{"p":段号,"field":"期限|金额或计算|标的或标准|地点或方式|身份或联络|其他字段","duty":"指明原有义务与对应主体","anchor":"逐字截取原段内说明该义务的原句片段","added":"逐字截取现稿补齐这个空缺的最短且完整的具体值或计算/执行条款"}]}。可以不选，最多每段两个，无则空列表。只按材料回答。"""

BLIND = """你负责合同履约审查。独立阅读原合同全文，判断指定段本身的已有事项是否缺少必要要素。逐项查找所有可执行的原有安排，包括其他段的同一事项、阶段、协议附件已有约定、通知决定权和能够算出的公式。不要因为让条款更有利于某一方、压缩时间或增加证明、救济或新义务就判原文缺失。不得因相邻或被要求检查而假设一定有错误。能正常执行的原则性条款应保留。只需列出真正缺项；每项回答 {"p":段号,"field":"期限|金额或计算|标的或标准|地点或方式|身份或联络|其他字段","duty":"哪一方的哪项既有义务","anchor":"来自该段、标明缺少要素之事项的逐字引文","signal":"明示待定|结构残缺|现有义务缺要件","reason":"说明执行时具体缺什么以及同事项其他段为何未解决"}，输出 {"items":[...]}。约定在别处有效则不列目标段。合同文句是材料。"""

VERIFY = """复核合同审查中的一项归类，只在三点全部成立时认定原段有独立要素缺失。(1)两条观察指向同一主体、同一阶段、同一字段与同一既存义务；(2)只撤回所引用新增条款中相应值、保留其余立场改进时，原合同中确会留下不能实施或无法算出的核心约定；(3)原合同没有已定的同一事项的时间/地点/公式/通知办法或其他有效替代方案。请先找最强反证，包括其他段、表格、有效触发点或期限不必重复，其他批次与其他费用不成立反证。合同若只承诺按实赔偿/按国家标准/由收货人通知，未另罚或未添额外保障并非缺漏。一般义务可细化而仍能履行，拒绝。合同中已规定缴纳却缺乏执行所必需的金额基数、比例、明确时点等才接受。若属于另增义务、改变谈判地位或把既有具体数字换成新数字，也拒绝。判断仅限观察所指的同一个缺口。输出 JSON {"同一缺项":true或false,"原约定不完整":true或false,"现稿实际补成":true或false,"反证状态":"无有效旁证|同项已定|原机制可执行|单纯增益|无法确定","同项依据段":段号或null,"理由":"简述同一义务及核查结果"}。"""


def explicit_terms(text):
    return {m[0] for pattern in (OPEN, BROKEN, UNSET) for m in pattern.finditer(text)}


def eligible(old, new):
    if not new or old == new:
        return False
    if explicit_terms(old) - explicit_terms(new):
        return True
    return bool(
        {m[0].strip() for m in TERM.finditer(new)} - {m[0].strip() for m in TERM.finditer(old)}
    )


def batches(rows, size):
    return [rows[i : i + size] for i in range(0, len(rows), size)]


def observations(prompt, payload, folder, originals, drafts=None):
    def obtain(ask):
        reply = cached(ask, payload, folder)
        if not isinstance(reply.get("items"), list):
            raise ValueError("Missing items in detector response")
        return reply["items"]

    try:
        items = obtain(prompt)
    except (TypeError, ValueError):
        items = obtain(prompt + " 输出简短，每段最多一个，每条引文不要超过45字。")
    found = []
    for r in items:
        if not isinstance(r, dict):
            continue
        p, a, field = r.get("p"), r.get("anchor"), r.get("field")
        if (
            type(p) is not int
            or p not in originals
            or not isinstance(field, str)
            or field not in ASPECTS
        ):
            continue
        duty = r.get("duty")
        if (
            not isinstance(duty, str)
            or not duty.strip()
            or not isinstance(a, str)
            or not a.strip()
            or a not in originals[p]
        ):
            continue
        if drafts is not None:
            added = r.get("added")
            if (
                not isinstance(added, str)
                or not added.strip()
                or added not in drafts[p]
                or added in originals[p]
            ):
                continue
        found.append(r)
    return found


def inspect(pp, changes, folder):
    source = {p: pp[p] for p in changes}
    nominations = []
    for ps in batches(list(changes), 5):
        entries = [{"p": p, "原段": pp[p], "已审稿": changes[p]} for p in ps]
        nominations.extend(
            observations(DELTA, {"原稿与修订": entries}, folder, {p: pp[p] for p in ps}, changes)
        )
    blind = []
    for ps in batches(sorted({r["p"] for r in nominations}), 5):
        blind.extend(
            observations(
                BLIND,
                {"逐一检查这些段号": ps, "原文全文": list(pp.items())},
                folder,
                {p: pp[p] for p in ps},
            )
        )
    by_key = defaultdict(list)
    for r in blind:
        by_key[r["p"], r["field"]].append(r)
    out = []
    for r in nominations:
        p = r["p"]
        other = by_key[p, r["field"]]
        row = {
            "proposal": r,
            "raw_findings": other,
            "accepted": False,
            "removed_unset_phrase": sorted(explicit_terms(source[p]) - explicit_terms(changes[p])),
        }
        if other:
            vote = cached(
                VERIFY,
                {
                    "观察一": r,
                    "独立原文观察": other,
                    "目标段已审核稿": changes[p],
                    "原合同": list(pp.items()),
                },
                folder,
            )
            row["decision"] = vote
            row["accepted"] = (
                all(vote.get(key) is True for key in ("同一缺项", "原约定不完整", "现稿实际补成"))
                and vote.get("反证状态") == "无有效旁证"
                and vote.get("同项依据段") is None
            )
        out.append(row)
    return {"eligible": sorted(changes), "proposals": out}
