from __future__ import annotations

import re

TOTAL_CUE = re.compile(
    r"(?:共|合计|总计|总共|配置|定员|编制|总数|总人数|总额|总价|总金额)[^。；\n]{0,10}?(\d+(?:\.\d+)?)\s*(名|人|件|个|台|套|吨|批|份|元|万元)"
)

LIST_CUE = re.compile(r"(?:分别为|包括|配置为|如下|明细为|分为|计有)[：:]?")

COUNT_ITEM = re.compile(
    r"^([\u4e00-\u9fa5A-Za-z（）()·\s]{2,16}?)\s*(\d+(?:\.\d+)?|[一二两三四五六七八九十]{1,4})\s*(名|人|件|个|台|套|吨|批|份|元|万元)\s*$"
)

NAME_ONLY = re.compile(
    r"^([\u4e00-\u9fa5A-Za-z（）()·\s]{2,16}?)\s*(人员|岗位|岗|费用|费|款|金额)?\s*$"
)

UNIT_FAMILY = {
    "名": "people",
    "人": "people",
    "件": "qty",
    "个": "qty",
    "台": "qty",
    "套": "qty",
    "吨": "qty",
    "批": "qty",
    "份": "qty",
    "元": "money",
    "万元": "money",
}


def _num(raw: str) -> float:
    raw = raw.replace(",", "")
    if re.fullmatch(r"[一二两三四五六七八九十]{1,4}", raw):
        from cail_review.base.slots import cn_number

        v = float(cn_number(raw) or 0)
    else:
        v = float(raw)
    return v


def detect_people_sum(paras: dict[int, str]) -> list[dict]:
    out = []
    for pid, text in sorted(paras.items()):
        if not text:
            continue
        for tm in TOTAL_CUE.finditer(text):
            total = _num(tm.group(1))
            unit_family = UNIT_FAMILY.get(tm.group(2))
            if not unit_family:
                continue
            # 枚举段：total cue 之后到 。；; 之间的列表
            tail = text[tm.end() :]
            list_start = LIST_CUE.search(tail)
            if not list_start:
                continue
            enum_text = tail[list_start.end() :]
            enum_text = re.split(r"[。；;\n]", enum_text, maxsplit=1)[0]
            items = [x.strip() for x in re.split(r"[、，,]", enum_text) if x.strip()]
            if len(items) < 2:
                continue
            counts, name_only, item_units = [], [], []
            for it in items:
                cm = COUNT_ITEM.match(it)
                if cm:
                    counts.append(_num(cm.group(2)))
                    item_units.append(cm.group(3))
                    continue
                nm = NAME_ONLY.match(it)
                if nm and nm.group(1).strip():
                    name_only.append((nm.group(1).strip().rstrip("：:"), (nm.group(2) or "")))
            if len(name_only) != 1 or not counts:
                continue
            item_name, item_suffix = name_only[0]
            derived = total - sum(counts)
            if derived <= 0 or abs(derived - round(derived)) > 1e-6:
                continue
            unit = item_units[0] if item_units and len(set(item_units)) == 1 else tm.group(2)
            out.append(
                {
                    "pid": pid,
                    "kind": "total_minus_parts",
                    "unit_family": unit_family,
                    "total": total,
                    "known_parts": sorted(counts),
                    "derived": derived,
                    "missing_item": item_name,
                    "missing_suffix": item_suffix or None,
                    "unit": unit,
                    "insert_after": item_name,
                    "insert_text": f"{int(derived)}{unit}",
                    "replace_span": item_suffix or None,
                    "evidence": text[max(0, tm.start() - 10) : tm.end() + 120][:160],
                }
            )
    return out
