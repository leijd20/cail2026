from __future__ import annotations

import re

from cail_review.checks.contact_fields import FIELD_KIND
from cail_review.rules.concise_fields import CONTACT
from cail_review.rules.rematch import apply_form_changes, indices

MISSING = "missing_element"

FIELD = re.compile(r"([\u4e00-\u9fff]{2,10})[：:]([^：:；;。、]{0,76})")

CONTACTS = {
    "电话",
    "联系电话",
    "手机号",
    "手机号码",
    "手机",
    "电子邮箱",
    "联系邮箱",
    "电子信箱",
    "邮箱",
    "电子邮件",
    "传真",
    "传真号码",
}

EXTRA = {"经办人", "单位地址", "组织机构代码", "电子信箱", "手机", "邮编", "邮政编码"}

END = re.compile(r"^(?:第.{1,6}条|附件|[甲乙供需]方|签约|签订|[一二三四五六七八九十]+、)")

MASK = re.compile(r"(?<![\dA-Za-z])1[3-9]\d([×xX*＊]{3,8})(?![\dA-Za-z×*＊])")

MEASURE = re.compile(
    r"((?:水表|燃气表|电表|煤气表)读数[：:])(?P<value>[^；;。()（）\n]*)(?P<suffix>(?:[（(]户号[：:][\dXx×*-]+[）)])?)(?P<end>[；;。]|$)"
)

METHOD = "以交付当日双方共同抄表确认的读数为准"

ITEM = re.compile(r"[（(](\d{1,2})[）)]\s*([^：:；;。]{1,10})[：:]\s*([^；;。\n]*)")

NUM = r"(?:\d+|[一二两三四五六七八九十]+)"

ACCESS = r"(?:门禁[卡扣]|钥匙|车位卡|停车卡|充值卡|通行卡|门卡|遥控器|出入卡)"

DEVICE = re.compile(
    r"((?:(?:入户|卧室|房|大|车库|厨房|防盗|客厅)门|机械|车库)?钥匙|"
    r"(?:小区单元|小区出入|小区|单元|楼栋|地下车库)?(?:门禁扣|门禁卡|车位卡|通行卡|出入卡|停车卡)|"
    r"(?:燃气|水电|电费|天然气)充值卡)"
    r"(" + NUM + r"(?:把|枚|张|个|套|只))?"
    r"(?:[（(](?:车位号|卡号|编号)[：:][A-Za-z0-9-]{1,25}[）)])?"
)

SAFE = re.compile(
    r"另有约定|另行约定|示例|样例|模板|无需|不含|可选|选填|自愿|非必填|择一|任填|若有|如有|无须|仅供|例如|不适用|已取消|作废|另见|自行配备|另行提供|不提供|不移交|不必|参照附件|暂不|免交|另附|另行移交|以附件为准|□|☑"
)


def compact(t):
    return re.sub(r"\s+", "", t)


def pairs(pp):
    cells = {}
    for p, s in pp.items():
        m = FIELD.fullmatch(compact(s))
        if m and (m[1] in FIELD_KIND or m[1] in EXTRA):
            cells[p] = m.groups()

    def pair(p):
        a, b = cells.get(p), cells.get(p + 1)
        if (
            a
            and b
            and a[0] == b[0]
            and a[1]
            and b[1]
            and not any(SAFE.search(v) for v in (a[1], b[1]))
        ):
            return a[0]
        return None

    for p, (name, _) in cells.items():
        if name not in CONTACTS or cells.get(p + 1, (None,))[0] != name:
            continue
        line = [cells[k][1] for k in (p, p + 1)]
        if "" not in line:
            continue
        value = "".join(line)
        if value and name in {"电子邮箱", "联系邮箱", "电子信箱", "邮箱", "电子邮件"}:
            if not re.fullmatch(r"[^@]+@[^@]+\.[^@]+", value):
                continue
        elif value and not re.fullmatch(r"[+（）()\dXx×*＊-]{6,25}", value):
            continue
        left, right = pair(p - 2), pair(p + 2)
        if not left or name == left or name == right:
            continue
        if right and right != left:
            proof = [p - 2, p + 2]
        elif (
            (other := pair(p - 4))
            and other not in (left, name)
            and (p + 2 not in pp or END.match(compact(pp[p + 2])))
        ):
            proof = [p - 4, p - 2]
        else:
            continue
        # Reject continuation fields, optional fields and multi-column input.
        if any(cells.get(q, (None,))[0] == name for q in (p - 1, p + 2)) or any(
            SAFE.search(pp.get(q, "")) for q in range(max(0, p - 6), p + 2)
        ):
            continue
        if not value and any(cells[q][1] == cells[q + 1][1] for q in proof):
            continue
        for i, v in enumerate(line):
            if not v:
                yield p + i, pp[p + i] + CONTACT, proof


def measurements(pp, current):
    for p, s in pp.items():
        if not re.search(r"交付|交房|移交|交接", s) or not re.search(
            r"表具读数|计量读数|能源表读数|水电表读数|水电气读数|表底数", s
        ):
            continue
        if SAFE.search(s) or re.search(
            r"初始为零|从零开始|归零|以零为|按零|免抄|新装|估算|暂按|均为0|均为零|按0|清零|读数为0|读数为零",
            s,
        ):
            continue
        group = []
        for q in range(p, p + 5):
            if q not in pp:
                break
            items = list(MEASURE.finditer(pp[q]))
            if q != p and (len(items) != 1 or not MEASURE.fullmatch(pp[q].strip())):
                break
            group.extend((q, m) for m in items)
        if len(group) < 2 or len({m[1][:-1] for _, m in group}) != len(group):
            continue
        for q, m in group:
            if m["value"].strip() or SAFE.search(pp[q]):
                continue
            label = m[1][:-1]
            if any(k != q and label in text for k, text in pp.items()):
                continue
            pre = pp[q][: m.start("value")]
            post = pp[q][m.end("value") :]
            if current[q] != pp[q] and not re.fullmatch(
                re.escape(pre)
                + r"\s*\d+(?:\.\d+)?\s*(?:度|吨|立方米|千瓦时)?\s*"
                + re.escape(post),
                current[q],
            ):
                continue
            if sum(1 for j, a in group if j == q and not a["value"].strip()) > 1:
                continue
            yield q, pre + METHOD + post, p


def mask_only(s, t, others=()):
    if (
        not t
        or s == t
        or not all(x in s for x in ("甲方", "乙方", "联系人", "联系方式"))
        or SAFE.search(s)
    ):
        return False
    if re.search(r"【|待补|待填|_{2,}|[：:]\s*(?:[，,；;。]|$)", s):
        return False
    a = list(MASK.finditer(s))
    if len(a) != 2 or s.count("联系方式") != 2:
        return False
    if not all(len(set(x[1])) == 1 and len(x[1]) < 8 for x in a):
        return False
    # Changing only comma width or padding a redacted value conveys no information.
    for m in a:
        if any(m[0][:3] in q for q in others):
            return False
    target = t.replace(",", "，")
    if target == s.replace(",", "，"):
        return True
    return any(
        MASK.sub(lambda m, fn=tail: m[0][:3] + fn(m), s).replace(",", "，") == target
        for tail in (
            lambda m: m[1][0] * 8,
            lambda m: "XXXX0000" if len(m[1]) == 4 else m[1],
        )
    )


def inventory(pp, p, t):
    s = pp[p]
    if not re.search("移交|交付", s) or not re.search("钥匙|门禁", s) or SAFE.search(s + t):
        return
    rows = list(ITEM.finditer(s))
    if not 3 <= len(rows) <= 7 or [int(r[1]) for r in rows] != list(range(1, len(rows) + 1)):
        return
    if "移交以下" not in s[: rows[0].start()] and "交付以下" not in s[: rows[0].start()]:
        return
    explicit = []
    holes = []
    subitem = ""
    for r in rows:
        label, body = compact(r[2]), compact(r[3])
        if not re.search(ACCESS, label + body):
            continue
        # Within a single numbered line, an explicit count for one key does not
        # supply the number of the other keys. IDs in parentheses are not counts.
        parts = [DEVICE.fullmatch(x) for x in body.split("、")]
        if all(parts) and re.fullmatch(
            r"(?:房门|入户门|大门|车库|房屋|卧室|机械)?钥匙|门禁卡|门禁扣|车位卡|门卡|出入卡|通行卡|其他",
            label,
        ):
            if len({x[1] for x in parts}) != len(parts):
                return
            missing = [x[1] for x in parts if not x[2]]
            if len(missing) > 1:
                return
            if missing:
                if len(parts) > 1:
                    subitem = missing[0]
                holes.append(r)
            else:
                explicit.append(label)
            continue
        if re.search(NUM + r"(?:张|把|个|枚|套|只|块|份|件)", body):
            explicit.append(label)
        elif re.fullmatch(
            r"(?:房门|入户门|大门|车库|房屋|卧室|机械)?钥匙|门禁卡|门禁扣|车位卡|门卡|出入卡|通行卡",
            label,
        ) and re.fullmatch(
            r"(?:小区|单元|小区单元|楼栋|地下车库)?(?:门禁扣|门禁卡|车位卡|通行卡|出入卡)|[（(]含[^（）()\d]{2,32}钥匙[）)]|",
            body,
        ):
            holes.append(r)
        else:
            return
    if len(holes) != 1 or len(set(explicit)) < 2 or len({compact(r[2]) for r in rows}) != len(rows):
        return
    h = holes[0]
    label = h[2].strip()
    if any(
        q != p
        and re.search(
            r"(?:钥匙|门禁卡|门禁扣|车位卡).{0,10}(?:按|共|合计)?"
            + NUM
            + r"(?:张|把|个|枚|套|只|块|件)",
            v,
        )
        for q, v in pp.items()
    ):
        return
    if re.search(r"总计|合计|共计|按需|各一|酌定|不限|全部以|清单为准|数量另|数量以", s + t):
        return
    doc = "《房屋交接确认书》"
    record = any(doc in v and "签署" in v and not SAFE.search(v) for v in pp.values())
    evidence = (
        "以双方交付时在" + doc + "中确认的数量为准"
        if record
        else "以交付时双方共同清点并签认的数量为准"
    )
    start = h.start(3)
    end = h.end(3)
    if h[3].startswith(("（", "(")) or not h[3]:
        if h[3] and not label.endswith("钥匙"):
            return
        replacement = evidence + h[3]
    else:
        replacement = h[3] + "，" + subitem + "数量" + evidence.replace("的数量为准", "的记录为准")
    old = s[rows[0].start() :]
    initial = s[rows[0].start() : start]
    new = initial + replacement + s[end:]
    if t.endswith(old):
        return t[: -len(old)] + new, label, ""
    if not h[3] or not h[3].endswith(("门禁扣", "门禁卡")):
        return
    # Match the full inventory. Other edits, new conditions, changes to neighboring
    # counts or an independent same-document count exclude the entire rewrite.
    body = re.escape(h[3][:-1]) + r"[扣卡]" + NUM + r"(?:个|枚|张|只)"
    match = re.search(re.escape(initial) + "(" + body + ")" + re.escape(s[end:]) + r"\Z", t)
    if match:
        return t[: match.start()] + new, label, match[1]


def review(cid, pp, packet, *, audit=None):
    labels, rows = indices(packet["localization"], packet["revision"])
    if any(c != cid for c, p in labels) or any(c != cid for c, p in rows):
        return packet
    tags = {p: labels.get((cid, p), set()) for p in pp}
    cur = {p: rows.get((cid, p), {}).get("correct_answer") or s for p, s in pp.items()}
    updates = {}
    evidence = {}

    def offer(p, t, kind, anchor):
        if cur[p] == t or p in updates:
            return
        updates[p] = t
        evidence[p] = {
            "rule": kind,
            "anchor": anchor,
            "add": MISSING not in tags[p],
            "drop": False,
        }

    for p, t, proof in pairs(pp):
        if cur[p] == pp[p] and tags[p] <= {MISSING}:
            offer(p, t, "paired_contact", proof)
    for p, t, proof in measurements(pp, cur):
        if tags[p] <= {MISSING}:
            offer(p, t, "reading", proof)
    for p in pp:
        if tags[p] <= {MISSING, "stance", "typo"} and (data := inventory(pp, p, cur[p])):
            offer(p, data[0], "access_count", data[1])
            if data[2] and p in evidence:
                evidence[p]["unsupported"] = data[2]
    loc = packet["localization"]
    remove = set()
    for p, s in pp.items():
        if (
            tags[p] == {MISSING}
            and mask_only(s, cur[p], [text for q, text in pp.items() if q != p])
            and sum(1 for r in loc if r["error_type"] == MISSING and r["location"] == [[p, p]]) == 1
            and not any(
                r["location"] != [[p, p]] and any(a <= p <= b for a, b in (r["location"] or []))
                for r in loc
            )
        ):
            remove.add(p)
            evidence[p] = {
                "rule": "masked_phones",
                "anchor": None,
                "drop": True,
                "add": False,
            }
    if not evidence:
        return packet
    out = packet
    if remove:
        loc = [
            r
            for r in loc
            if not (r["error_type"] == MISSING and any(r["location"] == [[p, p]] for p in remove))
        ]
        rev = [
            r for r in packet["revision"] if not r["location"] or r["location"][0][0] not in remove
        ]
        if not loc:
            loc = [{"contract_id": cid, "error_type": None, "location": []}]
        out = {**packet, "localization": loc, "revision": rev}
    if audit is not None:
        audit.update(evidence)
    return apply_form_changes(cid, pp, out, set(updates), updates)
