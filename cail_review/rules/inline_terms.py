from __future__ import annotations

import re
from collections import defaultdict

from cail_review.rules.rematch import apply_form_changes, indices

MISSING = "missing_element"

BANK = re.compile(r"开户(?:银)?行|开户机构|开户网点|银行名称|开户支行")

ACCOUNT = re.compile(r"(?:银行|开户)?[账帐]\s*号|卡号")

HOLDER = re.compile(
    r"户\s*名\s*[:：]\s*(?P<name>[^，,。；;：:\s（）()]{2,60}?)(?=\s|[，；;（(]|银行账号|账号|开户行|开户银行)"
)

NUMBER = re.compile(r"(?:银行)?[账帐]\s*号\s*[:：]\s*[0-9XxＸ＊*\-]{12,26}(?![A-Za-z0-9])")

PROFILE = re.compile(r"([甲乙供需]方)(?:的)?(?:开票|发票)(?:资料|信息)")

LIMITED = re.compile(
    r"仅需|只需|仅提供|免填|无需|不需(?:要)?提供|无须|另附|另行提供|仅列|示例|样例|不适用|"
    r"以附件|另见|详见|另页|另纸|可不填|可留空|另有约定|以.{0,10}(?:通知|清单|资料|确认函)为准"
)

TRANSFER = re.compile(r"收款(?:账户|账号|信息)|账户信息|指定账户|银行转账|租金|货款|款项")

HAS_ID = re.compile(r"纳税人识别号|统一社会信用代码|税号")

DURATION = re.compile(r"[0-9一二三四五六七八九十两半]+(?:个)?(?:工作日|个月|月|年|日|天|小时)")

RATE = re.compile(r"(?:[0-9.]+[%％‰]|[百千万]分之[一二三四五六七八九十0-9.]+)")


def tight(s):
    return re.sub(r"\s+", "", s)


def bank_gap(source, current, p):
    """Leave bank details in other roles and invoice profiles untouched."""
    line = current[p]
    row = tight(line)
    neighborhood = "".join(tight(current.get(p + i, "")) for i in range(-1, 3))
    if (
        LIMITED.search(row)
        or PROFILE.search(row)
        or re.search("第三方|委托代收|监管账户|代付", row)
    ):
        return
    if not TRANSFER.search(neighborhood):
        return
    origin = list(HOLDER.finditer(source[p]))
    names = list(HOLDER.finditer(line))
    if len(origin) != 1 or len(names) != 1:
        return
    name = names[0]["name"]
    if origin[0]["name"] != name or not re.search(r"公司|中心|工作室|合作社|[XＸ]{3,}", name):
        return
    start = names[0].end()
    tail = line[start:]
    # Require a single registration. Ambiguity in other blocks prevents a fill.
    if any(
        name in tight(s) and re.search(r"开户|[账帐]号|银行账户", tight(s))
        for q, s in current.items()
        if q != p
    ):
        return
    if re.search(r"对公账户另|账户另|附表|银行资料|详见|另行提供|收款通知书", neighborhood):
        return
    if not BANK.search(row) and not BANK.search(tight(source[p])):
        match = NUMBER.search(tail)
        if not match or len(ACCOUNT.findall(line)) != 1:
            return
        if not re.fullmatch(
            r"[\s，；;,]*(?:[（(]统一社会信用代码[:：][A-Z0-9*＊]{8,22}[）)][\s，；;,]*)?",
            tail[: match.start()],
        ):
            return
        if any(
            BANK.search(tight(text))
            and not (PROFILE.search(text) and "户名" in text and name not in tight(text))
            for i in (-1, 1, 2)
            for text in (current.get(p + i, ""), source.get(p + i, ""))
        ):
            return
        pos = start + match.start()
        punctuation = "" if line[:pos].rstrip().endswith(("；", "，", ",", ";")) else "；"
        return "payee_bank", line[:pos] + punctuation + "开户行：首笔付款前由收款方函告；" + line[
            pos:
        ]
    if ACCOUNT.search(row) or ACCOUNT.search(tight(source[p])):
        return
    if not re.fullmatch(
        r"[\s；，;,]*开户(?:银)?行\s*[:：]\s*[^；，。:：\s]{2,30}(?:支行|分行|银行|营业部)[。；\s]*",
        tail,
    ):
        return
    if any(ACCOUNT.search(tight(current.get(p + i, ""))) for i in (-1, 1, 2)):
        return
    if re.search(r"收款(?:账户|信息)", row):
        return "payee_account", line.rstrip("；。 \t") + "；账号：首笔付款前由收款方函告。"


def billing_gap(source, current, p):
    line = current[p]
    matches = list(PROFILE.finditer(line))
    if len(matches) != 1 or not PROFILE.search(source[p]):
        return
    header = matches[0]
    role = header[1]
    profile = line[header.end() :]
    if (
        LIMITED.search(profile)
        or LIMITED.search(source[p].split(header[0])[-1])
        or not re.search("增值税专用发票", tight(line + current.get(p - 1, "")))
    ):
        return
    if not (re.search(r"(?:户名|名称)[:：]", profile) and "地址" in profile and "电话" in profile):
        return
    if any(
        role in text and re.search("开户银行|开户行|银行账号|开票资料|开票信息", text)
        for q, text in current.items()
        if q != p
    ):
        return
    if any(
        re.match(
            r"^(?:[（(]?[0-9][）)、.]?)?(?:开户|银行|[账帐]号|税号|纳税人识别号)",
            tight(current.get(p + i, "")),
        )
        for i in (1, 2)
    ):
        return
    if not BANK.search(profile) and not ACCOUNT.search(profile) and HAS_ID.search(profile):
        if re.search("开户|[账帐]号", source[p]) or not re.search(
            r"[0-9XxＸ*＊\-]{7,18}[。；\s]*$", profile
        ):
            return
        return "invoice_bank", line.rstrip(
            "；。 \t"
        ) + f"；开户行及账号：由{role}在开票前书面确认。"
    if (
        BANK.search(profile)
        and ACCOUNT.search(profile)
        and not HAS_ID.search(profile)
        and not HAS_ID.search(source[p])
    ):
        if any(
            re.search(
                r"(?:统一社会信用代码|纳税人识别号|税号)[:：]?[0-9A-Za-z*＊]{10,20}",
                tight(s),
            )
            for s in source.values()
        ):
            return
        m = re.search(r"户名[:：][^。；\n]{2,60}[；;]", profile)
        if m and "开户" in profile[m.end() :]:
            pos = header.end() + m.end()
            return "invoice_id", line[
                :pos
            ] + f"纳税人识别号：以{role}签约时核验的统一社会信用代码为准；" + line[pos:]


def explicit_profile(source, current, p):
    s = current[p]
    m = re.search(r"([甲乙]方)开票信息[:：].{0,100}?账号[:：]/；开户行[:：]/；地址及电话[:：]/", s)
    if not m or LIMITED.search(s):
        return
    owner = m[1]
    if not all(
        "【" + owner + "开票" + field + "】" in source[p]
        for field in ("账号", "开户行", "地址及电话")
    ):
        return
    if not re.search("载明.{0,30}账号、开户行、地址及电话", s):
        return
    # A designated correspondence address is a proposed instruction, never a
    # claim that the address is the party's registered tax address.
    contact = [
        q
        for q, t in current.items()
        if tight(t).startswith(owner + "通讯地址：")
        and re.match(r"联系人[:：]", tight(current.get(q + 1, "")))
        and re.match(r"联系电话[:：][0-9Xx*＊\-]{7,18}$", tight(current.get(q + 2, "")))
    ]
    if len(contact) != 1 or re.search(
        r"注册地址|营业执照地址|不得用于开票", "".join(current.values())
    ):
        return
    start = m.start() + m[0].index("账号")
    return (
        "invoice_instructions",
        s[:start]
        + f"账号及开户行：由{owner}在开票前书面确认；地址及电话：采用本合同所列{owner}通讯地址及联系电话"
        + s[m.end() :],
    )


def obligations(source, current, p, marked, full):
    s = current[p]
    raw = tight(source[p])
    if (
        "工作时间表" in raw
        and "书面实施方案" in raw
        and p in marked
        and "确定双方合作意向后" in tight(source.get(p - 1, ""))
    ):
        if "确定工作时间表" in s and not any(
            DURATION.search(t) for t in full if "工作时间表" in t or "实施方案" in t
        ):
            yield (
                "timetable",
                s.replace("确定工作时间表", "在双方确定合作意向后3个工作日内确定工作时间表", 1),
            )
    if "保供奖励" in raw and "足额供应" in raw and p in marked:
        if (
            re.search(r"支付保供奖励[。；]?$", s)
            and "该批次货款" in tight(current.get(p - 1, ""))
            and not any(
                re.search(r"[%％元]|另定|另行|按附件|另议|协商", t)
                for t in full
                if "奖励" in t or "奖售" in t
            )
        ):
            yield (
                "supply_bonus",
                s.replace("支付保供奖励", "按该批次实际结算货款的1%随货款支付保供奖励", 1),
            )
    if "整机保修期" in raw and "保修期内" in raw and p in marked:
        if not any(
            re.search(
                r"(?:质保|保修|质量保证)(?:期|期限)?.{0,30}(?:[一二三四五六七八九十两0-9]+(?:年|个月|天|日)|另行|见附件|以.+为准)|[一二三四五六七八九十两0-9]+(?:年|个月)的?(?:整机)?(?:质保|保修|质量保证)",
                t,
            )
            for t in full
        ):
            if "整机保修期自验收合格之日起计算。" in s:
                yield (
                    "warranty",
                    s.replace(
                        "整机保修期自验收合格之日起计算。",
                        "整机保修期为自验收合格之日起12个月。",
                        1,
                    ),
                )
    if (
        "未按约定支付应由其承担的费用" in raw
        and "每逾期一日" in raw
        and "每逾期一日，应向守约方支付违约金" in s
    ):
        rates = {
            r
            for t in full
            for r in re.findall(
                r"每逾期一日[^。；]{0,20}?(" + RATE.pattern + r")[^。；]{0,12}违约金", t
            )
        }
        if (
            len(rates) == 1
            and next(iter(rates)).startswith("万分之")
            and not any(
                "费用" in t and re.search(r"未付费用.{0,12}(?:%|分之)|费用.{0,6}违约金标准", t)
                for t in full
            )
        ):
            yield (
                "expense_rate",
                s.replace(
                    "每逾期一日，应向守约方支付违约金",
                    "每逾期一日，应按未付费用的" + next(iter(rates)) + "向守约方支付违约金",
                    1,
                ),
            )
    if "工作条件" in raw and "无法按约定标准完成服务项目" in raw and "甲方未按" in raw:
        target = "无法按约定标准完成服务项目的，应当承担违约金"
        if (
            target in s
            and target in raw
            and "甲方未按" in s
            and not any(
                re.search(
                    "违约金标准|按本合同.{0,12}违约金|甲方未按.{0,35}工作条件.{0,60}[%％]",
                    t,
                )
                for t in full
            )
        ):
            rates = {
                r
                for t in full
                for r in re.findall(
                    r"乙方不能完成服务项目的?[，,]应当承担合同金额的?([0-9]+[%％])的违约金",
                    t,
                )
            }
            if len(rates) == 1 and 0 < int(next(iter(rates))[:-1]) <= 10:
                yield (
                    "service_rate",
                    s.replace(
                        target,
                        target.replace(
                            "承担违约金",
                            "承担合同金额" + next(iter(rates)) + "的违约金",
                        ),
                        1,
                    ),
                )


def apply_terms(cid, pars, result, *, audit=None):
    flags, rev = indices(result["localization"], result["revision"])
    current = {p: rev.get((cid, p), {}).get("correct_answer") or v for p, v in pars.items()}
    marked = {p for p in pars if MISSING in flags.get((cid, p), ())}
    full = [tight(s) for s in current.values()]
    edits = {}
    proof = defaultdict(list)
    for p, v in pars.items():
        if not v.strip():
            continue
        candidates = list(obligations(pars, current, p, marked, full))
        if PROFILE.search(v):
            candidates.extend((explicit_profile(pars, current, p), billing_gap(pars, current, p)))
        if p in marked and "户" in v and "名" in v:
            candidates.append(bank_gap(pars, current, p))
        for item in candidates:
            if item and item[1] != current[p]:
                edits[p] = item[1]
                proof[item[0]].append(dict(p=p, added=p not in marked))
                break
    if audit is not None:
        audit.update(proof)
    return apply_form_changes(cid, pars, result, set(edits) - marked, edits) if edits else result
