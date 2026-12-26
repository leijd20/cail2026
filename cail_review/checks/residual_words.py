from __future__ import annotations

import re

SKIP = re.compile(
    r"原文|错别字|举例|示例|误写为|保留原|品牌名称|笔名|网名|商标名称|商品名|引用原|笔误|填写说明|化名|曾用名|展示用语"
)

PATTERNS = [
    ("为更好的履行", "为更好地履行", "履行(?:本|该)?(?:合同|协议|义务)"),
    ("做为有效", "作为有效", "送达地址|联系方式|有效通知"),
    ("日致", "日至", r"\d\s*月\s*\d{1,2}\s*日致\s*\d{4}\s*年"),
    ("交换该房屋时", "交还该房屋时", r"租[赁凭]期满交换该房屋时的验收"),
    ("送达致", "送达至", "送达致(?:本合同|本协议|以下|下列|上述)"),
    ("不的乱丢", "不得乱丢", "垃圾|杂物"),
    ("已上费用", "以上费用", "承担|支付|追偿"),
    ("比例检抽", "比例抽检", "抽检不合格|按比例检抽"),
    ("指派地收货人", "指派的收货人", "授权|指定|代表"),
    ("适用健身器材的权力", "使用健身器材的权利", "会员|健身区域"),
    ("检收期限", "验收期限", "验收不合格|验收合格"),
    ("场进时间", "进场时间", "安排.{1,16}进场|人员进场"),
    ("日商务", "日上午", r"\d月\d{1,2}日商务\s*0?[6-9][:：]\d\d"),
    ("应于在交付现场", "应于交付现场", "验收|交接"),
    ("与其交货超过", "逾期交货超过", r"[甲乙供需]方与其交货超过\d+[日天]"),
    ("动手液压泵", "手动液压泵", "断电|电动|手动切换"),
    ("断电了时", "断电时", "可使用|应当"),
    ("有所权为", "所有权为", "物的有所权为[甲乙]方所有"),
    ("出租权力", "出租权利", "租赁物|合法的出租|权利瑕疵"),
    ("购值发票", "购置发票", "产权凭证|设备|购买"),
    ("拆合月租金", "折合月租金", "年租金"),
    ("广告位为止与数量", "广告位位置与数量", "具体位置|位于"),
    ("万份之", "万分之", "滞纳金|违约金|逾期利息"),
    ("用电符合标准为", "用电负荷标准为", r"用电符合标准为\s*\d+\s*(?:[kK][wW]|千瓦)"),
    ("清晰记录报告", "清洗记录报告", r"清洗[^。]{0,45}提交清晰记录报告"),
    ("必需负责退还", "必须负责退还", "[甲乙]方必需负责退还"),
    ("并予送达后", "并于送达后", "送达后完成|送达后办理"),
]

RULES = [(a, b, re.compile(pattern)) for a, b, pattern in PATTERNS]

SITE = re.compile(
    r"(?P<prefix>[\u4e00-\u9fff]{2,10}(?:路|街|道|巷)\d+号[\u4e00-\u9fff]{2,8})诚(?P<addr>\d+栋\d+单元\d+室)"
)

STOP = re.compile(r"(?<!。)。。(?!。)")

QUOTE = re.compile(r"“([^《》“”\n]{2,12})》(?=条款|规定|一节)")


def building(p, s, draft, src):
    if "诚" not in s or not re.search("房屋(?:坐落|位于)", s):
        return None
    line = re.sub(r"\s", "", s)
    start = re.search(r"房屋(?:坐落[于在]?|位于)[：:]?", line)
    m = SITE.search(line, start.end())
    if not m:
        return None
    expected = m["prefix"] + "城" + m["addr"]
    if not all(v.count("诚") == 1 for v in [s, draft[p]]) or m[0] not in re.sub(
        r"\s", "", draft[p]
    ):
        return None
    refs = [
        q
        for q, t in src.items()
        if p != q
        and expected in t
        and expected in re.sub(r"\s", "", draft[q])
        and not SKIP.search(t)
    ]
    if len(refs) >= 2:
        return draft[p].replace("诚", "城")
    return None


def plan(pp, draft):
    edits = {}
    proof = []
    src = {p: re.sub(r"\s", "", s) for p, s in pp.items()}
    for p, s in pp.items():
        t = draft[p]
        if not s.strip() or SKIP.search(s) or SKIP.search(t):
            continue
        found = []
        corrected = building(p, s, draft, src)
        if corrected:
            t = corrected
            found.append("repeated_full_address")
        for old, new, rx in RULES:
            if s.count(old) == t.count(old) == 1 and rx.search(s) and rx.search(t):
                t = t.replace(old, new, 1)
                found.append(old)
        if len(STOP.findall(s)) == len(STOP.findall(t)) == 1:
            t = STOP.sub("。", t)
            found.append("duplicate_period")
        m = QUOTE.search(s)
        if m and t.count(m[0]) == 1:
            t = t.replace(m[0], "“" + m[1] + "”", 1)
            found.append("unmatched_quote")
        if t != draft[p]:
            edits[p] = t
            proof.append({"p": p, "rules": found})
    return edits, proof
