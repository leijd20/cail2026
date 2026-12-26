from __future__ import annotations

import re
from collections import defaultdict

from cail_review.checks.delivery_columns import OPPOSITE, columns, header
from cail_review.rules.rematch import apply_form_changes, indices

MISSING = "missing_element"

PAID = "由收款方在首次付款前书面确认"

CONTACT = "由本方在签约时书面指定"

BILLING = "由受票方在首次开票前书面确认"

AVOID = re.compile(
    r"示例|举例|样例|已废止|已作废|原账户|无需填写|不适用|无需提供|请勿填写|仅供参考|另有约定|已停用"
)

HOLDER = r"(?:户名|开户名称|账户名称|公司全称|单位名称)[:：][^，。；：:]{2,50}"

PHONE = r"(?:联系)?(?:手机|电话)(?:号码)?"

ADDR = r"(?:(?:联系|通讯|文书|邮寄)?送达|联系|通讯|邮寄)?地址"

MAIL = r"(?:电子邮(?:件|箱)|邮箱)"

PERSON = r"(?:联系人|收件人|送达人)"

SIDE = r"(?:[（(]\d+[）)])?[甲乙]方(?:[（(][^()（）]{1,9}[)）])?[:：]?"

GAP = r"(?:_+|【[^】]*】|待填写|待补充)?"


def tight(text):
    return re.sub(r"\s+", "", text)


class Form:
    def __init__(self, pars, draft, marked):
        self.pars = pars
        self.draft = draft
        self.rows = {p: tight(s) for p, s in pars.items()}
        self.marked = marked
        self.edits = {}
        self.add = set()
        self.remove = set()
        self.audit = defaultdict(list)

    def row(self, p):
        return self.rows.get(p, "")

    def block(self, a, b):
        return "\n".join(self.row(q) for q in range(a, b + 1))

    def safe(self, a, b):
        return not any(AVOID.search(self.row(q) + self.draft.get(q, "")) for q in range(a, b + 1))

    def blanks(self, p, count):
        return all(self.rows.get(i) == "" for i in range(p, p + count))

    def put(self, p, text, mode, links, *, mark=True):
        if p not in self.rows or p in self.remove or p in self.edits:
            return
        change = self.draft[p] != text
        extra = mark and p not in self.marked
        if not (change or extra):
            return
        if extra:
            self.add.add(p)
        if change:
            self.edits[p] = text
        self.audit[mode].append(dict(p=p, links=links, edited=change, added=extra))

    def field(self, p, key, mode, links, value=CONTACT):
        if self.rows.get(p) != "":
            return
        old = tight(self.draft[p])
        if old and not re.fullmatch(key + r"[:：]" + GAP, old):
            return
        self.put(p, key + "：" + value, mode, links)

    def clean(self, p, links, mode="heading"):
        if p not in self.rows or p in self.add:
            return
        if p in self.marked:
            self.remove.add(p)
            self.audit[mode].append(dict(p=p, links=links, removed=True))

    def filled(self, p, pattern):
        return bool(
            (p in self.marked or p in self.add)
            and re.match(pattern + r"[:：].+", tight(self.edits.get(p, self.draft.get(p, ""))))
        )

    def paired_columns(self):
        """For parallel tables require equivalent nonempty fields on both sides."""
        headings = [p for p, s in self.pars.items() if header(s)]
        for a, b in zip(headings, headings[1:]):
            if (
                b - a not in range(4, 13)
                or {header(self.pars[a]), header(self.pars[b])} not in OPPOSITE
            ):
                continue
            left, right = columns(self.pars, a), columns(self.pars, b)
            if (
                len(left) != b - a - 1
                or len(right) != len(left)
                or not self.safe(a, b + len(right))
            ):
                continue
            if any(x and y and x != y for (_, x), (_, y) in zip(left, right)):
                continue
            anchors = {x for (_, x), (_, y) in zip(left, right) if x == y and x}
            if len(anchors) < 2:
                continue
            if re.search(
                r"签字|盖章|填写示例|非必填|见附件|选填|另附|已变更",
                self.block(a - 2, b + len(right)),
            ):
                continue
            for first, second in ((left, right), (right, left)):
                present = {v for _, vs in first for v in vs}
                for (p, x), (q, y) in zip(first, second):
                    if (
                        x
                        or len(y) != 1
                        or y[0] in present
                        or y[0] not in {"phone", "email", "contact", "fax", "address", "chat"}
                    ):
                        continue
                    if sum(y[0] in t for _, t in second) != 1:
                        continue
                    peer = re.fullmatch(
                        r"([\u4e00-\u9fff]{2,8})[:：]([^；。:：]{2,70})", self.row(q)
                    )
                    if not peer or re.search(r"【|__|待填|^无$|未提供", peer[2]):
                        continue
                    if any(peer[1] + "：" in tight(self.draft[i]) for i, _ in first if i != p):
                        continue
                    self.field(p, peer[1], "paired_columns", [a, b, q])

    def bank(self, p):
        s = self.row(p).strip("*#")
        # The title and a complete account holder are not two further gaps.
        if not re.search(
            r"(?:收款(?:信息|账户|账号|账户信息|账号信息)|银行账号信息情况|银行账户信息|支付至以下指定账户|接收款项的唯一合法账户)(?:如下)?[：:]?(?:（[^）]{1,15}）)?$",
            s,
        ):
            return
        if not self.safe(p - 1, p + 3) or self.row(p + 4) == "" and p + 4 in self.rows:
            return
        for offset in (1, 2):
            holder = p + offset
            if not re.fullmatch(HOLDER, self.row(holder)):
                continue
            gaps = [q for q in range(p + 1, p + 4) if q != holder]
            if re.search(
                r"代收|另行指定|备选账户|备用账户|多账户|见附件|选填",
                self.block(p - 1, p + 3),
            ):
                continue
            # The other payment row is still present. Reject padding before a
            # complete bank/number pair, including forms with an intervening spacer.
            if sum(self.blanks(i, 1) for i in gaps) == 1:
                q, r = sorted(gaps, key=lambda i: bool(self.row(i)))
                if re.match(r"(?:开户|账号|帐号|银行账号|收款行)", self.row(p + 4)):
                    continue
                if not re.search(r"(?:银行)?[账帐]号[：:]|开户[银行]", tight(self.draft[holder])):
                    if re.fullmatch(r"(?:银行)?[账帐]号[:：][\dXx*×-]{8,27}", self.row(r)):
                        self.field(q, "开户行", "single_bank", [p, holder, r], PAID)
                    if re.fullmatch(r"开户(?:银)?行[:：][^：:。；]{2,40}", self.row(r)):
                        self.field(q, "账号", "single_bank", [p, holder, r], PAID)
                continue
            if not self.blanks(gaps[0], 1) or not self.blanks(gaps[1], 1):
                continue
            if re.match(r"(?:开户|账号|帐号|银行账号|收款行)", self.row(p + 4)):
                continue
            if not (
                set(gaps) <= self.marked
                or "唯一结算账户" in s
                or "账户信息" in s
                or ("收款账户" in s and self.row(holder).startswith("开户名称"))
            ):
                continue
            # Do not replace existing bank details, even if the draft has them on another line.
            if any(
                re.search(r"开户[银行]|账号[：:]|[0-9]{8}", tight(self.draft[i]))
                for i in (p, holder)
            ):
                continue
            if re.search(r"代收|另行指定|备选账户|备用账户|多账户", self.block(p - 2, p + 4)):
                continue
            links = [p, holder, *gaps]
            for q, label in zip(gaps, ("开户行", "账号")):
                self.field(q, label, "bank", links, PAID)
            if self.filled(gaps[0], r"(?:开户行|开户银行)") and self.filled(
                gaps[1], r"(?:银行)?账号"
            ):
                if self.draft[p] == self.pars[p] and re.fullmatch(
                    r"(?:[\d.、（）一二三四]+)?(?:[甲乙]方)?(?:指定)?收款(?:信息|账户信息|账户|账号信息)(?:如下)?[：:]",
                    s,
                ):
                    self.clean(p, links)
                if self.pars[holder] == self.draft[holder]:
                    self.clean(holder, links)
        if (
            self.pars[p] == self.draft[p]
            and re.fullmatch(r"[\d.]*[甲乙]方收款信息如下：", s)
            and re.fullmatch(r"开户行[：:]", self.row(p + 1))
            and re.fullmatch(HOLDER, self.row(p + 2))
            and re.fullmatch(r"账号[：:]", self.row(p + 3))
            and {p + 1, p + 3} <= self.marked
        ):
            self.clean(p, [p + 1, p + 2, p + 3])

    def invoice(self, p):
        if not re.fullmatch(r"(?:[甲乙]方)?(?:开票|发票)信息(?:如下|为)?[：:]", self.row(p)):
            return
        if not self.safe(p - 1, p + 6) or not re.fullmatch(
            r"纳税人识别号[:：][A-Za-z0-9*×]{8,25}", self.row(p + 1)
        ):
            return
        if not re.fullmatch(HOLDER, self.row(p + 2)):
            return
        if (
            self.blanks(p + 3, 4)
            and self.row(p + 7)
            and not re.match("开户|账号|电话|地址", self.row(p + 7))
        ):
            if "发票" not in self.block(p + 7, p + 8) and "发票" not in self.block(p - 2, p - 1):
                return
            for i, key in enumerate(("银行账号", "开户行", "地址", "电话"), 3):
                self.field(p + i, key, "invoice_table", [p, p + 1, p + 2, p + 7], BILLING)
        elif (
            self.blanks(p + 3, 1)
            and re.match("开户行[:：].", self.row(p + 4))
            and re.match("地址[:：].", self.row(p + 5))
            and re.match("电话[:：].", self.row(p + 6))
        ):
            self.field(p + 3, "银行账号", "invoice_account", [p, p + 2, p + 4], BILLING)

    def payment_time(self, p):
        if not re.fullmatch(
            r"(?:[（(][一二三四五六七八九十\d]+[）)])?(?:支付|付款)方式与期限[：:]",
            self.row(p),
        ):
            return
        if not (
            self.blanks(p + 1, 1)
            and re.match(r"支付方式[:：].+", self.row(p + 2))
            and self.safe(p - 1, p + 3)
        ):
            return
        other = "\n".join(tight(self.draft[q]) for q in self.rows if q not in (p, p + 1))
        due = re.search(r"([甲乙]方)未按合同约定在规定时间内支付全部费用", other)
        if (
            not due
            or not re.search("本合同自双方签订之日起生效", other)
            or re.search(
                r"付款期限|支付期限|分期支付|付清|应于.{0,16}(?:缴费|支付(?:全部|服务|会籍|合同))|(?:日内|当日|开卡前).{0,6}(?:缴纳|支付)(?:全部|服务|会籍)",
                other,
            )
        ):
            return
        if self.draft[p + 1].strip():
            return
        self.put(
            p + 1,
            "支付期限：" + due[1] + "应于合同生效当日支付全部服务费。",
            "payment_time",
            [p, p + 2],
        )

    def notice(self, p):
        s = self.row(p)
        if not self.safe(p - 2, p + 4):
            return
        if re.fullmatch(PERSON + r"[:：].{1,40}", s):
            # A single empty phone row between recipient and address. Require
            # either a parallel row for the other side or the agreed SMS route.
            if self.blanks(p + 1, 1) and re.fullmatch(ADDR + r"[:：].{4,}", self.row(p + 2)):
                prev = self.row(p - 1)
                if re.fullmatch(SIDE, prev):
                    who = "甲方" if "甲方" in prev else "乙方"
                    peers = [
                        i
                        for i in (p - 4, p + 4)
                        if re.fullmatch(SIDE, self.row(i - 1))
                        and who not in self.row(i - 1)
                        and re.match(PERSON + r"[:：].", self.row(i))
                        and re.match(ADDR + r"[:：].", self.row(i + 2))
                    ]
                    for q in peers:
                        if not self.safe(q - 1, q + 2) or "送达" not in self.block(
                            min(p, q) - 5, max(p, q) + 2
                        ):
                            continue
                        mirror = bool(
                            re.fullmatch(PHONE + r"[:：][\d*Xx()+\-]{7,}.{0,30}", self.row(q + 1))
                        )
                        paired_sms = self.blanks(q + 1, 1) and "短信" in self.block(
                            min(p, q) - 6, max(p, q) + 5
                        )
                        if mirror or paired_sms:
                            self.field(
                                p + 1,
                                "联系电话",
                                "recipient_phone",
                                [p - 1, p, p + 2, q + 1],
                            )
            if self.blanks(p + 1, 3) and re.fullmatch(SIDE, self.row(p - 1)):
                links = [p - 1, p, p + 4]
                neighbor = self.block(p - 9, p + 10)
                if (
                    "指定邮箱或微信号" in neighbor
                    and "快递" in neighbor
                    and "唯一有效地址" in neighbor
                    and any(
                        self.blanks(q + 1, 3)
                        and re.match(PERSON + r"[:：]", self.row(q))
                        and re.fullmatch(SIDE, self.row(q - 1))
                        and self.row(q - 1) != self.row(p - 1)
                        for q in (p - 5, p + 5)
                    )
                ):
                    for i, k in enumerate(("电子邮箱", "微信号", "文书送达地址"), 1):
                        self.field(p + i, k, "notice_channels", links)
                    if all(self.filled(p + i, k) for i, k in enumerate((MAIL, "微信号", ADDR), 1)):
                        # Discard only a generated suffix consisting exclusively of redundant blanks.
                        t = self.draft[p]
                        if t.startswith(self.pars[p]) and re.fullmatch(
                            r"(?:地址|送达地址)[:：]【[甲乙]方送达地址】邮箱[:：]【[甲乙]方邮箱】微信[:：]【[甲乙]方微信号】",
                            tight(t[len(self.pars[p]) :]),
                        ):
                            self.put(p, self.pars[p], "duplicate_fields", links, mark=False)
                        if self.edits.get(p, t) == self.pars[p]:
                            self.clean(p, links)
                        if self.pars[p - 1] == self.draft[p - 1]:
                            self.clean(p - 1, links)
                        head = min(
                            i for i in (p, p - 5) if re.match(PERSON + r"[:：]", self.row(i))
                        )
                        if (
                            "唯一有效地址：" in self.row(head - 2)
                            and self.draft[head - 2] == self.pars[head - 2]
                        ):
                            self.clean(head - 2, links)
            if self.blanks(p + 1, 3):
                peer = p + 6
                if (
                    re.fullmatch(SIDE, self.row(p - 1))
                    and re.fullmatch(SIDE, self.row(p + 4))
                    and re.fullmatch(HOLDER, self.row(p + 5))
                    and re.match(PERSON + r"[:：]", self.row(peer))
                    and self.safe(p + 4, peer + 3)
                ):
                    kinds = [PHONE, MAIL, ADDR]
                    if all(
                        re.match(k + r"[:：].", self.row(peer + i)) for i, k in enumerate(kinds, 1)
                    ):
                        for i, key in enumerate(("联系电话", "电子邮箱", "文书送达地址"), 1):
                            self.field(p + i, key, "parallel_notice", [p, peer + i])
                        # Retain independently added organization name, remove repeated recipient only.
                        before = self.draft[p - 1].splitlines()
                        if (
                            len(before) == 3
                            and tight(before[0]) == self.row(p - 1)
                            and re.fullmatch(HOLDER, tight(before[1]))
                            and tight(before[2]) == s
                        ):
                            self.put(
                                p - 1,
                                "\n".join(before[:2]),
                                "duplicate_recipient",
                                [p],
                                mark=False,
                            )

        if (
            re.fullmatch(r"[甲乙]方送达方式", s)
            and self.blanks(p + 1, 1)
            and re.match("送达人[:：].", self.row(p + 2))
            and re.match(MAIL + "[:：]", self.row(p + 3))
        ):
            if "司法送达地址" in self.block(p + 4, p + 10):
                self.field(p + 1, "送达地址", "notice_address", [p, p + 2, p + 3])

        if (
            re.fullmatch(PHONE + r"[:：][+\d*Xx-]{7,}", s)
            and self.blanks(p + 1, 1)
            and re.match("传真号码[:：]", self.row(p + 2))
        ):
            if re.match(ADDR + r"[:：]", self.row(p + 3)) and re.search(
                "所列邮箱|列明的对方邮箱|上述邮箱", self.block(p + 3, p + 11)
            ):
                self.field(p + 1, "电子邮箱", "before_fax", [p, p + 2, p + 3])

        if re.fullmatch(SIDE, s):
            extra = (
                self.draft[p][len(self.pars[p]) :] if self.draft[p].startswith(self.pars[p]) else ""
            )
            if re.fullmatch(MAIL + r"[:：](?:【[甲乙]方电子邮箱】|[\w.+-]+@[\w.-]+)", tight(extra)):
                # Only remove an identical repeated address or a placeholder moved to a real row.
                for q in range(p + 1, p + 4):
                    addr = tight(self.draft.get(q, ""))
                    if (
                        re.fullmatch(MAIL + r"[:：].+", addr)
                        and (addr == tight(extra) or ("【" in extra and self.filled(q, MAIL)))
                        and all(self.blanks(j, 1) and j in self.marked for j in range(p + 1, q))
                    ):
                        self.put(p, self.pars[p], "duplicate_email", [q], mark=False)
                        self.clean(p, [q])
                        break
            if (
                self.blanks(p + 1, 2)
                and re.fullmatch(r"[甲乙]方[:：]", s)
                and re.match("[甲乙]方送达地址[:：].", self.row(p - 2))
                and s[0] != self.row(p - 2)[0]
                and re.match("收件人[:：].", self.row(p - 1))
                and self.filled(p + 1, ADDR)
                and self.filled(p + 2, "收件人")
                and re.fullmatch(
                    r"[甲乙]方送达地址[:：]【[甲乙]方送达地址】收件人[:：]【[甲乙]方收件人】联系电话[:：]【[甲乙]方联系电话】",
                    tight(self.draft[p]),
                )
                and "联系电话" not in self.block(p - 2, p + 3)
            ):
                self.put(p, self.pars[p], "duplicate_address", [p + 1, p + 2], mark=False)
                self.clean(p, [p + 1, p + 2])

    def inline(self, p):
        s = self.row(p)
        if not self.safe(p - 1, p + 2):
            return
        # Compare side-specific header information, never copy the other side's identifier.
        if re.fullmatch(
            r"[甲乙]方（[^）]{1,9}）[:：].{2,55}地址[:：].{1,70}邮码[:：]\d{6}电话[:：].{6,24}法定代表人[:：].{2,20}",
            s,
        ):
            t = self.draft[p]
            if re.search("统一社会信用代码|识别号|身份证|自然人|个人|证件号码", s + t):
                return
            for q in (p - 1, p + 1):
                prev = self.row(q)
                if (
                    re.match(
                        r"[甲乙]方（[^）]{1,9}）[:：].+统一社会信用代码[:：][A-Za-z0-9*×]{12,18}地址[:：]",
                        prev,
                    )
                    and prev[0] != s[0]
                    and re.search("公司|合作社|中心|集团|厂", s.split("地址")[0])
                    and not re.search(
                        s[0:2] + r".{0,12}(?:的|单位)?(?:信用代码|统一社会信用代码|纳税人识别号)",
                        self.block(min(self.rows), max(self.rows)),
                    )
                    and len(re.findall(r"地\s*址[：:]", t)) == 1
                ):
                    pos = re.search(r"地\s*址[：:]", t).start()
                    self.put(
                        p,
                        t[:pos].rstrip()
                        + " 统一社会信用代码：以签约时核验的登记证照为准 "
                        + t[pos:],
                        "parallel_identifier",
                        [p, q],
                    )
        if (
            re.fullmatch(
                r"联系人[:：].{1,18}联系电话[:：][\dXx*+-]{7,}传真号码[:：].{4,20}通讯地址[:：].{4,}",
                s,
            )
            and not re.search(r"邮箱|邮件|@", self.draft[p])
            and "列明的对方邮箱" in self.block(p + 1, p + 14)
            and "送达信息" in self.block(p - 5, p)
            and re.fullmatch(SIDE, self.row(p - 1))
            and re.fullmatch(SIDE, self.row(p + 1))
            and self.row(p - 1) != self.row(p + 1)
            and "传真号码" in self.block(p + 2, p + 6)
            and self.draft[p].count("传真号码") == 1
        ):
            self.put(
                p,
                self.draft[p].replace("传真号码", " 电子邮箱：" + CONTACT + " 传真号码", 1),
                "merged_notice",
                [p - 1, p + 1],
            )
        # When both sides declare addresses and mail is an explicit delivery route, check parity.
        if "电子邮件" in s and not re.search("仅限|不使用|不接受|不得采用", s):
            m = re.search(
                r"(?P<a>[甲乙]方)送达地址[：:].{4,75}联系人[：:].{1,16}电话[：:][\dXx*+-]{7,}(?P<b>[甲乙]方)送达地址[：:].{4,75}联系人[：:].{1,16}电话[：:][\dXx*+-]{7,}邮箱[：:][\w.+-]+@[\w.-]+",
                s,
            )
            if m and m["a"] != m["b"]:
                first = m["a"]
                second = m["b"] + "送达地址"
                t = self.draft[p]
                if (
                    t.count(second) == 1
                    and t.count("@") == 1
                    and "邮箱" not in t.split(second)[0]
                    and not any(
                        q != p and re.search(first + r".{0,15}(?:邮箱|@)", v)
                        for q, v in self.rows.items()
                    )
                ):
                    self.put(
                        p,
                        t.replace(second, "邮箱：" + CONTACT + " " + second, 1),
                        "paired_email",
                        [p],
                    )

    def remaining(self, p):
        if p not in self.marked or not self.safe(p - 1, p + 1):
            return
        s = self.row(p)
        t = self.draft[p]
        # Do not replace a concrete destination or rely on the identity of another party.
        if re.fullmatch(
            r"(?:指定)?电子邮箱[：:]【[甲乙]方送达邮箱】(?:；传真[：:]【[甲乙]方送达传真】)?",
            s,
        ):
            who = re.search(r"【([甲乙]方)", s)[1]
            if (
                who not in self.block(p - 3, p - 1)
                or "送达" not in self.block(p - 8, p + 4)
                or re.search(
                    who + r".{0,10}(?:邮箱|传真)[：:][^【\s]",
                    self.block(min(self.rows), max(self.rows)),
                )
            ):
                return
            if tight(t).replace("：待填写", "") == s:
                text = re.sub(
                    "【" + who + r"送达(?:邮箱|传真)(?:：待填写)?】",
                    "由" + who + "在签约时书面指定",
                    t,
                )
                self.put(p, text, "contact_stub", [p])
        if "户名" not in s or not re.search("指定银行账户|收款|指定账户", self.block(p - 1, p)):
            return
        if any(
            re.search("开户行|开户银行|支行|另行指定|已指定银行|收款银行|转付|代收", tight(v))
            for pp in (self.pars, self.draft)
            for v in pp.values()
        ):
            return
        # Only fill the bank of a unique displayed account. Avoid overwriting an
        # independently repaired commercial term elsewhere in a long paragraph.
        if t == self.pars[p] and len(re.findall(r"账\s*号[：:]", t)) == 1:
            anchor = re.search(r"(?:银行)?账\s*号[:：]\s*[0-9Xx*× ]{8,30}(?=[；。;]|收款信息|$)", t)
            if anchor and "【" not in t and re.search(r"户名[:：].{2,40}账号", s):
                end = anchor.end()
                start = anchor.start()
                if "户" in t[:start] and "名" in t[:start] and end > start:
                    prefix = t[:start]
                    separator = "" if prefix.endswith(("；", "，", " ", "\t")) else "；"
                    self.put(
                        p,
                        prefix + separator + "开户行：由收款方在首次付款前书面确认；" + t[start:],
                        "inline_bank",
                        [q for q in (p - 1, p) if q in self.rows],
                    )
        elif (
            re.search("指定银行账户信息如下：户名[:：]?[^；。]{2,32}。$", s)
            and t == self.pars[p]
            and re.search("收款信息统一采用.{0,20}已列.{0,6}指定账户", self.block(p + 1, p + 3))
            and not any(re.search("账号[:：]|[0-9X]{14,}", v) for v in self.rows.values())
        ):
            self.put(
                p,
                t[:-1] + "；开户行及账号由收款方在首次付款前书面确认。",
                "referenced_bank",
                [p],
            )

    def run(self):
        for p in self.rows:
            self.bank(p)
            self.invoice(p)
            self.payment_time(p)
            self.notice(p)
            self.inline(p)
            self.remaining(p)
        self.paired_columns()
        return self


def remove_headings(result, drop):
    if not drop:
        return result
    keep = []
    for row in result["localization"]:
        if row["error_type"] != MISSING:
            keep.append(row)
            continue
        intervals = []
        for a, b in row["location"]:
            left = a
            for p in sorted(i for i in drop if a <= i <= b):
                if left < p:
                    intervals.append([left, p - 1])
                left = p + 1
            if left <= b:
                intervals.append([left, b])
        if intervals:
            keep.append({**row, "location": intervals})
    if not keep:
        return result
    return {**result, "localization": keep}


def apply_blocks(cid, pars, result, *, audit=None, trim=True):
    labels, records = indices(result["localization"], result["revision"])
    current = {p: records.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    marked = {p for p in pars if MISSING in labels.get((cid, p), set())}
    plan = Form(pars, current, marked).run()
    after = apply_form_changes(cid, pars, result, plan.add, plan.edits)
    retained = {row["location"][0][0] for row in after["revision"] if row["location"]}
    # Limit withdrawals to isolated missing labels and untouched source text.
    drop = {
        p for p in plan.remove if trim and labels.get((cid, p)) == {MISSING} and p not in retained
    }
    after = remove_headings(after, drop)
    if audit is not None:
        for key, rows in plan.audit.items():
            changes = [r for r in rows if not r.get("removed") or r["p"] in drop]
            if changes:
                audit[key] = {
                    "changed": sorted({r["p"] for r in changes}),
                    "checks": changes,
                }
    return after
