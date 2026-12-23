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


def page_transport(pages):
    def transport(url):
        status, payload = pages[url]
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, body

    return transport


class PaginationRobustnessTest(unittest.TestCase):
    def test_absolute_next_url_is_used_as_is(self):
        transport = page_transport(
            {
                "https://api.example.com/orders": (
                    200,
                    {"items": [{"id": 1}], "next": "https://api.example.com/orders?page=2"},
                ),
                "https://api.example.com/orders?page=2": (
                    200,
                    {"items": [{"id": 2}], "next": None},
                ),
            }
        )
        orders = make_client(transport).fetch_all_orders()
        self.assertEqual([o["id"] for o in orders], [1, 2])

    def test_pagination_cycle_raises(self):
        transport = page_transport(
            {
                "https://api.example.com/orders": (
                    200,
                    {"items": [], "next": "orders?page=2"},
                ),
                "https://api.example.com/orders?page=2": (
                    200,
                    {"items": [], "next": "orders"},
                ),
            }
        )
        with self.assertRaises(ApiError):
            make_client(transport).fetch_all_orders()

    def test_max_pages_raises(self):
        def transport(url):
            page = int(url.rsplit("=", 1)[-1]) if "=" in url else 1
            return 200, json.dumps(
                {"items": [], "next": f"orders?page={page + 1}"}
            ).encode()

        with self.assertRaises(ApiError):
            make_client(transport).fetch_all_orders(max_pages=3)

    def test_list_response_raises_api_error(self):
        transport = page_transport(
            {"https://api.example.com/orders": (200, b"[1, 2, 3]")}
        )
        with self.assertRaises(ApiError):
            make_client(transport).get_json("orders")

    def test_invalid_json_raises_api_error(self):
        transport = page_transport(
            {"https://api.example.com/orders": (200, b"not json")}
        )
        with self.assertRaises(ApiError):
            make_client(transport).get_json("orders")

    def test_201_and_204_are_success(self):
        transport = page_transport(
            {"https://api.example.com/orders": (201, {"items": [], "next": None})}
        )
        self.assertEqual(make_client(transport).get_json("orders")["items"], [])
        transport = page_transport({"https://api.example.com/orders": (204, b"")})
        self.assertEqual(make_client(transport).get_json("orders"), {})


class BackoffTest(unittest.TestCase):
    def test_backoff_intervals_double(self):
        sleeps = []
        client = ApiClient(
            "https://api.example.com",
            transport=lambda url: (500, b"{}"),
            max_retries=3,
            backoff_seconds=0.5,
            sleep=sleeps.append,
            jitter=lambda cap: 0,
        )
        with self.assertRaises(ApiError):
            client.get_json("orders")
        self.assertEqual(sleeps, [0.5, 1.0, 2.0])

    def test_jitter_is_added(self):
        sleeps = []
        client = ApiClient(
            "https://api.example.com",
            transport=lambda url: (500, b"{}"),
            max_retries=1,
            backoff_seconds=0.5,
            sleep=sleeps.append,
            jitter=lambda cap: cap,
        )
        with self.assertRaises(ApiError):
            client.get_json("orders")
        self.assertEqual(sleeps, [1.0])

    def test_retry_after_header_is_respected(self):
        sleeps = []
        calls = {"count": 0}

        def transport(url):
            calls["count"] += 1
            if calls["count"] == 1:
                return 429, b"{}", {"Retry-After": "2.5"}
            return 200, json.dumps({"items": [], "next": None}).encode(), {}

        client = ApiClient(
            "https://api.example.com",
            transport=transport,
            max_retries=3,
            backoff_seconds=0.5,
            sleep=sleeps.append,
            jitter=lambda cap: 0,
        )
        client.get_json("orders")
        self.assertEqual(sleeps, [2.5])


class SummarizeRobustnessTest(unittest.TestCase):
    def test_invalid_records_are_skipped_and_counted(self):
        from api_client import summarize_by_month_with_skipped

        orders = [
            {"ordered_at": "2026-12-01", "amount": 1000},
            {"ordered_at": "2026-13-01", "amount": 1000},
            {"ordered_at": "2026-12-02", "amount": "1,000"},
            {"ordered_at": "2026-12-03"},
            {"amount": 500},
            "not-a-dict",
        ]
        rows, skipped = summarize_by_month_with_skipped(orders)
        self.assertEqual(rows, [{"month": "2026-12", "count": 1, "total": 1000}])
        self.assertEqual(skipped, 5)
