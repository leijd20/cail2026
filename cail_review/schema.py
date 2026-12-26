from __future__ import annotations

import json
import re
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

from cail_review.base.spans import expand_span

TYPES = ("typo", "inconsistency", "missing_element")

REMATCH_TYPES = (*TYPES, "stance")


def require(condition, message):
    if not condition:
        raise ValueError(message)


class ParagraphParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paragraphs = {}
        self.pid = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "root":
            require(self.pid is None, "root nested in paragraph")
            return
        require(tag == "p" and self.pid is None, "Unsupported/nested paragraph markup")
        values = [v for k, v in attrs if k == "id"]
        require(len(values) == 1 and re.fullmatch(r"[0-9]+", values[0] or ""), "Invalid PID")
        self.pid = int(values[0])
        require(self.pid not in self.paragraphs, "Duplicate PID")
        self.parts = []

    def handle_endtag(self, tag):
        if tag == "root":
            require(self.pid is None, "Unclosed paragraph")
            return
        require(tag == "p" and self.pid is not None, "Unexpected closing tag")
        self.paragraphs[self.pid] = "".join(self.parts)
        self.pid = None

    def handle_startendtag(self, tag, attrs):
        raise ValueError(
            "Self-closing tags unsupported; inspect input rather than silently alter it"
        )

    def handle_data(self, data):
        if self.pid is not None:
            self.parts.append(data)
        else:
            require(not data.strip(), "Text outside paragraph")


def parse_contract(row):
    require(
        isinstance(row, dict)
        and set(row)
        in (
            {"contract_id", "context"},
            {"contract_id", "context", "review_party"},
        ),
        "Expected contract_id/context and optional review_party",
    )
    if "review_party" in row:
        require(
            isinstance(row["review_party"], str) and bool(row["review_party"].strip()),
            "Invalid review_party",
        )
    require(isinstance(row["contract_id"], str) and bool(row["contract_id"]), "Empty contract id")
    require(isinstance(row["context"], str), "context must be string")
    parser = ParagraphParser()
    parser.feed(row["context"])
    parser.close()
    require(parser.pid is None and bool(parser.paragraphs), "No paragraphs or unclosed paragraph")
    return parser.paragraphs


def read_jsonl(path):
    rows = []
    for line_no, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON") from exc
    return rows


def load_contracts(path):
    rows = read_jsonl(path)
    require(bool(rows), "No contracts")
    require(len({r.get("contract_id") for r in rows}) == len(rows), "Duplicate contract id")
    for row in rows:
        parse_contract(row)
    return rows


def intervals(pids):
    result = []
    for pid in sorted(set(pids)):
        if result and pid == result[-1][1] + 1:
            result[-1][1] = pid
        else:
            result.append([pid, pid])
    return result


def expand_location(location, paragraphs):
    ids = expand_span(location, len(paragraphs))
    require(all(i in paragraphs for i in ids), "Unknown PID in interval")
    return ids


def validate_submission(contracts, localization, revisions):
    by_id = {c["contract_id"]: parse_contract(c) for c in contracts}
    require(len(by_id) == len(contracts), "Duplicate contract id")
    allowed_types = {
        c["contract_id"]: REMATCH_TYPES if "review_party" in c else TYPES for c in contracts
    }
    types_by_key = defaultdict(set)
    covered, nulls, groups = set(), set(), set()
    for row in localization:
        require(set(row) == {"contract_id", "location", "error_type"}, "Wrong localization fields")
        cid = row["contract_id"]
        require(cid in by_id, "Unknown contract")
        covered.add(cid)
        if row["error_type"] is None:
            require(row["location"] in ([], None) and cid not in nulls, "Invalid no-error record")
            nulls.add(cid)
            continue
        require(row["error_type"] in allowed_types[cid], "Unknown error type")
        ids = expand_location(row["location"], by_id[cid])
        group = (cid, row["error_type"], tuple(ids))
        require(group not in groups, "Duplicate issue group")
        groups.add(group)
        for pid in ids:
            types_by_key[cid, pid].add(row["error_type"])
    require(covered == set(by_id), "Every contract needs localization or explicit no-error record")
    require(not (nulls & {cid for cid, _ in types_by_key}), "Mixed no-error and error records")
    seen = set()
    for row in revisions:
        require(
            set(row)
            == {"contract_id", "location", "error_types", "original_text", "correct_answer"},
            "Wrong revision fields",
        )
        cid = row["contract_id"]
        require(cid in by_id, "Unknown revision contract")
        ids = expand_location(row["location"], by_id[cid])
        require(len(ids) == 1, "Revision must target one paragraph")
        key = cid, ids[0]
        require(key not in seen, "Duplicate revision")
        seen.add(key)
        ts = row["error_types"]
        require(
            isinstance(ts, list) and all(isinstance(t, str) for t in ts),
            "Invalid revision error_types",
        )
        require(
            len(ts) == len(set(ts)) and bool(ts) and set(ts) == types_by_key[key],
            "Revision types differ from localization union",
        )
        require(row["original_text"] == by_id[cid][ids[0]], "original_text differs from input")
        text = row["correct_answer"]
        if text is None and "stance" in ts:
            continue
        require(
            isinstance(text, str) and (not row["original_text"].strip() or text.strip()),
            "Empty/invalid correct_answer",
        )
        require(not re.search(r"</?\s*(?:p|root)\b", text, re.I), "Tags in revision")
    for (cid, pid), types in types_by_key.items():
        require(
            "stance" not in types or (cid, pid) in seen,
            f"{cid}/{pid}: a located stance risk PID requires a revision record (correct_answer may be null for failure)",
        )
