from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from cail_review.checks import identity_records as parties

PAIR = {"甲方": "乙方", "乙方": "甲方", "供方": "需方", "需方": "供方"}

UNSAFE = re.compile(
    r"代收|委托.{0,10}收款|第三[方人].{0,12}(?:收款|代付|账户)|(?:账户|汇至|支付至).{0,9}第三方|代开(?:发票)?|结算代理|授权收款|曾用名|名称变更|更名|承继|债权转让|签约主体变更|共同收款|另有收款|签署代理|分公司|总公司与|联营|联合体|代理签约|委托签约|专用监管账户|资金监管|保理|丙方[:：]|示例合同"
)

VALUE = re.compile(
    r"(?:(?:[XＸ]\s*){2,}[A-Z0-9]{1,10}(?:股份有限公司|有限责任公司|有限公司|中学)?|[\u4e00-\u9fff]{2,4})(?=[\s，。；;（(]|$)"
)

PERSON = re.compile(r"[\u4e00-\u9fff]{2,4}")

FIELD = re.compile(r"(?:单位名称|公司全称|名称|户名|账户名称)[：:]?")

DEST = re.compile(
    r"([甲乙供需]方)(?:的|所)?(?:指定的?|唯一|银行|确认的)?(?:收款(?:账户|账号|银行)?(?:资料|信息)?|开票信息|发票信息|开票资料|发票资料|指定的如下唯一账户|银行账号信息)"
)

CHANGE = re.compile(r"变更为|更正为|不再适用|已作废|原账户|旧账户|停用|仅供参考|举例|示例|曾用")

CURRENCY = re.compile("银行转账|转账支付|预付款|货款|合同定金")

SIGN = re.compile("签章|盖章|签字|签名|签订日期")


def norm(s):
    return re.sub(r"[\s*]", "", s)


@dataclass(frozen=True)
class Entry:
    p: int
    owner: str
    name: str
    a: int
    b: int

    @property
    def key(self):
        return (self.p, self.owner)


def index(pp):
    records = [
        Entry(r["p"], r["owner"], r["value"], r["a"], r["b"])
        for r in parties.parse(pp)
        if r["owner"] in PAIR and not r["blank"]
    ]
    # The primary parser deliberately only handles legal entities. Accept a redacted
    # name or personal name only as a complete field, then require financial evidence.
    for p, s in pp.items():
        if parties.BLOCK.search(s):
            continue
        for m in parties.LABEL.finditer(s):
            owner = (parties.PRIMARY.findall(m["more"]) or [m["owner"]])[0]
            owner = norm(owner)
            if owner not in PAIR or any(t.p == p and t.a == m.end() for t in records):
                continue
            match = VALUE.match(s, m.end())
            if not match or re.search(
                "合同|双方|盖章|委托|以下简称|同上|签名|授权|代表|联系|本人|先生|女士|签字",
                match[0],
            ):
                continue
            if PERSON.fullmatch(match[0]) and re.search("签字|签名|经办|代表", m[0]):
                continue
            records.append(Entry(p, owner, match[0], match.start(), match.end()))
    by = defaultdict(list)
    for t in records:
        by[t.key].append(t)
    return {k: vs[0] for k, vs in by.items() if len(vs) == 1}


def anchors(pp, records):
    """Read actual named accounts. Titles alone, sender bank information and incidental mentions do not vote."""
    names = {norm(t.name) for t in records.values()}
    found = []
    for p, s in pp.items():
        line = norm(s)
        if CHANGE.search(line):
            continue
        for field in FIELD.finditer(line):
            rest = line[field.end() :]
            candidates = [
                n
                for n in names
                if rest.startswith(n)
                and re.match(
                    r"^(?:$|[；;，,。（(、]|开[户票]|账号|银行|纳税人|地址|统一社会信用代码|电话|收款)",
                    rest[len(n) :],
                )
            ]
            if len(candidates) != 1:
                continue
            prefix = line[: field.start()]
            start = max(prefix.rfind("。"), prefix.rfind("；")) + 1
            block = prefix[start:]
            if not block:
                block = "".join(norm(pp.get(q, "")) for q in range(p - 3, p))
                block = re.split(r"[。；;]", block)[-1]
            matches = list(DEST.finditer(block))
            if matches:
                m = matches[-1]
                if len(block) - m.end() > 44 or re.search(r"[甲乙供需]方", block[m.end() :]):
                    continue
                who = m[1]
                kind = "invoice" if "票" in m[0] else "account"
            elif re.fullmatch(
                r"(?:[（(]?[0-9一二三四五]+[、.）)])?(?:收款|账户)信息(?:如下)?[:：]",
                block,
            ) and field[0].startswith("户名"):
                context = "".join(norm(pp.get(q, "")) for q in range(p - 3, p + 1))
                payer = set(
                    re.findall(
                        r"([甲乙]方)(?:(?:应|须|另行)?支付|(?:应|须)?(?:于\d+日内)?(?:以银行转账方式)?(?:一次性)?付清(?:全部|剩余)?(?:价款|货款))",
                        context,
                    )
                )
                if len(payer) != 1 or not CURRENCY.search(context):
                    continue
                who = PAIR[next(iter(payer))]
                if not any(
                    t.owner == who and re.search("供货单位|销货方|卖方|出卖人", pp[t.p])
                    for t in records.values()
                ):
                    continue
                kind = "sale_account"
            else:
                continue
            if re.search("非本方|第三方|参考|示例|备用|撤销|前账户", block):
                continue
            found.append({"owner": who, "value": candidates[0], "kind": kind, "p": p})
    return found


def bind_anchors(pp, draft, witness, selected):
    """The payment record itself may have been changed by an earlier review.
    Restore only the name between the same literal field label and delimiter.
    """
    edits = {}
    for v in witness:
        who = v["owner"]
        if who not in selected:
            continue
        if v["value"] != selected[who]:
            return None
        p = v["p"]
        text = edits.get(p, draft[p])
        key = norm(v["value"])
        if norm(text).count(key) == 1:
            continue
        other = selected.get(PAIR[who])
        # An upstream edit sometimes replaces an entire buyer invoice record
        # with the seller's payment information, including the bank account.
        # Restore only the original bounded block if both identities are known.
        if (
            other
            and v["kind"] == "invoice"
            and any(
                a["owner"] == PAIR[who]
                and a["kind"] in ("account", "sale_account")
                and a["value"] == other
                for a in witness
            )
        ):
            pattern = re.compile(
                r"([甲乙供需]方)开票信息[—：:\s]*户名[：:]\s*([^；;。]+)[；;]开户行[：:][^。]{1,200}?[；;]账号[：:][^。]{1,160}。"
            )
            raw = list(pattern.finditer(pp[p]))
            now = list(pattern.finditer(text))
            if (
                len(raw) == len(now) == 1
                and raw[0][1] == who
                and norm(raw[0][2]) == key
                and now[0][1] == PAIR[who]
                and norm(now[0][2]) == other
                and not CHANGE.search(text)
            ):
                edits[p] = text[: now[0].start()] + raw[0][0] + text[now[0].end() :]
                continue
        if not other or not re.fullmatch(r"[XＸ]{2,}[A-Z0-9]+", key):
            return None
        if not re.search(r"户\s*名[：:]\s*" + re.escape(key) + r"(?=\s|[；;，,。]|$)", pp[p]):
            return None
        pattern = re.compile(r"(户\s*名[：:]\s*)" + re.escape(other) + r"(?=\s|[；;，,。]|$)")
        if len(list(pattern.finditer(text))) != 1:
            return None
        edits[p] = pattern.sub(lambda m: m[1] + key, text)
    return edits


def plan(pp, draft):
    """Choose a complete assignment. Fail closed on ambiguous anchors, unseen edits, and non-party accounts."""
    if not pp or any(
        UNSAFE.search(norm(s))
        or re.search(
            "收款委托|代为收取|指定其他账户|以合同首部为准|履约保证金专户|开票代理人|代为开票|授权代签|曾用账户",
            norm(s),
        )
        for s in pp.values()
    ):
        return [], {}, []
    src = index(pp)
    now = index(draft)
    witness = anchors(pp, src)
    if not witness:
        return [], {}, []
    by = defaultdict(list)
    for rec in src.values():
        by[rec.owner].append(rec)
    selected = {}
    for owner in sorted(by):
        group = by[owner]
        names = {norm(t.name) for t in group}
        votes = {v["value"] for v in witness if v["owner"] == owner}
        if len(votes) != 1 or not votes <= names or len(group) < 2:
            continue
        target = next(iter(votes))
        if not any(
            norm(t.name) == target and t.p != v["p"]
            for t in group
            for v in witness
            if v["owner"] == owner
        ):
            continue
        selected[owner] = target
    for who, target in list(selected.items()):
        other = PAIR[who]
        if other in selected:
            continue
        # If the two declarations are crossed, the other name must independently occur
        # in both roles. A third name is resolved only with a matching subject clause.
        opposite = {norm(t.name) for t in by[other]}
        reverse = {norm(t.name) for t in by[who]} & opposite - {target}
        if target in opposite and len(reverse) == 1:
            rival = next(iter(reverse))
            if opposite == {target, rival} or any(
                f"{other}委托{who}对{rival}" in norm(s) for s in pp.values()
            ):
                selected[other] = rival
    if not selected or len(set(selected.values())) != len(selected):
        return [], {}, []
    # A name may not be assigned to both sides, including through a different alias.
    if any(
        norm(t.name) == target
        for who, target in selected.items()
        for t in now.values()
        if t.owner != who and t.owner not in selected
    ):
        return [], {}, []
    changes = defaultdict(list)
    groups = []
    log = []
    for who, target in selected.items():
        rows = by[who]
        names = {norm(t.name) for t in rows}
        if len(names) < 2 or len(rows) > 10 or len(names) > 3:
            continue
        if any(t.key not in now for t in rows):
            return [], {}, []
        if any(t.key not in src and t.owner == who for t in now.values()):
            return [], {}, []
        if any(CHANGE.search(norm(pp[t.p])) or CHANGE.search(norm(draft[t.p])) for t in rows):
            return [], {}, []
        if not any(t.p - min(pp) <= 15 for t in rows) or not any(
            t.p > min(pp) + 15 or SIGN.search(pp[t.p]) for t in rows
        ):
            # Some contracts have separate covers and signing blocks in the preamble.
            if not any(v["owner"] == who and v["kind"] == "invoice" for v in witness) and not (
                who in selected
                and PAIR[who] in selected
                and any(v["owner"] == who and v["kind"] == "account" for v in witness)
                and any(v["owner"] == PAIR[who] and v["kind"] == "invoice" for v in witness)
            ):
                continue
        if any(norm(now[t.key].name) not in names for t in rows):
            return [], {}, []
        if any(PERSON.fullmatch(s) for s in names):
            if not any("身份证" in t for t in pp.values()) or len(selected) != 2:
                return [], {}, []
        chosen = next(t.name for t in rows if norm(t.name) == target)
        if re.fullmatch(r"[XＸ]{2,}[A-Z0-9]+(?:股份有限公司|有限公司|有限责任公司)", norm(chosen)):
            chosen = norm(chosen)
        targets = [now[t.key] for t in rows if norm(now[t.key].name) != target]
        if not targets:
            continue
        own = [v for v in witness if v["owner"] == who]
        group = sorted({t.p for t in rows} | {v["p"] for v in own})
        groups.append(group)
        for t in targets:
            changes[t.p].append((t, chosen))
        log.append(
            {
                "role": who,
                "records": sorted(t.p for t in rows),
                "support": [v["p"] for v in witness if v["owner"] in (who, PAIR[who])],
                "method": [v["kind"] for v in own] or ["crossed_roles"],
                "changed": sorted(t.p for t in targets),
            }
        )
    edits = bind_anchors(pp, draft, witness, selected)
    if edits is None:
        return [], {}, []
    for p, parts in changes.items():
        if p in edits:
            return [], {}, []
        text = draft[p]
        for row, target in sorted(parts, key=lambda a: -a[0].a):
            if text[row.a : row.b] != row.name:
                return [], {}, []
            text = text[: row.a] + target + text[row.b :]
        edits[p] = text
    if not edits:
        return [], {}, []
    completed = {**draft, **edits}
    if anchors(completed, src) != witness:
        return [], {}, []
    check = index(completed)
    for owner, target in selected.items():
        if any(t.key not in check or norm(check[t.key].name) != target for t in by[owner]):
            return [], {}, []
    return groups, edits, log
