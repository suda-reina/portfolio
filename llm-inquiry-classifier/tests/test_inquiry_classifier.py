import json
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from inquiry_classifier import (
    Inquiry,
    MockLLMClient,
    classify,
    load_inquiries,
    parse_classification,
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
