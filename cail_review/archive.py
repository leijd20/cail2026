"""Load a private draft, or export two validated prediction files deterministically."""

from __future__ import annotations

import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .schema import validate_submission

MEMBERS = {
    "localization": "localization_predictions.jsonl",
    "revision": "revision_predictions.jsonl",
}


def read_draft(path, docs):
    result = {doc["contract_id"]: {"localization": [], "revision": []} for doc in docs}
    with ZipFile(path) as archive:
        if sorted(archive.namelist()) != sorted(MEMBERS.values()):
            raise ValueError("Expected exactly the two prediction files")
        for kind, name in MEMBERS.items():
            for line in archive.read(name).decode("utf-8-sig").splitlines():
                row = json.loads(line)
                result[row["contract_id"]][kind].append(row)
    for d in docs:
        item = result[d["contract_id"]]
        validate_submission([d], item["localization"], item["revision"])
    return result


def encode(docs, packets):
    if len(docs) != len(packets):
        raise ValueError("Unexpected number of predictions")
    rows = {k: [] for k in MEMBERS}
    for d, prediction in zip(docs, packets, strict=True):
        for k in rows:
            if any(r["contract_id"] != d["contract_id"] for r in prediction[k]):
                raise ValueError("Contract order mismatch")
            rows[k].extend(prediction[k])
    validate_submission(docs, rows["localization"], rows["revision"])
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        for k, name in MEMBERS.items():
            member = ZipInfo(name, (2026, 12, 14, 0, 0, 0))
            member.create_system = 0
            body = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows[k]).encode()
            archive.writestr(member, body, compress_type=ZIP_DEFLATED)
    return stream.getvalue()


def write_new(path, body):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as out:
        out.write(body)
