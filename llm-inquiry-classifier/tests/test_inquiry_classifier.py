import csv
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from inquiry_classifier import (
    Classification,
    Inquiry,
    LLMClient,
    MockLLMClient,
    classify,
    load_inquiries,
    parse_classification,
    sanitize_cell,
    write_csv,
    write_excel,
)

SAMPLE = Inquiry("1", "2026-12-20 09:12", "架空商事 山田", "請求書の金額について", "明細を送ってください。")


class FakeClient:
    """応答（または例外）を順番に返すテスト用クライアント。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def complete(self, system, user):
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def ok_json(**overrides):
    data = {"category": "請求・支払い", "urgency": "高", "summary": "要約", "reply_draft": "返信案"}
    data.update(overrides)
    return json.dumps(data, ensure_ascii=False)


class TestParse(unittest.TestCase):
    def test_plain_json(self):
        self.assertEqual(parse_classification(ok_json())["category"], "請求・支払い")

    def test_code_fence_and_preamble(self):
        text = "結果はこちらです。\n```json\n" + ok_json() + "\n```"
        self.assertEqual(parse_classification(text)["urgency"], "高")

    def test_unknown_category_becomes_other(self):
        self.assertEqual(parse_classification(ok_json(category="不明"))["category"], "その他")

    def test_no_json_raises(self):
        with self.assertRaises(ValueError):
            parse_classification("分類できませんでした")


class TestClassify(unittest.TestCase):
    def test_mock_mode(self):
        result = classify(SAMPLE, MockLLMClient())
        self.assertEqual(result.category, "請求・支払い")
        self.assertEqual(result.source, "mock")
        self.assertTrue(result.reply_draft)

    def test_retries_on_429_then_succeeds(self):
        client = FakeClient(
            [urllib.error.HTTPError("url", 429, "Too Many", None, None), ok_json()]
        )
        result = classify(SAMPLE, client, sleep=lambda _: None)
        self.assertEqual(result.source, "api")
        self.assertEqual(client.calls, 2)

    def test_no_retry_on_400(self):
        client = FakeClient([urllib.error.HTTPError("url", 400, "Bad Request", None, None)])
        result = classify(SAMPLE, client, sleep=lambda _: None)
        self.assertEqual(result.source, "fallback")
        self.assertEqual(client.calls, 1)

    def test_bad_json_falls_back(self):
        client = FakeClient(["JSONではない応答"] * 3)
        result = classify(SAMPLE, client, sleep=lambda _: None)
        self.assertEqual(result.source, "fallback")
        self.assertIn("要手動確認", result.summary)


class TestMalformedResponses(unittest.TestCase):
    def test_list_json_falls_back(self):
        client = FakeClient(["[" + ok_json() + "]"] * 3)
        result = classify(SAMPLE, client, sleep=lambda _: None)
        self.assertEqual(result.source, "fallback")
        self.assertTrue(result.error)

    def test_non_string_response_falls_back(self):
        client = FakeClient([None] * 3)
        result = classify(SAMPLE, client, sleep=lambda _: None)
        self.assertEqual(result.source, "fallback")
        self.assertTrue(result.error)

    def test_client_raising_index_error_falls_back(self):
        client = FakeClient([IndexError("list index out of range")] * 3)
        result = classify(SAMPLE, client, sleep=lambda _: None)
        self.assertEqual(result.source, "fallback")

    def _complete_with_payload(self, payload: dict):
        client = LLMClient(api_key="test", base_url="https://example.invalid/v1", model="m")
        fake_response = io.BytesIO(json.dumps(payload).encode("utf-8"))
        fake_response.__enter__ = lambda s: s
        fake_response.__exit__ = lambda s, *a: False
        with patch(
            "inquiry_classifier.urllib.request.urlopen", return_value=fake_response
        ):
            return client.complete("system", "user")

    def test_empty_choices_raises_value_error(self):
        with self.assertRaises(ValueError):
            self._complete_with_payload({"choices": []})

    def test_none_content_raises_value_error(self):
        with self.assertRaises(ValueError):
            self._complete_with_payload(
                {"choices": [{"message": {"content": None}}]}
            )


class TestOutput(unittest.TestCase):
    def test_sanitize_cell(self):
        for dangerous in ("=SUM(A1:A2)", "+1+1", "-1+1", "@SUM(A1)", "\t=x", "\r=x"):
            self.assertEqual(sanitize_cell(dangerous), "'" + dangerous)
        self.assertEqual(sanitize_cell("通常の件名"), "通常の件名")

    def test_csv_has_error_column_and_sanitizes(self):
        inquiry = Inquiry("1", "2026-12-20 09:12", "=悪意のある差出人", "=SUM(A1:A2)", "本文")
        result = Classification(
            inquiry=inquiry, source="fallback", error="応答形式が想定外です"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            write_csv([result], path)
            rows = list(csv.reader(path.open(encoding="utf-8-sig")))
        self.assertEqual(rows[0][-1], "エラー")
        self.assertEqual(rows[1][2], "'=悪意のある差出人")
        self.assertEqual(rows[1][3], "'=SUM(A1:A2)")
        self.assertEqual(rows[1][-1], "応答形式が想定外です")

    def test_excel_has_error_column_and_sanitizes(self):
        from openpyxl import load_workbook

        inquiry = Inquiry("1", "2026-12-20 09:12", "差出人", "@SUM(A1)", "本文")
        result = Classification(
            inquiry=inquiry, source="fallback", error="応答形式が想定外です"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.xlsx"
            write_excel([result], path)
            ws = load_workbook(path).active
        self.assertEqual(ws.cell(row=1, column=10).value, "エラー")
        self.assertEqual(ws.cell(row=2, column=4).value, "'@SUM(A1)")
        self.assertEqual(ws.cell(row=2, column=10).value, "応答形式が想定外です")


class TestSampleData(unittest.TestCase):
    def test_loads_ten_inquiries(self):
        path = Path(__file__).parent.parent / "sample_data" / "inquiries.csv"
        inquiries = load_inquiries(path)
        self.assertEqual(len(inquiries), 10)

    def test_all_classified_by_mock(self):
        path = Path(__file__).parent.parent / "sample_data" / "inquiries.csv"
        results = [classify(i, MockLLMClient()) for i in load_inquiries(path)]
        self.assertTrue(all(r.source == "mock" for r in results))
        self.assertTrue(any(r.urgency == "高" for r in results))


if __name__ == "__main__":
    unittest.main()


class TestCsvLoading(unittest.TestCase):
    HEADER = "id,received_at,sender,subject,body\n"

    def _load_bytes(self, data: bytes):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inquiries.csv"
            path.write_bytes(data)
            return load_inquiries(path)

    def test_cp932_csv_is_read(self):
        text = self.HEADER + "1,2026-12-20,山田,請求について,明細をください\n"
        inquiries = self._load_bytes(text.encode("cp932"))
        self.assertEqual(inquiries[0].subject, "請求について")

    def test_header_only_csv_is_empty(self):
        self.assertEqual(self._load_bytes(self.HEADER.encode()), [])

    def test_empty_csv_reports_missing_columns(self):
        with self.assertRaises(ValueError) as ctx:
            self._load_bytes(b"")
        self.assertIn("必須列が不足", str(ctx.exception))

    def test_missing_column_is_named(self):
        with self.assertRaises(ValueError) as ctx:
            self._load_bytes(b"id,subject\n1,hello\n")
        self.assertIn("body", str(ctx.exception))

    def test_extra_columns_are_ignored(self):
        text = self.HEADER.rstrip("\n") + ",memo\n1,2026-12-20,山田,件名,本文,備考\n"
        inquiries = self._load_bytes(text.encode("utf-8"))
        self.assertEqual(len(inquiries), 1)
        self.assertEqual(inquiries[0].body, "本文")


class TestBackoff(unittest.TestCase):
    def test_backoff_intervals_double_and_retry_count(self):
        sleeps = []
        client = FakeClient(["JSONではない応答"] * 4)
        result = classify(
            SAMPLE, client, sleep=sleeps.append, jitter=lambda cap: 0
        )
        self.assertEqual(result.source, "fallback")
        # max_retries=3 は「初回+3回再試行」
        self.assertEqual(client.calls, 4)
        self.assertEqual(sleeps, [1.0, 2.0, 4.0])

    def test_retry_after_header_is_respected(self):
        sleeps = []
        error = urllib.error.HTTPError(
            "url", 429, "Too Many", {"Retry-After": "2.5"}, None
        )
        client = FakeClient([error, ok_json()])
        result = classify(
            SAMPLE, client, sleep=sleeps.append, jitter=lambda cap: 0
        )
        self.assertEqual(result.source, "api")
        self.assertEqual(sleeps, [2.5])
