import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api_client import ApiClient, ApiError, mock_transport, summarize_by_month


def make_client(transport):
    return ApiClient(
        "https://api.example.com",
        transport=transport,
        max_retries=3,
        backoff_seconds=0.01,
        sleep=lambda _: None,
    )


class RetryTest(unittest.TestCase):
    def test_retries_on_500_then_succeeds(self):
        calls = {"count": 0}

        def flaky(url):
            calls["count"] += 1
            if calls["count"] < 3:
                return 500, b"{}"
            return 200, json.dumps({"items": [], "next": None}).encode()

        result = make_client(flaky).get_json("orders")
        self.assertEqual(result["items"], [])
        self.assertEqual(calls["count"], 3)

    def test_retries_on_network_error(self):
        calls = {"count": 0}

        def flaky(url):
            calls["count"] += 1
            if calls["count"] == 1:
                raise ConnectionError("timeout")
            return 200, json.dumps({"items": [], "next": None}).encode()

        make_client(flaky).get_json("orders")
        self.assertEqual(calls["count"], 2)

    def test_gives_up_after_max_retries(self):
        def always_500(url):
            return 500, b"{}"

        with self.assertRaises(ApiError):
            make_client(always_500).get_json("orders")

    def test_404_is_not_retried(self):
        calls = {"count": 0}

        def not_found(url):
            calls["count"] += 1
            return 404, b"{}"

        with self.assertRaises(ApiError) as ctx:
            make_client(not_found).get_json("orders")
        self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(calls["count"], 1)


class PaginationAndSummaryTest(unittest.TestCase):
    def test_fetch_all_orders_follows_pages(self):
        orders = make_client(mock_transport).fetch_all_orders()
        self.assertEqual(len(orders), 5)

    def test_summarize_by_month(self):
        orders = make_client(mock_transport).fetch_all_orders()
        rows = summarize_by_month(orders)
        self.assertEqual(
            rows,
            [
                {"month": "2026-11", "count": 2, "total": 20500},
                {"month": "2026-12", "count": 3, "total": 45800},
            ],
        )


if __name__ == "__main__":
    unittest.main()
