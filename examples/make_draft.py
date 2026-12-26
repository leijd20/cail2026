"""Create a synthetic intermediate archive for the offline demo, without a model."""

from pathlib import Path

from cail_review.archive import encode, write_new
from cail_review.schema import load_contracts, parse_contract


def sample(doc):
    cid = doc["contract_id"]
    text = parse_contract(doc)[3]
    return {
        "localization": [{"contract_id": cid, "location": [[3, 3]], "error_type": "typo"}],
        "revision": [
            {
                "contract_id": cid,
                "location": [[3, 3]],
                "original_text": text,
                "error_types": ["typo"],
                "correct_answer": text.replace("生校", "生效"),
            }
        ],
    }


if __name__ == "__main__":
    docs = load_contracts(Path(__file__).with_name("demo.jsonl"))
    write_new("output/example-draft.zip", encode(docs, [sample(docs[0])]))
