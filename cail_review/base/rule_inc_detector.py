from __future__ import annotations

import re

from cail_review.base.fp_signal_rules import cn_amount

NUM = r"\d[\d,]*(?:\.\d+)?"

CAP = re.compile(
    r"大写[^。；\n]{0,12}?(?:人民币)?(?P<cap>[\u4e00-\u9fff]{2,24}?)(?:元整|元|圆整|圆)"
)

AMT = re.compile(r"(?:人民币|￥|¥)?\s*(?P<num>" + NUM + r")\s*元")

CAP2 = re.compile(
    r"(?:人民币)?大写[）)]?\s*(?P<cap>[零壹贰叁肆伍陆柒捌玖拾佰仟万亿元整角分]{2,}?)(?:元整|元)?\s*[（(]\s*[¥￥]?\s*(?P<num>"
    + NUM
    + r")"
)

DATE = r"(?P<{p}y>\d{{4}})\s*年\s*(?P<{p}m>\d{{1,2}})\s*月\s*(?P<{p}d>\d{{1,2}})\s*日"

SPAN = re.compile(
    r"(?:自|从)?\s*" + DATE.format(p="a") + r"\s*(?:起)?\s*(?:至|到|—|-)\s*" + DATE.format(p="b")
)

TERM = re.compile(
    r"期限\s*(?:（[^）]{0,8}）)?\s*(?:为|是|：|:|共)?\s*(?P<y>\d{1,2})\s*年(?:\s*(?P<mo>\d{1,2})\s*个?月)?|期限(?:为|是|：|:|共)?\s*(?P<mo2>\d{1,2})\s*个?月|共\s*(?P<mo3>\d{1,2})\s*个?月"
)

INSTALL = re.compile(
    r"(?:首付|预付|首期|第一期|第二期|第三期|第四期|尾款|余款|末期|分期|阶段)"
    r"[^。；\n]{0,12}?(?P<num>" + NUM + r")\s*元"
)

TOTAL = re.compile(
    r"(?:合计|总价|总额|总计|共计|总金额|费用合计|价款合计)[^。；\n]{0,12}?(?P<num>"
    + NUM
    + r")\s*元"
)


def fnum(s):
    return float(str(s).replace(",", ""))


CN_DIG = "零壹贰叁肆伍陆柒捌玖"

CN_UNIT = ["", "拾", "佰", "仟"]

CN_BIG = ["", "万", "亿", "万亿"]


def num2cn(n: float):
    """整数元金额 -> 中文大写（1,500,000 -> 壹佰伍拾万）。仅供 R1 的确定性修复使用。"""
    n = int(round(n))
    if n <= 0:
        return None
    s = str(n)
    groups = []
    while s:
        groups.append(s[-4:])
        s = s[:-4]
    out = ""
    for gi in range(len(groups) - 1, -1, -1):
        g = groups[gi]
        seg, zero = "", False
        for i, ch in enumerate(g):
            d = int(ch)
            pos = len(g) - 1 - i
            if d == 0:
                zero = True
                continue
            if zero and seg:
                seg += "零"
            zero = False
            seg += CN_DIG[d] + CN_UNIT[pos]
        if seg:
            out += seg + CN_BIG[gi]
    return out or None


AMTP = re.compile(r"(?P<cur>[¥￥])\s*(?P<num>" + NUM + r")")


def _amounts(txt):
    """段落里所有金额token：{start, end, val, text}；带"元"的 + 带￥/¥前缀的（如（¥1200.00））。"""
    out = [
        {
            "start": m.start("num"),
            "end": m.end("num"),
            "val": fnum(m.group("num")),
            "text": m.group("num"),
        }
        for m in AMT.finditer(txt or "")
    ]
    seen = {a["start"] for a in out}
    for m in AMTP.finditer(txt or ""):
        if m.start("num") not in seen:
            out.append(
                {
                    "start": m.start("num"),
                    "end": m.end("num"),
                    "val": fnum(m.group("num")),
                    "text": m.group("num"),
                }
            )
    return sorted(out, key=lambda a: a["start"])


def _cap_matches(txt):
    """所有"大写金额"出现位置：[{start, end, cap}]（支持两种写法，去重）。"""
    out, seen = [], set()
    for m in CAP.finditer(txt or ""):
        out.append(
            {
                "start": m.start(),
                "end": m.end(),
                "cap": m.group("cap"),
                "cstart": m.start("cap"),
                "cend": m.end("cap"),
            }
        )
    for m in CAP2.finditer(txt or ""):
        out.append(
            {
                "start": m.start(),
                "end": m.end(),
                "cap": m.group("cap"),
                "cstart": m.start("cap"),
                "cend": m.end("cap"),
            }
        )
    out.sort(key=lambda c: c["start"])
    uniq = []
    for c in out:
        if (c["start"], c["cap"]) in seen:
            continue
        seen.add((c["start"], c["cap"]))
        uniq.append(c)
    return uniq


def _nearest_amount(amounts, cap):
    """与大写配对的那个数字：取与大写 span 距离最近（前后 30 字内）的金额。"""
    cands = [
        a
        for a in amounts
        if abs(a["start"] - cap["end"]) <= 30 or abs(cap["start"] - a["end"]) <= 30
    ]
    if not cands:
        return None
    return min(cands, key=lambda a: min(abs(a["start"] - cap["end"]), abs(cap["start"] - a["end"])))


def _tax_evidence(txt):
    """从"税率 R% + 税金 T 元"反推金额：返回候选金额集合。"""
    out = set()
    rates = [
        float(x)
        for x in re.findall(
            r"(?:税率|适用税率|增值税率)[^。；\n]{0,6}?(\d+(?:\.\d+)?)\s*[%％]", txt or ""
        )
    ]
    taxes = [
        fnum(x)
        for x in re.findall(r"(?:税金|增值税|税额)[^。；\n]{0,6}?(" + NUM + r")\s*元", txt or "")
    ]
    for r in rates:
        for t in taxes:
            if r > 0:
                out.add(round(t / (r / 100.0), 2))
    return out


def side_evidence(paras, pid, txt, capv, numv):
    """判断"哪一侧被合同内其它事实佐证"：'numeric' / 'capital' / 'both' / None。
    证据：①其它段落出现"数值+同值大写"的一致配对 ②本段税率×金额=税金 ③分期/合计闭环。
    """
    ev = set()
    for q, t in paras.items():
        if q == pid:
            continue
        nums = _amounts(t)
        for c in _cap_matches(t):
            cv = cn_amount(c["cap"])
            if cv is None:
                continue
            paired = _nearest_amount(nums, c)
            if paired is None:
                continue
            if abs(paired["val"] - cv) <= 0.5:
                if abs(cv - capv) <= 0.5:
                    ev.add("capital")
                    ev.add("numeric")
                elif abs(cv - numv) <= 0.5:
                    ev.add("numeric")
    for v in _tax_evidence(txt):
        if abs(v - numv) <= 1:
            ev.add("numeric")
        elif abs(v - capv) <= 1:
            ev.add("capital")
    # 月费×12 = 年费（纯算术闭环；例：每月叁万 → 年费叁拾陆万）
    vals = [a["val"] for a in _amounts(txt)]
    for x in vals:
        if abs(x * 12 - capv) <= 1:
            ev.add("capital")
        if abs(x * 12 - numv) <= 1:
            ev.add("numeric")
    inst = [fnum(m.group("num")) for m in INSTALL.finditer(txt or "")]
    if len(inst) >= 2:
        s = sum(inst)
        if abs(s - numv) <= 1:
            ev.add("numeric")
        elif abs(s - capv) <= 1:
            ev.add("capital")
    # 不用本段合计作证据：合计往往就是被比对的那个小写本身（循环论证）；只保留分期之和与税率反推。
    if len(ev) == 2:
        return "both"
    return ev.pop() if ev else None


def _fmt_num(v, like):
    if like and "," in like:
        return f"{v:,.2f}" if "." in like else f"{v:,.0f}"
    return f"{v:.2f}" if like and "." in like else f"{v:.0f}"


def make_fix(hit, paras):
    """确定性修复（仅 R1）。**方向由合同内证据决定**：
    - 数值侧被佐证 → 重写大写（"以小写为准"）
    - 大写侧被佐证 → 重写数字（"以大写为准"）
    - 无证据 / 两侧都被佐证 → 不生成 rev（宁缺勿错）
    """
    if hit["rule"] != "R1_cap_amount":
        return None, None
    pid = hit["unit"][0]
    txt = paras.get(pid, "")
    caps = _cap_matches(txt)
    if not caps:
        return None, None
    amounts = _amounts(txt)
    for cap in caps:
        capv = cn_amount(cap["cap"])
        if capv is None:
            continue
        paired = _nearest_amount(amounts, cap)
        if paired is None or abs(paired["val"] - capv) <= 0.5:
            continue
        numv = paired["val"]
        side = side_evidence(paras, pid, txt, capv, numv)
        if side == "numeric":
            new_cap = num2cn(numv)
            if not new_cap:
                continue
            fixed = txt[: cap["cstart"]] + new_cap + txt[cap["cend"] :]
        elif side == "capital":
            fixed = txt[: paired["start"]] + _fmt_num(capv, paired["text"]) + txt[paired["end"] :]
        else:
            continue
        if fixed != txt:
            hit["fix_side"] = side
            return pid, fixed
    return None, None


def detect_cap(cid, paras):
    out = []
    for pid, txt in paras.items():
        amounts = _amounts(txt or "")
        for cap in _cap_matches(txt or ""):
            capv = cn_amount(cap["cap"])
            if capv is None:
                continue
            paired = _nearest_amount(amounts, cap)
            if paired is None:
                continue
            if abs(paired["val"] - capv) > 0.5:
                out.append(
                    {
                        "rule": "R1_cap_amount",
                        "contract_id": cid,
                        "unit": [pid],
                        "evidence": f"大写{cap['cap']}={capv:g} vs 小写{paired['val']:g}",
                        "text": (txt or "")[:150],
                    }
                )
                break
    return out


def detect_date(cid, paras):
    out = []
    for pid, txt in paras.items():
        t = txt or ""
        span = SPAN.search(t)
        term = TERM.search(t)
        if span and term:
            stated = (
                (int(term.group("y")) * 12 + int(term.group("mo") or 0))
                if term.group("y")
                else int(term.group("mo2") or 0)
            )
            if stated > 0:
                start_m = (
                    int(span.group("ay")) * 12
                    + int(span.group("am"))
                    + (1 if int(span.group("ad")) > 1 else 0)
                )
                end_m = (
                    int(span.group("by")) * 12
                    + int(span.group("bm"))
                    + (1 if int(span.group("bd")) > 1 else 0)
                )
                span_m = end_m - start_m
                if abs(span_m - stated) >= 2:
                    out.append(
                        {
                            "rule": "R2_date_term",
                            "contract_id": cid,
                            "unit": [pid],
                            "evidence": f"期限{stated}个月 vs 起止跨度{span_m}个月",
                            "text": t[:150],
                        }
                    )
        total = TOTAL.search(t)
        inst = [fnum(m.group("num")) for m in INSTALL.finditer(t)]
        if total and len(inst) >= 2:
            tot = fnum(total.group("num"))
            s = sum(inst)
            if abs(s - tot) > max(1.0, 0.005 * tot):
                out.append(
                    {
                        "rule": "R2_install_sum",
                        "contract_id": cid,
                        "unit": [pid],
                        "evidence": f"分期之和{s:g} != 合计{tot:g}",
                        "text": t[:150],
                    }
                )
    return out


def detect_pct(cid, paras):
    """分项比例枚举之和 = 100%。只在"同一句里连续枚举比例 + 明确写了合计/共 100%"时触发，
    避免把"违约金 0.5%""税率 10%""波动 50%"这类不同事实的百分比相加（官方 15 上曾 0/2 误报）。"""
    out = []
    SEQ = re.compile(r"\d+(?:\.\d+)?\s*[%％](?:\s*[、，,和/及]\s*\d+(?:\.\d+)?\s*[%％])+")
    STATED = re.compile(
        r"(?:合计|共计|总计|共|应为|须为)[^。；\n]{0,8}?100\s*[%％]|100\s*[%％][^。；\n]{0,4}?(?:合计|共计)"
    )
    for pid, txt in paras.items():
        t = txt or ""
        if not STATED.search(t):
            continue
        for m in SEQ.finditer(t):
            vals = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", m.group(0))]
            if len(vals) >= 2 and abs(sum(vals) - 100) > 0.5:
                out.append(
                    {
                        "rule": "R3_pct_sum",
                        "contract_id": cid,
                        "unit": [pid],
                        "evidence": f"分项比例{[f'{v:g}' for v in vals]}之和{sum(vals):g}% != 100%",
                        "text": t[:150],
                    }
                )
                break
    return out


FAMILIES = {"R1_cap_amount": detect_cap, "R2_date_arith": detect_date, "R3_pct_sum": detect_pct}
