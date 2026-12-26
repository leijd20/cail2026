from __future__ import annotations

import re
from collections import defaultdict

from cail_review.extras.party_ledger import extract as original_fields
from cail_review.extras.party_ledger import ranges, tight
from cail_review.extras.party_ledger_repair import match_fields
from cail_review.model import cached

FIELD = re.compile(
    r"代表|负责[人签]|代理人|经办|联系|电话|手机|微信|邮箱|邮[编码]|地址|开户|账[户号]|帐[户号]|户\s*名|户\s*号|信用代码|税号|收款|签[字章名]"
)

KINDS = {
    "代表人",
    "委托代理人",
    "经办人",
    "联系人",
    "电话",
    "邮箱",
    "地址",
    "邮编",
    "开户行",
    "账号",
    "账户户名",
    "登记代码",
}

SKIP = re.compile(r"待[填写定补]|另行|协商|^无$|\[|【|_{2,}|＿|\n")

EXTRACT = """比较每个原段及其现行修订。找出已被替换的具体资料字段。原段和修订中必须都有该同一个字段的具体值，且值不同。字段限定为“代表人、委托代理人、经办人、联系人、电话、邮箱、地址、邮编、开户行、账号、账户户名、登记代码”。区分代表与联系人、代理人。只在原文和现稿都能逐字引用时登记。不要把订约公司名称当作代表姓名或户名；户名须是明确的账户名称。跳过增补空栏、修正标点、一般条款改写，以及原为占位符或限于签章主体名称的改动。不要判断修改是否正确。输出 JSON {"rows":[[段号,"字段","原来的完整值","现在的完整值"], ...]}。"""

SUPPORT = """你在检查合同审查过程中是否误改了具体资料。inputs 给出一份原始合同全文和一个具名字段被替换的记录。只判定原始合同另有哪条独立约定决定本项处置。选择“保留原值”只在这些情形：其一，原值与同角色、同事项的其他原文明示记录协调，改入值属于他方/其他用途，或改入值反而制造确定的冲突；其二，原文已明确授权第三方、开票与收款区分、不同标段/款项、历史资料与现行资料区分等，导致修改错误地合并两个可共存的字段。须给出不同段的原文证据。现行资料若本就是正确的改错、原合同两边矛盾且允许选择任一、只是可能同人、或者没有确定依据，请选“保持现稿”或“不确定”。明确考察当事人实体、角色、代表与代理、签字权限、补充协议和生效范围。返回 JSON {"处理":"保留原值|保持现稿|不确定","依据类型":"同一字段独立复述|明确分工或授权|无","证据段":整数,"引文":"决定性的逐字连续原文","理由":"原值和改入值分别指什么及其归属"}。"""

BALLOT = """这是同一份原始合同的两种最终修订方案，除指定字段外二者均采用给出的现行合同全文。请根据原合同明确有效的事实和约束，独立检查字段所属当事人、现行职务、合法代理和不同收款用途。选择唯一能维持已确认关系且另一种确有错误的版本，两种均可成立、有优先条款不清或仅凭常识就选“均可或不明”。不能因为与目标段原始写法相同就判胜，必须核对独立的其他段落；已被修订的其他身份字段也需一并考虑。只核查本字段。返回 JSON {"唯一可行":"A|B|均可或不明","证据段":整数,"理由":"指出另一方案违反的具体约定或制造的冲突"}。"""


def valid_value(kind, s):
    if not isinstance(s, str) or SKIP.search(s) or not 2 <= len(tight(s)) <= 70:
        return False
    if kind in {"代表人", "委托代理人", "经办人", "联系人"}:
        return bool(re.fullmatch(r"[\u3400-\u9fffA-Za-z·]{2,12}", tight(s)))
    if kind in {"账号", "电话", "邮编"}:
        return bool(re.fullmatch(r"[+0-9()（）\-\s]{5,37}", s))
    if kind == "邮箱":
        return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", s))
    return bool(re.search(r"[\u3400-\u9fffA-Z0-9]", s))


PERSON_LABEL = re.compile(
    r"(法定代表人(?:或其?委托代理人|或授权代表)?|公司代表人|法人代表|授权代表|委托代理人|经办人|联系人|代表人)(?:[（(](?:签字|签章|签名|盖章|签字/盖章)[）)])?[：:\s*]+([\u3400-\u9fff·]{2,6})(?=\s|[|；;，,。<>（(]|$)"
)

FUNCTIONAL_SCOPE = {
    "账号": r"开票|发票|代收|代付|授权|融资|专户|标段|保证金|停用|退款|原账户",
    "账户户名": r"代收|代付|转委托|委托|授权|融资|专户|历史|更名|开票|发票",
    "开户行": r"融资|专户|停用|开票|发票|代收|退款",
    "地址": r"交付地点|交货地点|交货地址|收货地址|送达地址|司法文书|安装地点|施工地点|注册地址",
    "电话": r"送达|售后|接收|技术支持|热线",
    "邮箱": r"送达|开票|售后|收件|技术支持|投标",
}

PERSON_SCOPE = r"授权|委托|代理|司法|送达|售后|现场接收|项目经理|亲自签署"


def person_slots(raw, current):
    left = list(PERSON_LABEL.finditer(raw))
    right = list(PERSON_LABEL.finditer(current))
    if not left or len(left) != len(right):
        return []

    def skeleton(t, matches):
        for m in reversed(matches):
            a, b = m.span(2)
            t = t[:a] + "<姓名>" + t[b:]
        return tight(t)

    if skeleton(raw, left) != skeleton(current, right):
        return []
    rows = []
    for a, b in zip(left, right):
        if a[2] == b[2] or a[1] != b[1] or a[2] in {"法定代表人", "联系人"}:
            continue
        kind = next((v for v in ("联系人", "经办人", "委托代理人") if a[1] == v), "代表人")
        rows.append(
            {
                "kind": kind,
                "old": a[2],
                "new": b[2],
                "start": b.start(2),
                "end": b.end(2),
            }
        )
    return rows


def extract(pp, draft, cache):
    work = [p for p, t in pp.items() if draft[p] != t and FIELD.search(t)]
    result = {}

    def batch(part):
        inp = {"目标": [[p, pp[p], draft[p]] for p in part]}
        try:
            rows = cached(EXTRACT, inp, cache)["rows"]
            if not isinstance(rows, list):
                raise TypeError("rows is not a list")
        except (TypeError, KeyError, ValueError):
            if len(part) == 1:
                raise
            n = len(part) // 2
            return batch(part[:n]) + batch(part[n:])
        return rows

    for p in work:
        for r in person_slots(pp[p], draft[p]):
            result[p, r["start"], r["end"]] = {"pid": p, **r}
    for i in range(0, len(work), 7):
        part = work[i : i + 7]
        for row in batch(part):
            if not isinstance(row, list) or len(row) != 4:
                continue
            p, kind, old, new = row
            if (
                type(p) is not int
                or p not in part
                or not isinstance(kind, str)
                or kind not in KINDS
            ):
                continue
            if not all(valid_value(kind, s) for s in (old, new)) or tight(old) == tight(new):
                continue
            found = ranges(pp[p], old)
            if len(found) != 1:
                continue
            values = {tight(old), tight(new)}
            slot = (match_fields(pp[p], draft[p], values) or {}).get(found[0])
            if slot is None or slot[2] != tight(new):
                continue
            a, b, _ = slot
            result[p, a, b] = {
                "pid": p,
                "kind": kind,
                "old": pp[p][slice(*found[0])],
                "new": draft[p][a:b],
                "start": a,
                "end": b,
            }
    return list(result.values())


LOOKUP = """你正在核对带标签的合同版式。合同中的【本次核对的值】是唯一目标，其他遮住的值不提供线索。先读这格前后的主体栏和同一横排的列顺序，再在其余未遮住的独立段落查找该主体在本事项中的具体值，新的有效授权、分工、款项归属和签章人的实际授权均须保留。第一个值不一定是甲方，取决于列头或签署块。不要用同一行或另一方来填；手机号、账户、邮箱必须逐字相符，不能计算。若能从其他段的已知事实唯一确定，输出 {"状态":"可确定","值":"逐字原文","证据段":整数,"引文":"含值的连续原句","角色":"说明字段所属当事人及列位置"}；无合适出处或多解时用“未确定”，值及引文留空。"""


def lookup(body, rows, focus, cache, current):
    masked = dict(body)
    blocks = defaultdict(list)
    for r in rows:
        p = r["pid"]
        if current:
            a, b = r["start"], r["end"]
            if masked[p][a:b] != r["new"]:
                return None
        else:
            ps = ranges(body[p], r["old"])
            if len(ps) != 1:
                return None
            a, b = ps[0]
        blocks[p].append((a, b, r is focus))
    for p, items in blocks.items():
        last = len(body[p])
        for a, b, target in sorted(items, reverse=True):
            if b > last:
                return None
            masked[p] = (
                masked[p][:a] + ("【本次核对的值】" if target else "【其他已遮栏】") + masked[p][b:]
            )
            last = a
    p = focus["pid"]
    v = cached(
        LOOKUP,
        {"全文": list(masked.items()), "目标段": p, "待查字段": focus["kind"]},
        cache,
    )
    q, quote, val = v.get("证据段"), v.get("引文"), v.get("值")
    if (
        v.get("状态") == "可确定"
        and type(q) is int
        and q in body
        and q != p
        and isinstance(quote, str)
        and isinstance(val, str)
        and valid_value(focus["kind"], val)
        and quote in masked[q]
        and tight(val) in tight(quote)
    ):
        return {"value": tight(val), "pid": q, "quote": quote}
    return None


def paired(rows, choices):
    def key(r):
        return r["kind"], tight(r["old"]), tight(r["new"])

    all_keys = {key(r) for r in rows}
    keep_keys = {key(r) for r in choices}
    return [
        r
        for r in choices
        if (r["kind"], tight(r["new"]), tight(r["old"])) not in (all_keys - keep_keys)
    ]


def supported(pp, row, cache):
    inp = {
        "原始合同": list(pp.items()),
        "被审查字段": {k: row[k] for k in ("pid", "kind", "old", "new")},
    }
    v = cached(SUPPORT, inp, cache)
    p, q = v.get("证据段"), v.get("引文")
    valid = (
        v.get("处理") == "保留原值"
        and type(p) is int
        and p in pp
        and p != row["pid"]
        and isinstance(q, str)
        and len(q.strip()) >= 5
        and q in pp[p]
    )
    if v.get("依据类型") == "同一字段独立复述":
        valid = valid and tight(row["old"]) in tight(q)
    elif v.get("依据类型") == "明确分工或授权":
        pattern = FUNCTIONAL_SCOPE.get(row["kind"], PERSON_SCOPE)
        valid = valid and re.search(pattern, q) is not None
    else:
        valid = False
    return bool(valid), v


def adjudicate(pp, row, candidates, cache):
    p = row["pid"]
    # The current and proposed alternatives see the other proposed corrections on this
    # paragraph and contract. This avoids rejecting a legitimate reciprocal repair.
    common = candidates.copy()
    target = candidates[p]
    binding = match_fields(pp[p], target, {tight(row["new"]), tight(row["old"])})
    spans = ranges(pp[p], row["old"])
    if len(spans) != 1 or not binding or spans[0] not in binding:
        return False, []
    a, b, v = binding[spans[0]]
    if v != tight(row["old"]):
        return False, []
    alt = target[:a] + row["new"] + target[b:]
    common[p] = "【见待选两份段落】"
    votes = []
    for desired, first, second in (("A", target, alt), ("B", alt, target)):
        payload = {
            "原始合同": list(pp.items()),
            "其他现行条款": list(common.items()),
            "目标字段": row["kind"],
            "目标段号": p,
            "方案": {"A": first, "B": second},
        }
        v = cached(BALLOT, payload, cache)
        votes.append(v)
        if (
            v.get("唯一可行") != desired
            or type(v.get("证据段")) is not int
            or v["证据段"] not in pp
            or v["证据段"] == p
        ):
            return False, votes
    return True, votes


def apply_rows(draft, rows):
    final = dict(draft)
    touched = defaultdict(list)
    for r in rows:
        touched[r["pid"]].append(r)
    for p, rs in touched.items():
        last = len(draft[p])
        for r in sorted(rs, key=lambda r: r["start"], reverse=True):
            a, b = r["start"], r["end"]
            if b > last or draft[p][a:b] != r["new"]:
                raise ValueError("Overlapping or stale field edit")
            final[p] = final[p][:a] + r["old"] + final[p][b:]
            last = a
    return final


MANDATE = re.compile(r"委托.{1,32}代[收付]|授权.{1,32}(?:签署|收款|收取)|融资回款专户")

PAIR_BALLOT = """原合同明确约定的授权范围、款项归属和生效条件必须得到遵守。你有两套拟定的完整方案；未列为候选的段落相同。逐套检查原合同已生效的第三方代收、委托签署或融资专户安排，以及其他全部有效约定，拒绝任何擅自取消授权、改变履约事项或恢复无关错误的方案。只有一种在同一组指定段落内完整保留有效意思、且另一种明显违反它时，返回 JSON {"唯一可行":"A|B","独立依据段":整数,"理由":"写明授权人、受托人、适用事项及该修订保留的原始有效依据"}；否则返回均可或不明。"""


def companion(row, pp, draft, tags):
    # A draft can remove both the delegated payee and the operative authorization.
    # Restore a short, single-purpose witness only when a complete paired comparison
    # also confirms that restoring it does not reverse another genuine correction.
    proof = row["support"]
    q = proof.get("证据段")
    if (
        proof.get("依据类型") != "明确分工或授权"
        or type(q) is not int
        or q not in pp
        or tags.get(q) != {"inconsistency"}
    ):
        return None
    orig, cur = pp[q], draft[q]
    if (
        not MANDATE.search(orig)
        or MANDATE.search(cur)
        or tight(row["old"]) not in tight(orig)
        or tight(row["old"]) in tight(cur)
        or len(orig) > 180
        or len(cur) > 180
        or orig.count("。") > 1
        or re.findall(r"[0-9]+", orig) != re.findall(r"[0-9]+", cur)
    ):
        return None
    return {
        "pid": q,
        "kind": "关联授权",
        "old": orig,
        "new": cur,
        "start": 0,
        "end": len(cur),
        "source_pid": row["pid"],
    }


def pair_check(pp, draft, final, row, extra, cache):
    p, q = row["pid"], extra["pid"]
    common = [(i, v) for i, v in final.items() if i not in (p, q)]
    a = [(i, final[i]) for i in (p, q)]
    b = [(i, draft[i]) for i in (p, q)]
    votes = []
    for label, first, second in (("A", a, b), ("B", b, a)):
        data = {
            "原始全文": list(pp.items()),
            "其余现行条款": common,
            "A": first,
            "B": second,
            "核查字段": row["kind"],
        }
        ans = cached(PAIR_BALLOT, data, cache)
        votes.append(ans)
        if ans.get("唯一可行") != label or ans.get("独立依据段") != q:
            return False, votes
    return True, votes


def role_only_source(pp, draft, cache):
    # Preserve explicit role labels when a previous stage has already reconciled
    # the contracting entities. The original company strings can point to the other
    # party even though the role, the human field and its statutory capacity did not change.
    observations = original_fields(pp, cache)
    names = {row["value"] for row in observations if row["kind"] == "名称"}
    if len(names) < 2 or not any(
        t.count(name) != draft[p].count(name) for p, t in pp.items() for name in names
    ):
        return None
    pattern = re.compile("|".join(re.escape(v) for v in sorted(names, key=lambda x: (-len(x), x))))
    return {p: pattern.sub("〔机构名称略〕", t) for p, t in pp.items()}


def audit(pp, draft, tags, cache):
    rows = extract(pp, draft, cache)
    choices = []
    extra_rows = {}
    redacted = None
    redaction_checked = False
    for r in rows:
        ok, v = supported(pp, r, cache)
        r["support"] = v
        extra = companion(r, pp, draft, tags)
        if extra and any(s["pid"] == extra["pid"] for s in rows):
            extra = None
        current = apply_rows(draft, [extra]) if extra else draft
        raw_probe = lookup(pp, rows, r, cache, False)
        final_probe = lookup(current, rows, r, cache, True)
        human = r["kind"] in {"代表人", "委托代理人", "经办人", "联系人"}
        if (
            human
            and final_probe
            and final_probe["value"] == tight(r["old"])
            and (not raw_probe or raw_probe["value"] != final_probe["value"])
        ):
            if not redaction_checked:
                redacted = role_only_source(pp, draft, cache)
                redaction_checked = True
            if redacted:
                role_probe = lookup(redacted, rows, r, cache, False)
                r["entity_blind_source"] = role_probe
                if role_probe and role_probe["value"] == final_probe["value"]:
                    raw_probe = role_probe
        probes = [raw_probe, final_probe]
        r["masked_lookups"] = probes
        guesses = [x["value"] for x in probes if x is not None]
        if any(g != tight(r["old"]) for g in guesses):
            continue
        if len(guesses) == 2:
            ok = True
        elif human or r["kind"] == "登记代码":
            ok = False
        if not ok:
            continue
        choices.append(r)
        if extra:
            extra_rows[r["pid"], r["start"]] = extra

    def extras_for(selected):
        extra = [
            extra_rows[r["pid"], r["start"]]
            for r in selected
            if (r["pid"], r["start"]) in extra_rows
        ]
        return list({r["pid"]: r for r in extra}.values())

    choices = paired(rows, choices)
    while choices:
        proposal = apply_rows(draft, choices + extras_for(choices))
        keep = []
        for r in choices:
            extra = extra_rows.get((r["pid"], r["start"]))
            if extra:
                ok, v = pair_check(pp, draft, proposal, r, extra, cache)
            else:
                ok, v = adjudicate(pp, r, proposal, cache)
            r["votes"] = v
            if ok:
                keep.append(r)
        keep = paired(rows, keep)
        if len(keep) == len(choices):
            break
        choices = keep
    for r in rows:
        r["accepted"] = r in choices
    return rows + [dict(r, accepted=True) for r in extras_for(choices)]
