from __future__ import annotations

import re

from cail_review.rules.notice_periods import MISSING, compact
from cail_review.rules.rematch import apply_form_changes, indices

BANK = "由收款方在首次付款前书面确认"

CONTACT = "由本方在签约时书面指定"

PAYMENT = "首笔付款前由收款方函告"

SIGNING = "签约时书面指定"


def candidates(pars, current, marked):
    blank = {p for p in marked if not pars[p].strip()}
    out = {}
    details = {}
    for p in sorted(blank):
        line = current[p]
        if line == "开户行：" + BANK:
            # Both fields must be empty in the source and exactly the standard
            # wording in the draft. Keep the same designation in the two rows.
            q = next(
                (k for k in (p + 1, p + 2) if k in blank and current[k] == "账号：" + BANK),
                None,
            )
            if q is None:
                continue
            if q == p + 2 and not re.match(r"(?:收款)?户名[：:]", compact(current[p + 1])):
                continue
            if not any(
                re.search("收款|户名|公司全称|单位名称", compact(pars.get(i, "")))
                for i in range(p - 2, q)
            ):
                continue
            out[p] = "开户行：" + PAYMENT
            out[q] = "账号：" + PAYMENT
            details.setdefault("account_pair", {"changed": []})["changed"].extend([p, q])
        elif line in ("联系人：" + CONTACT, "收件人：" + CONTACT):
            # The nearer party heading determines who designates the recipient.
            preceding = next(
                (compact(pars[k]) for k in (p - 1, p - 2) if k in pars and pars[k].strip()),
                "",
            )
            if re.fullmatch(
                r"(?:（\d+）)?[甲乙供需]方(?:（[^（）]{2,8}）|[：:][^。；]{0,45})",
                preceding,
            ):
                out[p] = line.removesuffix(CONTACT) + SIGNING
                details.setdefault("named_contact", {"changed": []})["changed"].append(p)
    return out, details


def apply_concise(cid, pars, result, *, audit=None):
    labels, records = indices(result["localization"], result["revision"])
    current = {p: records.get((cid, p), {}).get("correct_answer") or s for p, s in pars.items()}
    marked = {p for p in pars if MISSING in labels.get((cid, p), set())}
    changes, proof = candidates(pars, current, marked)
    if audit is not None:
        audit.update(proof)
    return apply_form_changes(cid, pars, result, set(), changes)
