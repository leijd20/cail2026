from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

DIGITS = "零一二三四五六七八九"


def chinese(n):
    if n < 10:
        return DIGITS[n]
    tens, units = divmod(n, 10)
    return ("" if tens == 1 else DIGITS[tens]) + "十" + (DIGITS[units] if units else "")


NUMS = {chinese(i): i for i in range(1, 100)}

PATTERN = r"[零〇一二三四五六七八九十]{1,3}|[0-9０-９]{1,2}"

START = r"^[\s#*>]*"

FORMATS = [
    (
        "article",
        re.compile(
            START
            + r"第\s*(?P<n>"
            + PATTERN
            + r")\s*条(?!\s*(?:之[一二三四五六七八九]|第.{1,6}[款项]|所[称列述载]|[的中]|规定的))"
        ),
    ),
    ("chapter", re.compile(START + r"第\s*(?P<n>" + PATTERN + r")\s*章")),
    (
        "major",
        re.compile(START + r"(?P<n>[零〇一二三四五六七八九十]{1,3})\s*[、．.](?!\d)"),
    ),
    (
        "decimal",
        re.compile(
            START
            + r"(?P<parent>[0-9０-９]{1,2})[.．](?P<n>[0-9０-９]{1,2})(?![0-9０-９]|[.．][0-9０-９])(?=\s|[.．、]|[\u3400-\u9fff])"
        ),
    ),
    ("item", re.compile(START + r"(?P<n>[0-9０-９]{1,2})\s*[、.．](?![0-9０-９])")),
    ("paren", re.compile(START + r"[（(](?P<n>" + PATTERN + r")[)）]")),
]

BOUNDARY = re.compile(
    r"^[\s#*]*(?:附[件录表][一二三四五六七八九十0-9０-９]+(?:\s|[.．、:：]|$)|补充协议(?:\s|[（(:：]|$)|目录\s*$|目\s+录\s*$)"
)

REFERENCE = re.compile(
    r"^\s*(?:约定的|规定的|约定不适用|约定如下所引|所规定|所约定|另有规定|项下|之规定|引用|的规定)"
)


@dataclass(frozen=True)
class Heading:
    p: int
    kind: str
    n: int
    span: tuple
    token: str
    parent: int | None = None


def heading(p, s):
    for kind, pat in FORMATS:
        m = pat.match(s)
        if m:
            if kind == "article" and REFERENCE.match(s[m.end() :]):
                return None
            token = m["n"]
            n = int(token) if token.isdecimal() else NUMS.get(token)
            if not n or n > 99:
                return None
            return Heading(
                p,
                kind,
                n,
                m.span("n"),
                token,
                int(m["parent"]) if kind == "decimal" else None,
            )
    return None


def render(n, token):
    if not token.isdecimal():
        return chinese(n)
    new = str(n).zfill(len(token)) if token.startswith(("0", "０")) else str(n)
    return (
        new.translate(str.maketrans("0123456789", "０１２３４５６７８９"))
        if "０" <= token[0] <= "９"
        else new
    )


def change(s, h, new):
    a, b = h.span
    return s[:a] + render(new, h.token) + s[b:]


def groups(pp):
    found = defaultdict(list)
    boundary = chapter = article = major = decimal = item = 0
    for p, s in sorted(pp.items()):
        if BOUNDARY.match(s):
            boundary = p
            chapter = article = major = decimal = item = 0
        h = heading(p, s)
        if h is None:
            continue
        if h.kind == "chapter":
            chapter = p
            article = major = decimal = item = 0
            key = (boundary,)
        elif h.kind == "article":
            article = p
            major = decimal = item = 0
            key = (boundary, chapter)
        elif h.kind == "major":
            major = p
            decimal = item = 0
            key = (boundary, chapter, article)
        elif h.kind == "decimal":
            decimal = p
            item = 0
            key = (boundary, chapter, article, major, h.parent)
        elif h.kind == "item":
            item = p
            key = (boundary, chapter, article, major, decimal)
        else:
            key = (
                boundary,
                chapter,
                article,
                major,
                decimal,
                item,
                "arabic" if h.token.isdecimal() else "chinese",
            )
        found[h.kind, key].append(h)
    for rows in found.values():
        # Distinct lists can restart within the same section. Verify the beginning of a second run.
        start = 0
        for i, h in enumerate(rows):
            if i - start >= 2 and h.n == 1 and i + 1 < len(rows) and rows[i + 1].n == 2:
                yield rows[start:i]
                start = i
        yield rows[start:]


INLINE = re.compile(
    r"(?<=[。；;\n])\s*(?=第\s*(?:" + PATTERN + r")\s*条[\s、：:.．]|[一二三四五六七八九十]{1,3}、)"
)


def parts(s):
    starts = [0] + [m.end() for m in INLINE.finditer(s) if m.end() > 0]
    return [(start, s[start:end]) for start, end in zip(starts, starts[1:] + [len(s)])]


def logical_heading(s, index):
    fragments = parts(s)
    if index >= len(fragments):
        return None
    start, part = fragments[index]
    h = heading(0, part)
    return (
        Heading(0, h.kind, h.n, tuple(start + x for x in h.span), h.token, h.parent) if h else None
    )


def recognized_exception(pp, r):
    """An operative clause may deliberately preserve legacy numbers from separate texts."""
    _, part = parts(pp[r["p"]])[r["part"]]
    title = re.sub(r"[\s*#]", "", part[heading(0, part).span[1] :]).lstrip("条章节、，：:．. ）)")
    title = re.split(r"[，。；：:（(]", title, maxsplit=1)[0][:10]
    for s in pp.values():
        if not re.search(r"编号|条号|序号|同号|重号", s):
            continue
        if re.search(r"(?:取消|失效|作废|不再适用).{0,55}(?:连续编号|纠正重号|重新编号)", s):
            continue
        preserving = re.search(
            r"(?:保留|沿用|维持|保有|保持).{0,18}(?:编号|条号|序号)|(?:禁止|不得|不作|无须|无需).{0,6}(?:重编|重排|重新编号)|(?:同号|重号).{0,45}(?:有效|区分|检索|确定)|(?:编号|条号|序号).{0,12}(?:均为有效|各自有效|不变|分别独立)",
            s,
        )
        if not preserving:
            continue
        structural = re.search("条款|条号|条名|章名|章节|条文|标题|同号条|分卷", s)
        global_scope = re.search(
            r"(?:所有|各项|各自|全部|本合同各|本协议各).{0,8}(?:条款|编号|条号|序号)|(?:通用|专用)条款.{0,12}(?:编号|条号)",
            s,
        )
        if structural and (global_scope or (len(title) >= 2 and title in re.sub(r"[\s*#]", "", s))):
            return True
    return False


def propose(pp):
    fragments = {}
    position = {}
    for p, s in sorted(pp.items()):
        for i, (_, part) in enumerate(parts(s)):
            k = len(fragments) + 1
            fragments[k] = part
            position[k] = (p, i)
    result = []
    for seq in groups(fragments):
        if len(seq) < 4:
            continue
        counts = Counter(h.n for h in seq)
        for i, h in enumerate(seq):
            if counts[h.n] < 2:
                continue
            select = [(j, row) for j, row in enumerate(seq) if 0 < abs(i - j) <= 6]
            freq = Counter(z.n + i - j for j, z in select)
            values = freq.most_common(2)
            n, votes = values[0]
            if (
                not 1 <= n <= 99
                or counts[n]
                or votes < 3
                or (len(values) > 1 and votes < values[1][1] + 2)
            ):
                continue
            evidence = [position[z.p][0] for j, z in select if z.n + i - j == n]
            peer = [position[z.p] for z in seq if z.n == h.n and z.p != h.p]
            if not peer:
                continue
            p, part = position[h.p]
            if any(q == p for q, _ in peer) or len({q for q, _ in peer}) != len(peer):
                continue
            result.append(
                {
                    "p": p,
                    "part": part,
                    "kind": h.kind,
                    "old": h.n,
                    "want": n,
                    "peers": [q for q, _ in peer],
                    "peer_parts": dict(peer),
                    "anchors": evidence,
                    "siblings": [position[z.p][0] for z in seq[max(0, i - 6) : i + 7]],
                }
            )
    return sorted((r for r in result if not recognized_exception(pp, r)), key=lambda x: x["p"])
