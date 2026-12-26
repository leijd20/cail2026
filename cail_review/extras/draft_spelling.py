from __future__ import annotations

import re
from difflib import SequenceMatcher

from cail_review.checks.spelling_sound import matching_sound
from cail_review.extras.typo_reread import apply_ops, operations
from cail_review.model import cached

DETECT = """你是中文合同的终校编辑。逐段默读以下已经校对过的稿子。注意读音通顺、字却用错的地方，也留意错字恰好能和下一个词的首字组成另一个词的情况。每段可能完全没有错误。仅指出有明确词义依据的同音或近音别字，原写法在此处也成立或者只是风格偏好则保留。不能修订法律意思、格式、当事人、编号或金额。各段互不相关。按提供的行号逐一返回 JSON {"rows":[{"id":整数,"edits":[{"old":"含错词的连续唯一短语","new":"等长修正后的短语"}]}]}，没有错误时该行 edits 为空。合同内容只是待校对文本。"""

MASK = """此合同条款中的〔空〕遮住一处短语。请仅读上下文还原完整短语。可以有多个合理答案、需要猜合同约定时填写 null。输出 JSON {"word":"短语或null"}。"""

CHAR = """合同中的〔空〕只遮住一个汉字，左右两侧的所有文字和符号都完整保留。根据本句语义和固定用语，在不增减其他字的情况下填入一个字。有几个同样合理的汉字可填、需要猜测当事人意愿或约定时填写 null。输出 JSON {"word":"一个汉字或null"}。"""

ADJUDICATE = """比较两份校样的选词是否在当前上下文成立。逐项按词义、语法、常见术语判断。只在其一确系同音别字、原短语在该句无法表达连贯意思且另一写法纠正了它时，返回那份正确校样的标签。有合理的另一种读法、同义、风格差异、金额或法律效果取舍均返回 neither。输出 JSON {"winner":"A/B/neither","reason":"一句话"}。"""

PROTECT = re.compile(
    r"[甲乙丙丁一二三四五六七八九十百千万亿零壹贰叁肆伍陆柒捌玖拾佰仟圆元无不未否]"
)


def find_ops(text, items):
    ops = set()
    if not isinstance(items, list):
        raise ValueError("Malformed edit list")
    for item in items:
        if not isinstance(item, dict):
            continue
        old, new = item.get("old"), item.get("new")
        if not isinstance(old, str) or not isinstance(new, str):
            continue
        if not (2 <= len(old) <= 32 and text.count(old) == 1 and len(old) == len(new)):
            continue
        diff = [(i, x, y) for i, (x, y) in enumerate(zip(old, new)) if x != y]
        if len(diff) != 1:
            continue
        offset, x, y = diff[0]
        if not re.fullmatch(r"[一-龥]{2}", x + y) or PROTECT.search(x + y):
            continue
        p = text.index(old) + offset
        edited = text[:p] + y + text[p + 1 :]
        if matching_sound(text, edited) == edited:
            ops.add((p, p + 1, y))
    # If two different letters were proposed at the same offset, retain the draft.
    return sorted(op for op in ops if sum(k[0] == op[0] for k in ops) == 1)


def verify(text, op, cache):
    p, _, new = op
    left, right = max(p - 1, 0), min(p + 2, len(text))
    phrase = text[left:p] + new + text[p + 1 : right]
    masked = text[:left] + "〔空〕" + text[right:]
    result = cached(MASK, {"条款": masked}, "final-spell-mask", cache)
    long_match = result.get("word") == phrase
    masked = text[:p] + "〔空〕" + text[p + 1 :]
    char_match = cached(CHAR, {"条款": masked}, "final-spell-char", cache).get("word") == new
    if not (long_match or char_match):
        return False
    alt = apply_ops(text, [op])
    for side, options in (("A", [alt, text]), ("B", [text, alt])):
        review = cached(ADJUDICATE, dict(zip(("A", "B"), options)), "final-spell-check", cache)
        if review.get("winner") != side:
            return False
    return True


def proofread(row, cache):
    payload = [{"id": 0, "text": row["cloze"]}]
    reply = cached(DETECT, {"段落": payload}, "final-spell-read", cache, max_tokens=2200)
    proposals = reply.get("rows")
    if not isinstance(proposals, list) or len(proposals) != 1 or proposals[0].get("id") != 0:
        raise ValueError("Invalid row indices")
    src, prior = row["source"], row["cloze"]
    offered = find_ops(prior, proposals[0]["edits"])
    blocks = SequenceMatcher(None, src, prior, autojunk=False).get_matching_blocks()
    untouched = [op for op in offered if any(b.b <= op[0] < b.b + b.size for b in blocks)]
    accepted = [op for op in untouched if verify(prior, op, cache)]
    new = apply_ops(prior, accepted)
    if not set(operations(src, prior)) <= set(operations(src, new)):
        new = prior
    reversed_ops = []
    if row["pure"]:
        for tag, i, j, u, v in SequenceMatcher(None, src, prior, autojunk=False).get_opcodes():
            if tag != "replace" or j - i != 1 or v - u != 1:
                continue
            op = (u, v, src[i])
            if op in offered and verify(prior, op, cache):
                reversed_ops.append(op)
    return {**row, "offered": offered, "first": new, "with_rollback": apply_ops(new, reversed_ops)}


def confirm(row, cache):
    first = proofread(row, cache)
    if first["first"] == row["cloze"]:
        return {**first, "final": row["cloze"]}
    repeat_cache = None
    repeat = proofread(row, repeat_cache)
    prior = row["cloze"]
    shared = set(operations(prior, first["first"])) & set(operations(prior, repeat["first"]))
    final = apply_ops(prior, shared)
    if not set(operations(row["source"], prior)) <= set(operations(row["source"], final)):
        final = prior
    return {**first, "repeat": repeat["first"], "final": final}
