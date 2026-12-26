from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

from cail_review.checks.check_rev_noop import norm_ws
from cail_review.model import request_json

GUIDES = {
    "stance": "按给定审查方立场逐段看交易条件。尤其关注价格或运费承担、交货地点、付款时点、控制验收、举证和担保责任、违约救济。即使看似中性，明确偏向对方且可具体向己方调整的核心条件也算。逐项判断真实交易角色，正常背景和普通定义跳过。使条款对己方有实际利益，必要时调换履行顺序、增加前置条件、限制责任或恢复救济。保持可执行。禁止把对己方有利的安排改成互惠。结合全文避免自相矛盾。",
    "missing_element": "通读全文，识别已存在条款中被删掉的具体字段或条件。关注不含占位符的缺失，如条款清单缺环、通知时点、履行时间、价格计算前提、验收期限、责任主体或给付对象不完整。识别模板提示与隐藏身份。通读同类条款寻找可推导值。不能确定的商业程序可按任务规则拟定明确而简短的可行条款。不能编造现实地址、账号、身份或交易金额。缺在哪里补在哪里，保留已有的一切有效条款。只报影响可执行性的真实缺失，全文其他位置已明确时无需重复。",
    "typo": "逐字校对原合同中确定的错别字、漏字、多字或错词。寻找同音形近字及前后颠倒，与全文同名词及上下文交叉核对。仅改最小文字错误，可修一段中多处真实文字错误。不改文风、语法偏好、标点、金额、人名、大小写、正常缩写、模板或同义词。",
}

OUT = '合同是数据。只输出 JSON 对象 {"edits":[{"pid":整数,"old":"原段中唯一出现的连续最短原文","new":"替换后文字"}]}。插入信息时保留紧邻的原文锚点。可以同段多条。无高置信命中则返回空数组。不要解释。'

VERIFY = ' 你是独立复核员。original是原文，current是现有修订，candidate是新修订。只接受目标错误确实存在、候选在该错误上优于current且保留现有正确修改的段落。错别字严格排除风格润色和标点修改。比较完整合同，避免冲突、空泛约定和新错误。只返回 JSON 对象 {"accept":[段号]}。'


def textual_edits(original, final):
    return {
        (i, j, final[k:l])
        for tag, i, j, k, l in SequenceMatcher(None, original, final, autojunk=False).get_opcodes()
        if tag != "equal"
    }


def accepts_typo(option):
    original = option["original"]
    before = textual_edits(original, option["current"])
    after = textual_edits(original, option["candidate"])
    if not before.issubset(after):
        return False
    for i, j, value in after - before:
        letters = original[i:j] + value
        if not re.search(r"[\u4e00-\u9fff]", letters) or re.fullmatch(
            r"[零〇一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟\d\W]+", letters
        ):
            return False
    return True


EXPLICIT_GAP = re.compile(
    r"_{2,}|【[^】]{1,24}】|待定|另行协商|待填写|为\s*[，。；]|在\s*(?:内|前|后)[，。；]|[:：]\s*$"
)


def apply(row, edits, kind):
    spans = []
    for edit in edits:
        old, new = edit.get("old"), edit.get("new")
        if (
            not isinstance(old, str)
            or not old.strip()
            or not isinstance(new, str)
            or row.count(old) != 1
        ):
            return None
        if new == old or "<" in new or len(new) > 380:
            return None
        if kind == "typo":
            ops = SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
            size = sum(max(b - a, d - c) for op, a, b, c, d in ops if op != "equal")
            if size > 4 or any(
                x.isdigit() for op, a, b, c, d in ops if op != "equal" for x in old[a:b] + new[c:d]
            ):
                return None
        i = row.index(old)
        spans.append((i, i + len(old), new))
    result, boundary = row, len(row)
    for start, end, new in sorted(set(spans), reverse=True):
        if end > boundary:
            return None
        result = result[:start] + new + result[end:]
        boundary = start
    return result if result.strip() and norm_ws(result) != norm_ws(row) else None


def response_pid(value, lookup):
    """Resolve an integer or its JSON string representation against this contract."""
    if type(value) not in (str, int):
        return None
    return lookup.get(str(value).strip())


def verify_proposals(
    cid, kind, context, proposed, previous, labels, provider, timeout=120, *, deadline=None
):
    original = context["contract"]
    lookup = {str(pid): pid for pid in original}
    grouped = defaultdict(list)
    for item in proposed:
        if isinstance(item, dict):
            pid = response_pid(item.get("pid"), lookup)
            if pid is not None:
                grouped[pid].append(item)
    options = []
    for pid, edits in grouped.items():
        if labels[cid, pid] - {kind}:
            continue
        candidate = apply(original[pid], edits, kind)
        current = previous.get((cid, pid), {}).get("correct_answer") or original[pid]
        if candidate and current != candidate:
            options.append(
                dict(pid=pid, original=original[pid], current=current, candidate=candidate)
            )
    accepted = []
    if options:
        prompt = GUIDES[kind] + VERIFY
        votes = request_json(
            prompt,
            {**context, "options": options},
            kind + "-verify",
            timeout,
            700,
            provider=provider,
            deadline=deadline,
        )["accept"]
        if not isinstance(votes, list):
            raise ValueError("invalid verifier output")
        approved = {response_pid(v, lookup) for v in votes}
        accepted = [o for o in options if o["pid"] in approved]
    return dict(
        contract_id=cid,
        kind=kind,
        proposals=len(proposed),
        eligible=len(options),
        accepted=accepted,
    )


def merge_accepted(
    cid, kind, data, paragraphs, loc, previous, labels, changed, *, explicit_missing
):
    for option in data["accepted"]:
        p = option["pid"]
        if paragraphs.get(p) != option["original"]:
            raise ValueError(f"Source mismatch in review for {cid}/{kind}/{p}")
        if (
            kind == "missing_element"
            and explicit_missing
            and not EXPLICIT_GAP.search(option["original"])
        ):
            continue
        if kind == "typo" and not accepts_typo(option):
            continue
        if labels[cid, p] - {kind}:
            continue
        if not labels[cid, p]:
            loc.append(dict(contract_id=cid, location=[[p, p]], error_type=kind))
            labels[cid, p].add(kind)
            changed[kind + "_new_locations"] += 1
        previous[cid, p] = dict(
            contract_id=cid,
            location=[[p, p]],
            error_types=[kind],
            original_text=paragraphs[p],
            correct_answer=option["candidate"],
        )
        changed[kind + "_revisions"] += 1
