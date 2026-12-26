from __future__ import annotations

import re

from cail_review.rules.clause_numbers import apply_conflicts
from cail_review.rules.closing_checks import compact
from cail_review.rules.rematch import add_field_groups, indices

BROKEN = re.compile(r"（\s*([1-9]\d?)\s*(?=[\u4e00-\u9fff])")

WRONG_END = re.compile(r"（[^（）《》\n]{2,60}》(?=[，。；、])")

SKIP = re.compile(r"仅供参考|填写示例|模板示例|不适用|无需填写|已作废")

DUE = re.compile(r"通知[甲乙]方予(?=\s*\d{1,2}\s*(?:个工作)?日内负责)")

NOTICE = re.compile(
    r"([需供]方)联系人：[^，；]{2,12}，电话：[^，；]{5,24}，地址：[^，；]{5,100}，$"
)

VENUE = re.compile(r"（一）提交([甲乙]方)所在地有管辖权的人民法院诉讼；")


def fix_serial(pp, p, text, source):
    if text.count("（") - text.count("）") != 1 or source.count("（") - source.count("）") != 1:
        return text
    wrong = list(WRONG_END.finditer(text))
    if (
        len(wrong) == 1
        and WRONG_END.search(source)
        and text.count("》") == text.count("《") + 1
        and source.count("》") == source.count("《") + 1
    ):
        pos = wrong[0].end() - 1
        return text[:pos] + "）" + text[pos + 1 :]
    matches = list(BROKEN.finditer(text))
    if len(matches) != 1:
        return text
    m = matches[0]
    if [a[1] for a in BROKEN.finditer(source)] != [m[1]]:
        return text
    num = int(m[1])
    t = compact(text)
    if re.search(rf"（{num}(?:年|个|天|月|日|元|小时|周|次|件|份|万|吨|米|人|台|公斤|块|套)", t):
        return text
    # Require the adjacent ordinal in this list or an immediately adjoining paragraph.
    left = compact(pp.get(p - 1, ""))
    right = compact(pp.get(p + 1, ""))
    if not (
        f"（{num + 1}）" in compact(text[m.end() :])
        or (
            not text[: m.start()].strip()
            and (left.startswith(f"（{num - 1}）") or right.startswith(f"（{num + 1}）"))
        )
    ):
        return text
    return text[: m.end(1)] + "）" + text[m.end(1) :]


def spell(pp, p, text, source):
    t = fix_serial(pp, p, text, source)
    if DUE.search(source):
        t = DUE.sub(lambda m: m[0][:-1] + "于", t)
    if "：：" in source:
        t = re.sub(r"(?<=）)：：(?=[A-Za-z\u4e00-\u9fff]{2,40}公司)", "：", t)
    return re.sub(r"(?<!。)。。(?!。)(?=\s*$)", "。", t)


def fill(text, source):
    # Never guess an identifier, bank, address, telephone or personal name.
    t = re.sub(r"【([甲乙供需]方)统一社会信用代码】", r"以\1签约时提供的登记证照为准", text)
    t = re.sub(r"【([甲乙供需]方)注册地址】", r"以\1签约时提供的营业执照所载住所为准", t)
    t = re.sub(
        r"【([甲乙]方)(?:送达|电子)?邮箱】",
        r"以\1在首次电子送达前书面确认的邮箱为准",
        t,
    )
    t = re.sub(r"【([甲乙]方)(联系电话|微信号)】", r"由\1在签约时书面确认", t)
    t = re.sub(r"【([甲乙]方)开票(?:地址及电话|开户行及账号)】", r"由\1在首次开票前书面确认", t)
    t = re.sub(r"【([甲乙]方)账号】", r"以\1首次收款前书面确认的账户为准", t)
    t = re.sub(r"(开户行[：:]\s*)【开户银行】", r"\1由收款方在首次收款前书面确认", t)
    if "开户行" in t and re.search(r"户\s*名", t):
        t = re.sub(
            r"(账\s*号[：:]\s*)(?:【(?:银行账号|待填写)】|(?=；))",
            r"\1由收款方在首次收款前书面确认",
            t,
        )
    t = re.sub(r"(抵押权人[：:]\s*)【待填写】", r"\1以签约时的不动产登记簿记载为准", t)
    t = re.sub(r"(供方生产场地（地址：)_{3,}(?=）自提)", r"\1由供方在提货前书面告知需方", t)
    if re.match(r"[甲乙]方（盖章）", source.strip()):
        t = re.sub(r"(地址：)\s*(?=联系人：)", r"\1由本方在签约时书面确认 ", t)
    if "送达" in t and "电子邮箱" in t:
        t = re.sub(
            r"电子邮箱（供货方：_{3,}；采购方：_{3,}）",
            "电子邮箱（双方应在首次电子送达前书面确认各自的邮箱）",
            t,
        )
        t = re.sub(
            r"(供货方|采购方)送达联系人：_{3,}，电话：_{3,}",
            r"\1送达联系人及电话由\1在签约时书面确认",
            t,
        )
    if (
        re.search(r"规格型号：[^；]{1,65}；（\d+）；（\d+）租赁数量", compact(source))
        and "设备名称" in source
    ):
        m = re.search(r"；\s*（(\d+)）\s*；\s*（(\d+)）租赁数量", t)
        if m and int(m[2]) == int(m[1]) + 1 and "设备编号" not in t:
            pos = t.index("）", m.end(1)) + 1
            t = t[:pos] + "设备编号：以双方交接时核对并记入交接单的出厂编号为准" + t[pos:]
    return t


def apply_cleanup(cid, pars, result, *, party=None, audit=None):
    labels, records = indices(result["localization"], result["revision"])
    draft = {p: records.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    typo = set()
    changes = {}

    def mark(key, p):
        if audit is not None:
            item = audit.setdefault(key, {"changed": []})
            item["changed"].append(p)

    for p, s in pars.items():
        previous = draft[p]
        kinds = labels.get((cid, p), set())
        if SKIP.search(s):
            continue
        # The upstream editor may already have fixed the punctuation alongside
        # another issue. Source localization is independent of draft wording.
        if "typo" not in kinds and spell(pars, p, s, s) != s:
            typo.add(p)
        t = spell(pars, p, previous, s)
        if t != previous or p in typo:
            mark("proofread", p)
        if "missing_element" in kinds:
            filled = fill(t, s)
            if filled != t:
                mark("field_confirmation", p)
                t = filled
            m = NOTICE.fullmatch(compact(s))
            if m and compact(t) == compact(s):
                neighbor = NOTICE.fullmatch(compact(pars.get(p + 1, ""))) or NOTICE.fullmatch(
                    compact(pars.get(p - 1, ""))
                )
                context = "".join(pars.get(i, "") for i in range(p - 4, p + 4))
                if (
                    neighbor
                    and m[1] != neighbor[1]
                    and "电子邮件" in context
                    and "送达信息" in context
                    and "@" not in context
                ):
                    t = t.rstrip() + f"电子邮箱：以{m[1]}在首次电子送达前书面确认的邮箱为准。"
                    mark("notice_email", p)
        if "stance" in kinds:
            source = VENUE.fullmatch(compact(s))
            other = VENUE.fullmatch(compact(t))
            if (
                source
                and other
                and source[1] == party
                and other[1] != party
                and "按下列第1种方式解决" in compact(draft.get(p - 1, ""))
            ):
                t = f"（一）向{party}所在地有管辖权的人民法院提起诉讼；"
                mark("preserve_chosen_venue", p)
            # Drop an obsolete illustration after a change in the chosen venue.
            old = re.search(r"提交([甲乙]方)所在地人民法院", s)
            new = re.search(r"提交([甲乙]方)所在地人民法院", t)
            if old and new and old[1] != party and new[1] == party:
                note = re.search(
                    rf"\s*注：因{old[1]}位于[^。；]{{1,24}}，通常属[^。；]{{1,20}}法院管辖。\s*$",
                    t,
                )
                if note and note[0].strip() in s:
                    t = t[: note.start()]
                    mark("obsolete_venue_note", p)
        if (
            "missing_element" in kinds
            and re.fullmatch(r"（二）提交仲裁委员会仲裁。", compact(s))
            and "按下列第1种方式解决" in compact(pars.get(p - 2, ""))
            and "按下列第1种方式解决" in compact(draft.get(p - 2, ""))
            and "人民法院" in draft.get(p - 1, "")
            and "提交" in t
            and "仲裁委员会" in t
        ):
            t = "（二）仲裁方式未选用，双方按本条第（一）项解决争议。"
            mark("inactive_option", p)
        if t != previous:
            changes[p] = t
    updated = add_field_groups(
        cid, [[p] for p in sorted(typo)], result, scored_order=True, error_type="typo"
    )
    return apply_conflicts(cid, pars, updated, [], changes)
