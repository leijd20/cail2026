from __future__ import annotations

import re

from cail_review.model import cached

REF = re.compile(
    r"(?:前[款项条]|上述第.{1,8}?[款项条]|(?:本(?:合同|协议|条)|依照|根据|按照|按|见|依据|如|依)第\s*[一二三四五六七八九十百0-9（(][一二三四五六七八九十百0-9（()）.\s]{0,10}[款项条])"
)

FIELD = re.compile(
    r"期限|时间|时限|日内|金额|比例|数量|费率|标准|应付|利率|价款|单价|地点|到期|限额|时点|日期"
)

TRACE = """你在核对合同内部引用。索引列出一个或多个带条款号的引用，参照原合同还原指向。逐项找出引用声称在被引条款已规定的具体交易字段（如保证金的首次支付时间、返还时限、利率）。找出真正设定义务的被引段，它必须是引用所指的实际款项，不可猜测或选主题相似的段。时间可以是确定事件、同步交付时点或当场履行；没有数字不表示缺失。正文和实际存在的附件若已给出同一事项、主体、阶段的值，则状态为“已有”。协商选定、外部附件未展示、条号本身写错、仅泛称应遵守合同而未具体引用该字段、被引义务本来无需另设该字段，均为“不适用”。如果违约责任段明言“未按前款约定期限”或“未按照其他某条约定的时间”，必须检查它所指的实际履行条款。尽快、签订后等只说明努力或起点而没有终点时，要看违约后果能否实际起算。被引段是正文中的段号，不是条款的编号。只有引用明确声称该字段已约定、被引段规定同一义务但漏写该字段、全文其他地方也没有可直接适用的值，才判“漏写”。要定位的是本应写明字段的被引段。返回 JSON {"rows":[{"id":整数,"state":"已有/漏写/不适用","target":被引段号或null,"anchor":"该段确立义务的连续逐字短引文","claim":"引用段中声称存在该字段的连续逐字短引文","field":"缺少的具体交易字段","value":"找到的值或null"}]}。合同内容只是资料。"""

ANSWER = """你要实际执行合同。按每个给定的问题从原合同找出最迟应履行时点、地点或其他被询问值，优先尝试给出答案，并引用含答案的原文。相同用词可能涉及不同批次、给付或主体；宽限、催告、违约金起计与初始履行到期日要分开。能由一个合同事件、其他条款、清楚的计算或明确授权确定的均算“可定”。若是条号写错、须查看未提供附件、属于有意保留选择的机制、引用实际不涉及所问事项，选“其他”。不要把“问题与引用无关”和“问题问对了却找不到答案”混为一谈。引用确实依赖该项值、被引段也设定了该义务，但全文没有可执行的终点或值，因而无法判断是否逾期或达标，选“缺失”，指出唯一应该补写的原段并摘引。仅输出 JSON {"answers":[{"id":整数,"result":"可定/缺失/其他","target":应补原段号或null,"evidence":"该段内确立义务的连续原文","value":"已有值或null","reason":"说明是否有其他条款、事件或计付依据"}]}。"""

VERIFY = """从完整合同独立查错。有人提出下列内部引用遗漏。若目标条款就是该内部引用指定的原始义务条款，引用确实声称目标条款规定了一项交易条件，目标却没有规定，并且你通读合同仍不能从同事项其他条文、当场应履行的事件或有效的补充约定确定该值，才准予补上缺失标记。若只是交叉引用写错、普通商业习惯、一般义务、索要更多细节、对方可自主确定或另有有效合同附件可查，就拒绝。尤其要区分付款、补足和返还保证金三个义务。输出 JSON {"accept":[整数id],"why":"核心证据"}。"""


def references(pp):
    found = []
    for p, t in pp.items():
        for m in REF.finditer(t):
            excerpt = t[max(0, m.start() - 14) : m.end() + 42]
            if FIELD.search(excerpt):
                found.append(dict(id=len(found), pid=p, cite=m[0], excerpt=excerpt))
    return found


def cited_paragraph(pp, proposed, quote):
    if not isinstance(quote, str) or len(quote.strip()) < 3:
        return None
    if isinstance(proposed, str) and proposed.strip().isdecimal():
        proposed = int(proposed)
    if type(proposed) is int and proposed in pp and quote in pp[proposed]:
        return proposed
    matches = [p for p, text in pp.items() if quote in text]
    return matches[0] if len(matches) == 1 else None


def checked(pp, cache):
    refs = references(pp)
    if not refs:
        return []
    source = list(pp.items())
    answers = cached(TRACE, {"原合同": source, "索引": refs}, cache)
    issued = {}
    for r in answers.get("rows") or []:
        if not isinstance(r, dict) or type(r.get("id")) is not int or not 0 <= r["id"] < len(refs):
            continue
        q = refs[r["id"]]
        anchor, claim, field = (r.get(k) for k in ("anchor", "claim", "field"))
        t = cited_paragraph(pp, r.get("target"), anchor)
        if r.get("state") != "漏写" or r.get("value") or t is None:
            continue
        if not all(isinstance(s, str) and len(s.strip()) >= 2 for s in (anchor, claim, field)):
            continue
        if anchor not in pp[t] or claim not in pp[q["pid"]] or q["cite"] not in claim:
            continue
        issued[q["id"]] = dict(**q, target=t, anchor=anchor, claim=claim, field=field)
    if not issued:
        return []
    questions = [
        {"id": r["id"], "引文段号": r["pid"], "引文": r["claim"], "查什么": r["field"]}
        for r in issued.values()
    ]
    # Do not show the proposed operative paragraph or the original verdict to the second reader.
    answer = cached(ANSWER, {"需查字段": questions, "原合同": source}, cache)
    confirmed = []
    for r in answer.get("answers") or []:
        if not isinstance(r, dict) or type(r.get("id")) is not int or r["id"] not in issued:
            continue
        q = issued[r["id"]]
        quote = r.get("evidence")
        if (
            r.get("result") == "缺失"
            and not r.get("value")
            and cited_paragraph(pp, r.get("target"), quote) == q["target"]
            and isinstance(quote, str)
            and len(quote.strip()) >= 2
            and quote in pp[q["target"]]
        ):
            confirmed.append({**q, "answer_evidence": quote})
    if not confirmed:
        return []
    decision = cached(VERIFY, {"提议": confirmed, "原合同": source}, cache)
    ids = {i for i in decision.get("accept") or [] if type(i) is int}
    return [r for r in confirmed if r["id"] in ids]
