from __future__ import annotations

import re

from cail_review.rules.inline_terms import tight
from cail_review.rules.rematch import indices, replace_draft_texts

RESIDUES = "GB 2763《食品安全国家标准 食品中农药最大残留限量》"

CONTAMINANTS = "GB 2762《食品安全国家标准 食品中污染物限量》"

WATER = "GB 5749-2022《生活饮用水卫生标准》"

TREES = "GB/T 6001-1985《育苗技术规程》和CJ/T 24-2018《园林绿化木本苗》"

TILES = "包括GB 6566-2010《建筑材料放射性核素限量》，产品质量另按GB/T 4100-2015《陶瓷砖》执行"

LIMIT = re.compile(
    r"仅作示例|不适用|另有约定|另行确定|另行约定|见附件|按附件|以附件|以补充协议|指定版本"
)

SOURCE_CODE = re.compile(r"(?:GB(?:/T)?|CJ(?:J)?(?:/T)?)\s*\d", re.I)

SCOPE = re.compile(r"草花|草本|草坪|非木本|水生植物|绿化工程施工|种子采购")

ADDRESS = re.compile(
    r"(?P<party>[甲乙]方)联系人[：:][^，；。]{1,20}，(?:联系)?电话[：:][0-9Xx*－\- ]{5,30}"
    r"(?P<addition>，(?:送达)?地址[：:](?P<value>[^。；，\n]{5,58}))(?:[；。])"
)


def fix_address(source, text, corpus):
    """Require both parties, an exact one-field insertion and a masked street."""
    if "送达" not in source or "地址" not in source or source.count("联系人") != 2:
        return text
    for match in ADDRESS.finditer(text):
        value = tight(match["value"])
        if (
            not re.search(r"(?:[Xx]{2,}|[_＊*×]{2,})(?:路|街|号|单元|室|区|巷)", value)
            or value in corpus
        ):
            continue
        a, b = match.span("addition")
        if tight(text[:a] + text[b:]) != tight(source):
            continue
        role = match["party"]
        opposite = "甲方" if role == "乙方" else "乙方"
        if opposite + "联系人" not in source or source.count(role + "联系人") != 1:
            continue
        if re.search(role + r"(?:的)?(?:通知|送达|联系|通讯)?地址[：:为]", corpus):
            continue
        return text[:a] + "，地址：由" + role + "在签约时书面确认" + text[b:]
    return text


def standards(source, draft, corpus):
    """Change only a named slot or a known draft answer with the same local scope."""
    s = tight(source)
    if LIMIT.search(s) or LIMIT.search(tight(draft)):
        return
    slot = "【育苗及绿化材料标准名称及编号】"
    if slot in s and "苗木" in s and "育苗" in s and "绿化" in s and not SOURCE_CODE.search(s):
        if not re.search(r"木本苗|胸径|乔木|灌木", corpus) or SCOPE.search(corpus):
            return
        if re.search(r"(?:GB/T6001|CJ/T24|指定育苗标准|苗木标准以)", corpus):
            return
        m = re.search(r"(?:适用标准|执行标准)为([^。；\n]+)", draft)
        if m and (
            m[1] == slot
            or (
                "施工及验收规范" in m[1]
                and "育苗技术" in m[1]
                and re.fullmatch(
                    r"《[^》]{2,32}》（CJJ/?T?\s*82[-—]2012）及现行育苗技术国家标准或行业标准",
                    m[1],
                )
            )
        ):
            yield "nursery", m[1], TREES

    slot = "【装饰材料适用国家标准名称及编号】"
    if slot in s and "强制性标准" in s and "强制性标准" in draft and not SOURCE_CODE.search(s):
        if re.search("抛光砖|陶瓷砖|瓷砖", corpus) and not re.search(
            "天然石材|大理石|玻璃砖|木地板|花岗岩|GB6566|GB/T4100", corpus
        ):
            match = re.search(
                r"所适用标准的具体名称及编号为(?:"
                + slot
                + r"|GB/T\s*4100[-—]2015《陶瓷砖》)(?=[。；])",
                draft,
            )
            if match:
                yield "tile", match[0], TILES

    slot = "【食品农药残留限量国家标准名称及编号】"
    if slot in s and "农药残留限量标准" in s and not re.search(r"GB2763|另有农残", corpus):
        # Avoid fixing the contract to a single edition over a change of standard.
        m = re.search(
            r"(?:水果|蔬菜|食品)农药残留限量标准(?:（及(?:"
            + slot
            + r"|GB\s*2763[-—]2021《食品安全国家标准\s*食品中农药最大残留限量》)）)?(?=要求执行)",
            draft,
        )
        if m and "农药残留限量标准（及" + slot + "）要求执行" in s:
            yield (
                "pesticides",
                m[0],
                m[0].split("（")[0] + "（及交付时适用的" + RESIDUES + "）",
            )

    for reason, slot, value, number, subject in (
        (
            "rice_pollutants",
            "【食品污染物标准名称及编号】",
            CONTAMINANTS,
            "GB2762",
            "大米",
        ),
        ("rice_residues", "【农药残留标准名称及编号】", RESIDUES, "GB2763", "大米"),
        ("water", "【国家饮用水卫生标准名称及编号】", WATER, "GB5749", "饮用水"),
    ):
        if (
            slot in s
            and slot in draft
            and subject in s
            and number not in corpus
            and not re.search("瓶装|包装饮用水|工业用水", s)
        ):
            yield reason, slot, value


def apply_specs(cid, pars, result, *, audit=None):
    labels, prior = indices(result["localization"], result["revision"])
    corpus = "\n".join(map(tight, pars.values()))
    edits = {}
    for p, src in pars.items():
        flags = labels.get((cid, p), ())
        initial = prior.get((cid, p), {}).get("correct_answer")
        if not initial:
            continue
        t = initial
        keys = []
        if "missing_element" in flags:
            for key, old, new in standards(src, initial, corpus):
                if t.count(old) == 1 and new not in t:
                    t = t.replace(old, new)
                    keys.append(key)
            fixed = fix_address(src, t, corpus)
            if fixed != t:
                t = fixed
                keys.append("unsupported_address")
        if "typo" in flags:
            for old, new in (
                ("必需符合国家标准", "必须符合国家标准"),
                ("线径及及长度", "线径及长度"),
                ("按问提货款的", "按问题货款的"),
            ):
                if old in src and t.count(old) == 1:
                    t = t.replace(old, new)
                    keys.append("spelling")
        if t != initial:
            edits[p] = t
            if audit is not None:
                audit[p] = keys
    return replace_draft_texts(cid, pars, result, edits)
