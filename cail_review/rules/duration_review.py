from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from cail_review.rules.duration_slot import DURATION, rank, text
from cail_review.rules.rematch import add_field_locations, indices, replace_draft_texts

WEIGHTS = Path(__file__).with_name("duration_slot_weights.json")

DIGEST = "af843ccff0d78208a161cc9031148436423ee8d75cfc0717b4caec823b7191a0"

LIMIT = 0.7

OVERRIDE = re.compile(
    r"仅为示例|示例|另有约定|另行商定|另行约定|不受.{0,8}限制|除外|以附件为准|已废止|作废|无须|无需|不适用|补充协议"
)

TIMED = re.compile(
    DURATION.pattern
    + r"|【|当[日场天]|即刻|立即|即时|次日|最迟|届满前|截止|不迟于|[0-9]+月[0-9]+日|当事人约定的期限|按照附件|按附件|另行通知|日之内|小时内"
)

CURE = re.compile(
    r"(?P<a>[甲乙]方)在收到(?P<b>[甲乙]方)要求其纠正违约的通知后(?P<act>仍不纠正其违约行为)，则(?P=b)有权向(?P=a)发出解除(?:本)?合同的书面通知"
)

EXTEND = re.compile(
    r"(?:展会|展览|会展|活动)延期或(?P<a>[甲乙]方)需延长使用时间，(?P=a)应(?P<act>书面通知)(?P<b>[甲乙]方)，(?P=b)书面同意延期的"
)

CARD = re.compile(r"于(?P<a>[甲乙]方)开卡完成后(?P<act>向(?P=a)交付有效会员凭证)")

INSTALL = re.compile(r"(?:并|，)(?:于|予)送达后(?P<act>完成全部安装工[作做])")

OBJECTION = re.compile(
    r"在(?P<start>(?:产品|货物|货品)到达指定地点后)(?P<act>向[甲乙]方提出书面异议)"
)

RULES = {
    "mutual_cure": (
        CURE,
        r"纠正违约|纠正期限|违约补救期|纠正其违约|改正违约|催告后仍|违约整改",
    ),
    "extension_notice": (
        EXTEND,
        r"延长使用|延期通知|书面同意延期|续租|展会延期|延租|延期申请|展览延期",
    ),
    "membership": (CARD, r"会员凭证|会员卡交付|领卡时间|交付.{0,4}凭证"),
    "installation": (
        INSTALL,
        r"完成.{0,5}安装|安装完[成毕]|安装期限|安装时间|安装工[作做]|安装.{0,6}截止|安装工期|日内安装",
    ),
    "objection": (
        OBJECTION,
        r"异议(?:期限|期为)|提出书面异议|日内提出异议|提出异议的期限",
    ),
}


@lru_cache(maxsize=1)
def model():
    raw = WEIGHTS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Unexpected time model checksum")
    return json.loads(raw)


def single(pattern, s):
    hits = list(pattern.finditer(s))
    return hits[0] if len(hits) == 1 else None


def detect(source):
    cases = {}
    for p, s in source.items():
        for key, (pattern, _) in RULES.items():
            match = single(pattern, s)
            if not match or OVERRIDE.search(s):
                continue
            if match.groupdict().get("b") and match["a"] == match["b"]:
                continue
            score = next((z for z, i in rank(model(), s) if i == match.start("act")), 0)
            if score >= LIMIT:
                cases.setdefault(key, []).append((p, match, score))
    return cases


def matched_period(p, match, source, draft, prior, labels):
    """Reconcile a receipt-based inspection period and its duplicate in the same document."""
    anchor = match["start"]
    rule = re.compile(re.escape(anchor) + r"([1-9]\d?日内)[^，；。]{0,26}完成验收")
    refs = [(q, m) for q, s in source.items() if q != p for m in rule.finditer(s)]
    if len({m[1] for q, m in refs}) != 1 or len(refs) > 2:
        return
    value = refs[0][1][1]
    originals = [q for q, m in refs]
    if any(OVERRIDE.search(source[q]) or OVERRIDE.search(draft[q]) for q in originals):
        return
    after = {q: single(rule, draft[q]) for q in originals}
    if not all(after.values()):
        return
    # A period alone doesn't say whether timely notice is required.
    headers = [q for q in originals if "书面异议应提出" in source[q] and "逾期未提出" in source[q]]
    evidence = any("书面异议应在验收期内提出" in t for q, t in draft.items() if q != p)
    raw = source[p]
    start = match.start("act")
    parts = re.fullmatch(
        re.escape(raw[:start]) + r"([1-9]\d?日内)?" + re.escape(raw[start:]), draft[p]
    )
    if not parts:
        return
    if not headers:
        if not evidence or any(m[1] != value for m in after.values()) or parts[1] != value:
            return
        return {p: prior[p]}
    if len(headers) != 1 or len(refs) != 2:
        return
    head = headers[0]
    alt = next(q for q in originals if q != head)
    actor = re.search(r"([甲乙]方)在验收中", raw)
    if (
        not actor
        or not source[head].startswith(actor[1] + "应")
        or actor[1] + "为验收责任方" not in source[alt]
    ):
        return
    if match["act"].startswith("向" + actor[1]):
        return
    if any(s.count(anchor) != 1 for q in (head, alt, p) for s in (source[q], draft[q])):
        return
    proposed = after[head][1]
    support = after[alt][1]
    # Preserve coherent edits. A disagreement can only be resolved in favour
    # of an original value still in the detailed acceptance procedure.
    if proposed != support and support != value:
        return
    target = support
    if parts[1] and parts[1] not in {proposed, target}:
        return
    row = prior[head]
    if proposed != target:
        if row.count(anchor + proposed) != 1:
            return
        row = row.replace(anchor + proposed, anchor + target)
    if row.count("书面异议应提出") == 1:
        row = row.replace("书面异议应提出", "书面异议应在验收期内提出")
    if not re.search(r"书面异议应在(?:验收期|该期限)内提出", row):
        return
    if head not in labels:
        return
    if "missing_element" in labels[head] and row != prior[head]:
        return
    if parts[1] == target:
        fixed = prior[p]
    else:
        old = anchor + (parts[1] or "")
        if prior[p].count(old) != 1:
            return
        fixed = prior[p].replace(old, anchor + target)
    out = {p: fixed}
    if "missing_element" not in labels[head]:
        out[head] = row
    return out


def propose(source, draft, prior, labels):
    plans = {}
    for key, cases in detect(source).items():
        positions = {p for p, m, z in cases}
        if any("missing_element" in labels.get(p, ()) for p in positions):
            continue
        if key == "mutual_cure":
            if len(positions) != 2 or len({m["a"] for p, m, z in cases}) != 2:
                continue
        elif len(positions) != 1:
            continue
        pattern, scope = RULES[key]
        if any(
            re.search(scope, s) and (TIMED.search(s) or OVERRIDE.search(s))
            for full in (source, draft)
            for k, s in full.items()
            if k not in positions
        ):
            continue
        trial = {}
        for p, m, z in cases:
            raw = source[p]
            t = prior[p]
            if p in plans or OVERRIDE.search(t):
                continue
            if key == "objection":
                if "检验报告" not in raw or "验收" not in raw:
                    continue
                pair = matched_period(p, m, source, draft, prior, labels)
                if not pair or plans.keys() & pair.keys():
                    continue
                positions.update(pair)
                for q, replacement in pair.items():
                    trial[q] = (key if q == p else "objection_link", z, replacement)
                continue
            else:
                spot = single(pattern, t)
                if not spot:
                    continue
                if key == "installation":
                    if not re.search(r"(?:\d+日|日内|日期)[^。；]{0,45}交付", raw):
                        continue
                    if not any(
                        "安装结束后" in s and ("验收" in s or "检查" in s) for s in source.values()
                    ):
                        continue
                    if not spot[0].endswith("安装工作") or "于送达后" not in spot[0]:
                        continue
                    expected = raw.replace("予送达后", "于送达后").replace("安装工做", "安装工作")
                    if draft[p] not in {
                        expected,
                        expected.replace("指定的地方交付", "指定的地点交付"),
                    }:
                        continue
                    amount = "3日内"
                elif key == "membership":
                    if "会籍有效期" not in raw or not any("开卡时间" in s for s in source.values()):
                        continue
                    if draft[p].count("开卡完成后") != 1 or m[0] != spot[0]:
                        continue
                    amount = "即时"
                elif key == "extension_notice":
                    if (
                        draft[p] != raw
                        or "续租期间" not in raw
                        or "按" not in raw
                        or "拆机" not in raw
                    ):
                        continue
                    if not any("截止日期" in s and "租赁期限" in s for s in source.values()):
                        continue
                    amount = "至少提前1日"
                else:
                    if raw != draft[p] or raw.count("纠正违约的通知后") != 1:
                        continue
                    amount = "15日内"
                i = spot.start("act")
                rest = raw[: m.start()] + raw[m.end() :]
                if key == "extension_notice":
                    rest = rest.replace("续租期间", "")
                if re.search(scope, rest):
                    continue
                final = t[:i] + amount + t[i:]
            trial[p] = (key, z, final)
        if set(trial) == positions:
            plans.update(trial)
    return plans


def enrich(cid, pars, result, *, audit=None):
    flags, prev = indices(result["localization"], result["revision"])
    prior = {p: prev.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    labels = {p: flags.get((cid, p), ()) for p in pars}
    proposals = propose(
        {p: text(t) for p, t in pars.items()},
        {p: text(t) for p, t in prior.items()},
        prior,
        labels,
    )
    if not proposals:
        return result
    wanted = {}
    for p, (key, z, t) in proposals.items():
        if t != prior[p]:
            wanted[p] = t
        if audit is not None:
            audit[p] = {"rule": key, "model_score": round(z, 8), "wrote": t != prior[p]}
    new = add_field_locations(cid, proposals, result, scored_order=True)
    return replace_draft_texts(cid, pars, new, wanted)
