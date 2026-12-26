from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from functools import lru_cache
from math import exp
from pathlib import Path
from typing import NamedTuple


class Edit(NamedTuple):
    action: str
    start: int
    end: int
    target: str

    def apply(self, source):
        return source[: self.start] + self.target + source[self.end :]


SUFF = re.compile("违约金不足以弥补守约方实际损失的，违约方还应赔偿差额。")

MAX_LENGTH = 620

WEIGHTS = Path(__file__).with_name("local_edits_weights.json")

PAIRS = (
    ("甲方", "乙方"),
    ("需方", "供方"),
    ("买方", "卖方"),
    ("买受人", "出卖人"),
    ("出租人", "承租人"),
    ("存货人", "保管人"),
    ("保证人", "债权人"),
    ("委托人", "行纪人"),
    ("发包人", "承包人"),
    ("委托人", "受托人"),
    ("托运人", "承运人"),
    ("定作人", "承揽人"),
)

SIGNS = "①②"

SUBJECT = re.compile(
    "支付|有权|赔偿|承担|应|须|违约|如|逾期|未|未能|要求|解除|迟延|延期|违反|可|不"
)

NEUTRAL = re.compile("任何一方|任一方|双方均|各方均|违约方|守约方|互不")

UNSAFE = re.compile(
    "未作|没有|无过错|不可归责|不归责|不可抗力|无关|放弃|故意|重大过失|不论|无论|任何原因|一律|均不|除外|例外|免除|不适用|抗辩|不重复|不叠加|不另行|不得|无需|无须|切勿|保留权利|不受|第三人|第三方"
)

INJURY = re.compile("人身|致伤|伤亡|工伤|死亡|人命|伤残")

STOP = re.compile(r"【|】|_{2,}|\[\s*\]|[①②]|/n|[{}]|[\x00-\x08]")

DIGITS = re.compile(
    r"[0-9０-９一二三四五六七八九十百千万亿元零〇两壹贰叁肆伍陆柒捌玖拾佰仟萬%‰％]+"
)


def encode(s, pair):
    return re.sub(r"[\s*#_①②]+", "", s).replace(pair[0], SIGNS[0]).replace(pair[1], SIGNS[1])


def features(s, pair, e):
    left = encode(s[: e.start], pair)
    right = encode(s[e.end :], pair)
    original = encode(s, pair)
    a = e.action
    g = "right" if a in ("cure", "offset", "disposal") else "pay" if a in ("limit", "proof") else a
    scope = re.split("[。！？]", left)[-1]
    if a != "shortfall":
        scope += encode(s[e.start : e.end], pair) + re.split("[。！？]", right)[0]
    at = len(re.split("[。！？]", left)[-1])
    z = re.sub("[①②]", "@", scope)
    f = Counter({g: 1, "a" + a: 1})
    for pat in (NEUTRAL, UNSAFE, INJURY):
        if pat.search(s):
            f[pat.pattern[:4]] = 1.5
    for pat in (
        r"@有权",
        r"向@支付",
        "赔偿",
        "损失",
        "责任",
        "逾期",
        "违约金",
        "解除",
        "催告",
        "未",
        "违约",
        "书面",
        "不超过",
        "除",
        "支付",
        "实际",
        "承担",
        "同意",
        "通知",
        "经",
        "前",
        "另",
        "限",
        "不足",
        "最高",
        "按",
    ):
        if re.search(pat, z):
            f["cue" + pat] = 1
    f["n" + str(min(3, z.count("@")))] = 1
    f["m" + str(min(3, original.count("违约金")))] = 1
    f["l" + str(min(5, len(original) // 45))] = 1
    role = Counter()
    focus = 1 if g == "pay" else -1
    actors = []
    for m in re.finditer("[①②]", scope):
        ix = m.start()
        value = (1 if m[0] == "①" else -1) * focus
        before = scope[:ix]
        after = scope[ix + 1 :]
        b = before[-1:]
        weight = 1 / (1 + abs(ix - at) / 35)
        actors.append((abs(ix - at), ix, value))
        role[g + "pos" + ("l" if ix < at else "r")] += value * weight
        if b in ("向", "给", "由", "对", "经", "因", "为", "与"):
            role["before" + b] += value
            role[g + "b" + b] += value
        for k in range(1, 4):
            role[g + "suffix" + z[ix + 1 : ix + 1 + k]] += weight * value
        sub = SUBJECT.match(after)
        if sub:
            role["sub" + sub[0]] += value
        if re.search(r"向$|支付给$", before) and re.match(
            r"(?:支付|偿付|赔偿|付|交纳|给付|交付|缴纳)", after
        ):
            role["payto"] += value * 2
        if after.startswith("有权"):
            role["owns"] += value * 2
        if re.match(r"(?:均|一律|亦|概)?(?:不再|不|无需|无须|概不)承担", after):
            role["exempt"] += value * 2
        if re.search("要求$|由$", before) and re.match("(?:应|赔偿|承担|支付)", after):
            role["obliged"] += value * 2
        if re.search("赔偿$|弥补$", before):
            role["injured"] += value * 2
        if re.match(
            "(?:(?:应当|应|须|均应|负责|未|不|未能|应向|应按|违约|违反|逾期|迟延))",
            after,
        ):
            role["subject"] += value
    if actors:
        role["nearest"] = min(actors)[2]
        role[g + "nearest"] = min(actors)[2]
        role[g + "first"] = actors[0][2]
        if len({r[2] for r in actors}) == 1:
            role["only"] = actors[0][2]
    return dict(f), dict(role)


def scores(f, model):
    def dot(x, w):
        return sum(v * w.get(hashlib.sha256(k.encode()).hexdigest()[:24], 0) for k, v in x.items())

    def sigmoid(v):
        return 1 / (1 + exp(-min(50, max(-50, v))))

    validity = sigmoid(dot(f[0], model["risk"]) + model["bias"])
    side = dot(f[1], model["side"])
    return validity, sigmoid(side), sigmoid(-side)


@lru_cache(maxsize=1)
def weights():
    return json.loads(WEIGHTS.read_bytes())


def debtor_options(text, pair, model):
    """Identify the payee on the local payment clause, then offer debtor protections."""
    if STOP.search(text) or len(text) > MAX_LENGTH or "违约金" not in text:
        return
    if re.search(
        "不计收|不计入|不予计算|不计违约金|无正当理由|因收款方|不归责|付款方原因|不可抗力|不适用|故意|视为|不享有|不计付|不承担|不得|无需|除非|无条件",
        text,
    ):
        return
    for payee in pair:
        debtor = pair[1 - pair.index(payee)]
        token = r"向" + payee + r"(?:支付|偿付)(?:逾期(?:付款|提货)的?)?违约金(?=[，；。])"
        for m in re.finditer(token, text):
            left = re.split(r"[；。！？\n：]", text[: m.start()])[-1]
            if not (debtor in left and payee not in left) or re.search(
                "违约金|任何一方|双方|对方|由其|代为|迟延受领|未通知|代付|收款|未开|书面同意|除非|拒收|过错|免责|已履行|正当理由|免于|延付|拒绝|有权|不应|不需|不必|不得|禁止|不再|不须|无须|无需",
                left,
            ):
                continue
            if not re.search(debtor + "(?:未|应|须|需|逾期|迟延|不|自提).{0,65}$", left):
                continue
            fragment = left + m[0] + "。"
            e = Edit("shortfall", len(fragment) - 1, len(fragment), "。" + SUFF.pattern)
            _, a, b = scores(features(fragment, pair, e), model)
            if (a, b)[pair.index(payee)] < 0.95:
                continue
            rest = text[m.end() :]
            explicit = re.match(
                r"，?并赔偿"
                + payee
                + r"(?:由此|因此)(?:所)?(?:遭受|受到)的(?:实际)?(?:经济)?损失(?=[。；])",
                rest,
            )
            if explicit and "不足" not in text and "差额" not in text:
                rep = (
                    explicit[0].lstrip("，").replace("并赔偿", "，并就")
                    + "中超过该项违约金的部分承担赔偿责任"
                )
                yield debtor, Edit("difference", m.end(), m.end() + explicit.end(), rep)
                continue
            total = re.search(
                r"按照?(全部货款金额|货款总金额|货款总额|合同总价款|合同总金额)", left
            )
            if total:
                if "逾期提货" in fragment and "逾期付款" not in fragment:
                    base = "逾期未提货部分对应的货款金额"
                elif (
                    re.search("逾期付款|逾期支付(?:合同)?(?:款项|价款|货款|费用)", fragment)
                    and "逾期提货" not in fragment
                ):
                    base = "逾期未付货款金额" if "货" in total[1] else "逾期未付金额"
                else:
                    continue
                start = m.start() - len(left)
                yield (
                    debtor,
                    Edit("base", start + total.start(1), start + total.end(1), base),
                )
                continue
            if (
                text.count("违约金") == 1
                and re.search("逾期(?:支付|付款|偿还|退还|未付)|未按.{0,7}(?:支付|偿还)", left)
                and re.search("每逾期|日万分", left)
                and re.search(r"[%％‰]|万分之|千分之", left)
                and not re.search("损失|赔偿|上限|另有|不予|并处|不退还", rest.split("。")[0])
            ):
                yield (
                    debtor,
                    Edit(
                        "delay",
                        m.end(),
                        m.end(),
                        "，因收款方原因导致的迟延期间不计收该项违约金",
                    ),
                )
