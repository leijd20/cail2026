from __future__ import annotations

import html
import re

P_RE = re.compile(r'<p id="(\d+)">(.*?)</p>', re.S)

MONEY_RX = re.compile(r"(?:人民币)?\s*\d[\d,，.]*\s*(?:万?元|万元|元整)|[¥￥]\s*\d|大写|\d+%")

QTY_RX = re.compile(
    r"\d+\s*(?:台|套|个|件|批|吨|箱|份|辆|只|名|立方米|平方米|千克|公斤|米|张|把|块|卷|瓶|袋|桶|包)"
)


def parse(ctx: str) -> dict[int, str]:
    return {int(m.group(1)): m.group(2) for m in P_RE.finditer(ctx)}


def _full(paras: dict[int, str]) -> str:
    return "\n".join(paras[p] for p in sorted(paras))


def v1_deposit(paras: dict[int, str], cid: str) -> list[dict]:
    out = []
    full = _full(paras)
    # 全合同是否有保证金的金额值（有则不算缺失）
    money_anywhere = bool(re.search(r"保证金[^。；\n]{0,40}?\d[\d,，.]*\s*(?:万?元)", full))
    for pid, t in paras.items():
        if not re.search(r"(履约保证金|保证金)", t):
            continue
        if not (
            re.search(r"(缴交|缴纳|交纳|收取|预交|交纳)\s*[^。；]{0,12}(履约保证金|保证金)", t)
            or re.search(r"(履约保证金|保证金)[^。；]{0,12}(缴交|缴纳|交纳|收取|预交)", t)
        ):
            continue
        if MONEY_RX.search(t):
            continue
        if money_anywhere:
            continue
        if re.search(r"(退还|返还|退回|冲抵)[^。；]{0,25}(履约保证金|保证金)", t):
            continue
        obj = "履约保证金" if "履约保证金" in t else "保证金"
        am = re.search(r"(缴交|缴纳|交纳|收取|预交)[^。；]{0,14}(履约保证金|保证金)", t)
        out.append(
            {
                "contract_id": cid,
                "pid": pid,
                "rule": "V1_保证金金额",
                "missing": "履约保证金金额",
                "slot": "deposit_amount",
                "insert_anchor": obj,
                "insert_after": (am.group(0) if am else obj),
                "quote": t[:120],
            }
        )
    return out


def v2_fee(paras: dict[int, str], cid: str) -> list[dict]:
    out = []
    full = _full(paras)
    fee_anywhere = bool(
        re.search(
            r"(登记服务费|登记手续费|过户费|手续费|服务费)[^。；\n]{0,50}?\d[\d,，.]*\s*(?:万?元)",
            full,
        )
    )
    for pid, t in paras.items():
        if not re.search(r"(登记服务费|登记手续费|过户费|手续费)", t):
            continue
        if not re.search(r"(支付|承担|收取|缴纳|交给)", t):
            continue
        if MONEY_RX.search(t):
            continue
        if fee_anywhere:
            continue
        obj = (
            "登记服务费"
            if "登记服务费" in t
            else (
                "登记手续费"
                if "登记手续费" in t
                else ("过户费" if "过户费" in t else ("手续费" if "手续费" in t else "服务费"))
            )
        )
        after = obj + ("（含税费）" if obj + "（含税费）" in t else "")
        bm = re.search(r"由[^。；，]{0,8}承担", t)
        out.append(
            {
                "contract_id": cid,
                "pid": pid,
                "rule": "V2_服务费金额",
                "missing": "登记/手续服务费金额",
                "slot": "service_fee_amount",
                "insert_anchor": obj,
                "insert_after": after,
                "insert_before": (bm.group(0) if bm else None),
                "quote": t[:120],
            }
        )
    return out


def v3_qty(paras: dict[int, str], cid: str) -> list[dict]:
    out = []
    for pid, t in paras.items():
        if "<table" in t or "<table" in html.unescape(t):
            continue
        if not re.search(r"(采购|购买|订购|拟采购)", t):
            continue
        if not re.search(r"(单价|成交价|不高于|价不高于|价格不高于)", t):
            continue
        if QTY_RX.search(t):
            continue
        obj = "采购需求" if "采购需求" in t else "数量"
        bm = re.search(r"[、，]\s*单台成交价", t) or re.search(r"[、，]\s*成交价", t)
        out.append(
            {
                "contract_id": cid,
                "pid": pid,
                "rule": "V3_采购数量",
                "missing": "采购/服务数量",
                "slot": "purchase_quantity",
                "insert_anchor": obj,
                "insert_before": (bm.group(0).lstrip("、，") if bm else None),
                "quote": t[:120],
            }
        )
    return out


def v4_headcount(paras: dict[int, str], cid: str) -> list[dict]:
    out = []
    for pid, t in paras.items():
        m = re.search(r"(?:配置|配备)\s*(\d+)\s*名", t)
        if not m:
            continue
        total = int(m.group(1))
        roles = re.findall(
            r"(经理|主管|食品安全管理|食品安全|保洁|秩序维护|设施维护|保安|客服|维修|绿化|清洁)[^\d，。；]{0,6}?(\d+)\s*人",
            t,
        )
        if not roles:
            continue
        s = sum(int(n) for _, n in roles)
        tail = re.search(r"(?:、|，)\s*([\u4e00-\u9fa5]{2,8})人员(?=[。；，])", t)
        if s < total and tail:
            role = tail.group(1)
            out.append(
                {
                    "contract_id": cid,
                    "pid": pid,
                    "rule": "V4_岗位人数算术",
                    "missing": f"{role}人数（总{total}-已知{s}={total - s}）",
                    "slot": "headcount",
                    "insert_anchor": role + "人员",
                    "insert_value": f"{total - s}人",
                    "arithmetic": True,
                    "quote": t[:140],
                }
            )
    return out


def v5_table(paras: dict[int, str], cid: str) -> list[dict]:
    out = []
    want = ("品种", "产地", "数量", "起计底数")
    for pid, t in paras.items():
        u = html.unescape(t)
        if "<table" not in u:
            continue
        rows = re.findall(r"<tr>(.*?)</tr>", u, re.S)
        if not rows:
            continue
        header = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", rows[0], re.S)
        idx = [i for i, h in enumerate(header) if any(w in h for w in want)]
        if not idx:
            continue
        bad = []
        for ridx, row in enumerate(rows[1:], 1):
            if "colspan" in row or "rowspan" in row:
                continue
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)
            if len(cells) != len(header):
                continue
            first = re.sub(r"<[^>]+>", "", cells[0]).strip() if cells else ""
            if first in ("合计", "小计", "总计", "备注"):
                continue
            for i in idx:
                val = re.sub(r"<[^>]+>", "", cells[i]).strip() if i < len(cells) else ""
                if not val:
                    bad.append((ridx, i, header[i].strip()))
        if bad:
            out.append(
                {
                    "contract_id": cid,
                    "pid": pid,
                    "rule": "V5_表格空值",
                    "missing": ",".join(sorted({b[2] for b in bad})),
                    "slot": "table_cell",
                    "table_cell": True,
                    "r11_skip": True,
                    "quote": u[:160],
                }
            )
    return out


FEE_OBJ = re.compile(r"(运输费|装卸费|运费|搬运费|安装费|调试费|仓储费|保管费|保险费|税费|手续费)")


def v7_fee_burden(paras: dict[int, str], cid: str) -> list[dict]:
    """费用承担主体/计价比例/损失赔偿计价（v3 uncovered 6 条形态；硬谓词，无模糊词问题）。"""
    out = []
    for pid, t in paras.items():
        if "<table" in t:
            continue
        hit, slot, obj = False, None, None
        if (
            FEE_OBJ.search(t)
            and re.search(r"(承担方|承担主体|承担|包含)", t)
            and re.search(r"(另行协商|另行约定|另议|待定)", t)
        ):
            if not re.search(
                r"由(甲方|乙方|买方|卖方|需方|供方|出租方|承租方|丙方)\s*(承担|负责承担|支付)", t
            ):
                hit, slot, obj = True, "fee_burden", (FEE_OBJ.search(t).group(1))
        if (
            not hit
            and re.search(r"(报酬|佣金|服务费|管理费|价款|租金)", t)
            and re.search(r"(比例|百分比|计价|计算)", t)
            and re.search(r"(另行协商|另行约定|另议|待定)", t)
            and not re.search(r"\d+\s*%|百分之|元", t)
        ):
            hit, slot, obj = True, "price_ratio", "比例"
        if (
            not hit
            and re.search(r"(赔偿|赔付|损失)", t)
            and re.search(r"(单价|标准|计价|金额|计算)", t)
            and re.search(r"(另行协商|另行约定|另议|待定)", t)
            and not re.search(r"\d+\s*(元|%|万元)", t)
        ):
            hit, slot, obj = True, "damage_comp", "单价"
        if hit:
            m = re.search(r"(另行协商|另行约定|另议|待定)", t)
            out.append(
                {
                    "contract_id": cid,
                    "pid": pid,
                    "rule": "V7_费用承担/计价",
                    "missing": slot,
                    "slot": slot,
                    "insert_anchor": obj,
                    "replace_phrase": (m.group(1) if m else None),
                    "quote": t[:120],
                }
            )
    return out


GENLOC = re.compile(r"(地址|地点|仓库|路|号|市|区|指定)")

DELIV_LOC = re.compile(
    r"(交货地点|交付地点|送货地点|收货地点|收货地址|交付地址|收件地址|送货至|送至|交货至|交付至|运至|送到|指定地点|甲方指定|乙方指定|仓库|厂区|工地|门店)"
)

PORT = re.compile(r"(在|抵|至|到)[^。；]{0,8}(港|码头|机场|口岸|物流园|仓库|厂区|工地|门店|园区)")


def v8_location(paras: dict[int, str], cid: str) -> list[dict]:
    """地址/收件地点值槽（硬谓词：显式地点槽无值 / 地址另行提供 / 全文无地点信息但有送货义务）。"""
    out = []
    full = _full(paras)
    for pid, t in paras.items():
        if "<table" in t:
            continue
        hit, repl, anchor = False, None, None
        m = re.search(
            r"(收件人|收货人|收货联系人|收件地址|交付地点)[^。；]{0,20}(地址另行提供|地址另行通知|地址待定|地点另行通知|地点另行约定)",
            t,
        )
        if m:
            hit, repl = True, m.group(2)
            anchor = "收件人" if "收件人" in t else ("收货人" if "收货人" in t else "收货联系人")
        mv = re.search(r"(送货|交货|交付货物|交付标的)", t)
        if not hit and mv and not GENLOC.search(full):
            hit, anchor = True, mv.group(1)
        # 送货义务 + 收货联系人 + 全文无"与交货绑定的地点短语" + 段内无港口/仓库类地名
        if (
            not hit
            and mv
            and re.search(r"(收货联系人|收货人|买方收货|需方收货)", t)
            and not DELIV_LOC.search(full)
            and not PORT.search(t)
        ):
            hit, anchor = True, mv.group(1)
        if hit:
            out.append(
                {
                    "contract_id": cid,
                    "pid": pid,
                    "rule": "V8_地址/交付地点",
                    "missing": "收件/交付地点",
                    "slot": "delivery_address",
                    "insert_anchor": anchor,
                    "insert_after": anchor,
                    "replace_phrase": repl,
                    "replace_scope": ("phrase" if repl else None),
                    "quote": t[:120],
                }
            )
    return out


RULES = (
    ("V1", v1_deposit),
    ("V2", v2_fee),
    ("V3", v3_qty),
    ("V4", v4_headcount),
    ("V5", v5_table),
    ("V7", v7_fee_burden),
    ("V8", v8_location),
)


def detect(contract: dict) -> list[dict]:
    cid = contract["contract_id"]
    paras = parse(contract.get("context") or "")
    hits = []
    for _, fn in RULES:
        hits.extend(fn(paras, cid))
    # 同一 pid 去重（多规则命中保留第一个，reason 合并）
    by = {}
    for h in hits:
        k = (h["contract_id"], h["pid"])
        if k not in by:
            by[k] = h
        else:
            by[k]["rule"] += "+" + h["rule"]
            by[k]["missing"] = by[k]["missing"] + ";" + h["missing"]
    # 每条带完整段落（quote 仅短摘要；R11 必须用 quote_full 或重新读合同）
    for k, h in by.items():
        h["quote_full"] = paras.get(h["pid"], "")
    return list(by.values())
