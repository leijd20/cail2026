from __future__ import annotations

import re
from difflib import SequenceMatcher

DIGITS = r"(?:[0-9０-９]+(?:[,，.．][0-9０-９]+)*|[〇零一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟萬億]+)"

DURATION = r"个?工作日|个?自然日|日历日|个?月|小时|分钟|天|日|年|周"

MONEY = r"[亿万千]?元(?:整)?|[%％‰]|成"

ATOM = re.compile(
    rf"(?P<fraction>(?:万分之|千分之|百分之){DIGITS})"
    rf"|(?P<measure>{DIGITS}\s*(?P<unit>{DURATION}|{MONEY}))"
)

UNITS_TIME = re.compile(DURATION)

QUANTIFIED = re.compile(DIGITS)

CORE = {
    "期限": re.compile(
        r"支付|结清|付清|归还|返还|退还|退款|退费|缴纳|交付|交货|提交|交还|验收|异议|响应|处理|送达|书面答复|完成|返修|修复|办理"
    ),
    "金额或计算": re.compile(
        r"违约金|赔偿金|滞纳金|补偿金|押金|保证金|租金|扣除|计取|价款|货款|服务费|报酬|收费|计费"
    ),
}


def tokenize(text):
    tokens, spans, fields = [], [], []
    offset = 0
    for match in ATOM.finditer(text):
        for i in range(offset, match.start()):
            if not text[i].isspace():
                tokens.append(text[i])
                spans.append((i, i + 1))
                fields.append(None)
        tokens.append(re.sub(r"\s+", "", match[0]).replace("％", "%"))
        spans.append(match.span())
        unit = match["unit"]
        fields.append("期限" if unit and UNITS_TIME.fullmatch(unit) else "金额或计算")
        offset = match.end()
    for i in range(offset, len(text)):
        if not text[i].isspace():
            tokens.append(text[i])
            spans.append((i, i + 1))
            fields.append(None)
    return tokens, spans, fields


def new_terms(original, draft, citation, field):
    """Identify complete atoms in the cited span without displacing an older quantity."""
    if field not in CORE or not citation:
        return []
    left, ls, lf = tokenize(original)
    right, rs, rf = tokenize(draft)
    sites = [m.span() for m in re.finditer(re.escape(citation), draft)]
    edits = []
    for op, a, b, u, v in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if op not in ("insert", "replace"):
            continue
        old = original[ls[a][0] : ls[b - 1][1]] if b > a else ""
        # Preserve anonymous account strings and amounts. Apparent inconsistencies
        # where one written number replaces another cannot prove a missing term.
        if any(lf[a:b]) or QUANTIFIED.search(old) or re.search(r"[０-９0-9]", old):
            continue
        for i in range(u, v):
            if rf[i] != field or not any(
                start <= rs[i][0] and rs[i][1] <= end for start, end in sites
            ):
                continue
            atom = draft[rs[i][0] : rs[i][1]]
            edits.append(
                {
                    "value": atom,
                    "source_replaced": old,
                    "new_span": list(rs[i]),
                    "source_at": ls[a][0] if a < len(ls) else len(original),
                }
            )
    return edits


def enforce(corpus, revision, row):
    p, anchor, citation, field = (row["proposal"][k] for k in ("p", "anchor", "added", "field"))
    verdict = row.get("decision", {})
    if not all(verdict.get(k) is True for k in ("同一缺项", "原约定不完整", "现稿实际补成")):
        return []
    if (
        verdict.get("反证状态") != "无有效旁证"
        or "同项依据段" not in verdict
        or verdict["同项依据段"] not in (None, p)
    ):
        return []
    if field not in CORE or not CORE[field].search(anchor + row["proposal"].get("duty", "")):
        return []
    return new_terms(corpus[p], revision, citation, field)
