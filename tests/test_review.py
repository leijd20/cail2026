"""Synthetic tests only. No account, model service or competition data required."""

from __future__ import annotations

import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from cail_review import generation, model
from cail_review.__main__ import main
from cail_review.archive import encode, read_draft, write_new
from cail_review.pipeline import finish
from cail_review.rules import duration_review
from cail_review.schema import load_contracts, parse_contract
from examples.make_draft import sample

FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "demo.jsonl"


def simulated_reply(messages, *args, **kwargs):
    data = {
        k: []
        for k in "issues edits items findings missing proposals accept hits rows records candidates groups conflicts facts pairs errors results checks votes answers changes targets mentions observations fields questions details".split()
    }
    if messages[1]["content"].startswith("{"):
        if "段落" in json.loads(messages[1]["content"]):
            data["rows"] = [{"id": 0, "edits": []}]
    else:
        data.update(
            issues=[{"t": "typo", "p": [3]}], edits=[{"p": 3, "old": "生校", "new": "生效"}]
        )
    return {"text": json.dumps(data), "finish_reason": "stop"}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.doc = load_contracts(FIXTURE)[0]
        self.packet = sample(self.doc)

    def test_offline_replay(self):
        with TemporaryDirectory() as temp:
            src = Path(temp) / "draft.zip"
            out = Path(temp) / "result.zip"
            body = encode([self.doc], [self.packet])
            write_new(src, body)
            with (
                patch.object(model, "config", side_effect=AssertionError("Unexpected model call")),
                redirect_stdout(StringIO()),
            ):
                main(["--input", str(FIXTURE), "--output", str(out), "--draft", str(src)])
            self.assertEqual(read_draft(out, [self.doc])["demo"], self.packet)
            self.assertEqual(out.read_bytes(), body)
            with self.assertRaises(FileExistsError):
                write_new(out, b"")
            self.assertEqual(out.read_bytes(), body)

    def test_api_path_with_mock_model(self):
        with (
            patch.object(model, "complete", side_effect=simulated_reply),
            patch.object(generation, "complete", side_effect=simulated_reply),
        ):
            draft = generation.draft(self.doc)
            self.assertEqual(finish(self.doc, draft), self.packet)

    def test_repeated_heading_repair(self):
        headings = [
            "一、名称",
            "二、数量",
            "二、价款",
            "四、交货",
            "五、验收",
            "六、付款",
            "七、附件",
        ]
        body = "".join(f'<p id="{i}">{s}</p>' for i, s in enumerate(headings, 1))
        doc = {**self.doc, "context": body}
        packet = {
            "localization": [dict(contract_id="demo", location=[], error_type=None)],
            "revision": [],
        }
        result = finish(doc, packet)
        self.assertEqual(result["localization"][0]["location"], [[2, 2], [3, 3]])
        self.assertEqual(result["revision"][0]["correct_answer"], "三、价款")
        self.assertEqual(result["revision"][0]["error_types"], ["inconsistency"])

    def test_source_validation(self):
        self.packet["revision"][0]["original_text"] = "无关原文"
        with self.assertRaises(ValueError):
            encode([self.doc], [self.packet])

    def test_label_union(self):
        self.packet["localization"].append(
            dict(contract_id="demo", location=[[3, 3]], error_type="stance")
        )
        with self.assertRaises(ValueError):
            encode([self.doc], [self.packet])

    def test_invalid_intervals(self):
        for location in ([[2, 3], [3, 3]], [[1, 10**12]], [[0, 0]], [[3, 2]], [[True, 1]]):
            with self.subTest(location=location), self.assertRaises(ValueError):
                self.packet["localization"][0]["location"] = location
                encode([self.doc], [self.packet])

    def test_reject_duplicate_paragraphs(self):
        with self.assertRaises(ValueError):
            parse_contract({**self.doc, "context": '<p id="1">一</p><p id="1">二</p>'})

    def test_reject_extra_archive_member(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "input.zip"
            write_new(path, encode([self.doc], [self.packet]))
            with ZipFile(path, "a") as archive:
                archive.writestr("unexpected.txt", "extra")
            with self.assertRaises(ValueError):
                read_draft(path, [self.doc])

    def test_resources(self):
        from cail_review.checks.spelling_sound import pronunciations
        from cail_review.extras import local_edits

        self.assertTrue(duration_review.model())
        self.assertTrue(local_edits.weights())
        self.assertIn("合", pronunciations())

    def test_missing_credentials(self):
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(ValueError):
            model.config()


if __name__ == "__main__":
    unittest.main()
