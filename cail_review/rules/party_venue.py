from __future__ import annotations

import re

from cail_review.rules.duty_alignment import ACTORS
from cail_review.rules.rematch import add_field_groups, indices, replace_draft_texts

ROLE = r"采购方|采购人|供货方|供应商|供方|需方|卖方|买方|买受人|出卖人|服务方|服务商|委托方|受托方|委托人|受托人|承租人|出租人|承租方|出租方|担保人|保证人|代理人|受让人|转让人"

COURT = re.compile(
    r"(?:向|提交|到|由)\s*(?P<owner>[甲乙供需]方|原告|被告)"
    r"(?P<alias>[（(](?P<role>" + ROLE + r")[）)》])?"
    r"(?P<where>住所地|所在地|注所地)(?:的)?(?:具有管辖权的|有管辖权的)?(?:基层)?(?:人民)?法院"
    r"(?=提起诉讼|起诉|管辖|诉讼|解决|[。；;，,]|$)"
)

BLOCK = re.compile(
    r"专属管辖|仲裁委|仲裁机构|申请仲裁|仲裁解决|优先适用|排除适用|另有约定|另行约定|另行协商|补充协议.{0,12}为准|(?:不动产|房屋|租赁物|工程|项目|标的物)所在地.{0,10}法院|海事法院|管辖协议|指定法院|示例|不得向|不得提交|不应向|不可向|不能向|无需向|无须向|除非|除外"
)

SPECIFIC = re.compile(
    r"(?:法院.{0,4}(?:即|指|为)|(?:市|省|县|区|州|镇|旗)(?:中级|基层|高级)?人民法院|合同(?:履行|签订)地.{0,9}法院)"
)

DISPUTE = re.compile("争议|争执|纠纷|协商|法律适用|管辖|诉讼")

SCOPE = re.compile(
    "附录|附件|补充合同|担保人|保证人|第三方|第三人|连带责任|仅适用|仅限|其他争议|任一方所在地|或向|或者向|任选|均有管辖权|如有变更|无管辖权"
)


def roles(pars):
    names = {}
    for p in sorted(pars)[:12]:
        t = re.sub(r"\s+", "", pars[p])
        for m in re.finditer(r"(" + ROLE + r")[（(](?:以下简称)?([甲乙]方)[）)》]", t):
            names.setdefault(m[2], set()).add(m[1])
        for m in re.finditer(r"([甲乙]方)[（(](" + ROLE + r")[）)》]", t):
            names.setdefault(m[1], set()).add(m[2])
    return {k: next(iter(v)) for k, v in names.items() if len(v) == 1}


def role_pair(x, y):
    return {x, y} in (
        {"采购方", "供货方"},
        {"供方", "需方"},
        {"卖方", "买方"},
        {"出卖人", "买受人"},
        {"委托方", "受托方"},
        {"委托人", "受托人"},
    )


def single(t):
    hits = list(COURT.finditer(t))
    if len(hits) != 1 or SCOPE.search(t) or not DISPUTE.search(t):
        return
    if re.search(
        r"不适用|不包括|排除|不得|不应|不可|禁止|不能|不得由|不向|并非|不再|不以|仅当|另选|改由|另行|作废|举例|可选|原条款|为原告|为被告|被诉时|提起反诉|不受.{0,5}限制|另有规定",
        t,
    ):
        return
    return hits[0]


def plan(pars, draft, party, stances):
    if not isinstance(party, str) or party not in ACTORS:
        return {}
    other = ACTORS[party]
    # Do not apply a clause under one heading to a second, unrelated proceeding.
    targets = []
    for p, s in pars.items():
        t = draft[p]
        if any(
            BLOCK.search(v)
            or SPECIFIC.search(v)
            or ("仲裁" in v and not re.search(r"(?:诉讼或仲裁|仲裁或诉讼)需要送达法律文书", v))
            for v in (s, t)
            if re.search("仲裁|法院|管辖|争议|纠纷|起诉|诉讼", v)
        ):
            return {}
        if "法院" not in s + t:
            continue
        if not COURT.search(s) and not COURT.search(t):
            if re.search(r"向.{0,24}法院|管辖法院|法院管辖|法院(?:提起诉讼|起诉)", s + t):
                return {}
            continue
        a, b = single(s), single(t)
        if a is None or b is None or re.match(r"^\s*(?:附件|附录|补充协议)", s):
            return {}
        if s.count("法院") != 1 or t.count("法院") != 1:
            return {}
        targets.append((p, a, b))
    if not targets or len(targets) > 2:
        return {}
    if len(targets) == 2:
        first, second = sorted(p for p, a, b in targets)
        if any(
            re.match(r"^\s*(?:附件|补充协议|附录)", pars[q]) for q in pars if first < q < second
        ):
            return {}
        if len({(a["owner"], a["where"]) for _, a, _ in targets}) != 1:
            return {}
    out = {}
    final_owners = []
    for p, a, b in targets:
        final_owners.append(b["owner"])
        recipient = a["owner"]
        if recipient in ("原告", "被告"):
            if p not in stances:
                continue
        elif recipient != other:
            continue
        if b["owner"] not in (party, other, "原告", "被告"):
            continue
        if a["where"].replace("注", "住") != b["where"].replace("注", "住"):
            continue
        alias = ""
        if a["role"] or b["role"]:
            names = roles(pars)
            if names != roles(draft) or not role_pair(names.get(party), names.get(other)):
                continue
            if (
                not a["role"]
                or not b["role"]
                or a["role"] != names.get(recipient)
                or b["role"] != names.get(b["owner"])
            ):
                continue
            alias = "（" + names[party] + "）"
        t = draft[p]
        new = (
            t[: b.start("owner")]
            + party
            + alias
            + b["where"].replace("注", "住")
            + t[b.end("where") :]
        )
        if (new != t or p not in stances) and new != pars[p]:
            out[p] = new
            final_owners[-1] = party
    if len(set(final_owners)) > 1:
        return {}
    return out


def review(cid, pars, packet, *, party, audit=None):
    flags, prev = indices(packet["localization"], packet["revision"])
    draft = {p: prev.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    stances = {p for p in pars if "stance" in flags.get((cid, p), ())}
    proposed = plan(pars, draft, party, stances)
    if not proposed:
        return packet
    if audit is not None:
        audit.update(
            {
                p: {"add": p not in stances, "write": draft[p] != value}
                for p, value in proposed.items()
            }
        )
    posted = add_field_groups(
        cid,
        [(p,) for p in sorted(proposed)],
        packet,
        scored_order=True,
        error_type="stance",
    )
    return replace_draft_texts(cid, pars, posted, proposed)
