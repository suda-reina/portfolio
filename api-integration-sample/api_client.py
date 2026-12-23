"""外部APIから注文データを取得し、月別に集計してCSVへ出力するサンプル。

実務でよくある「APIからデータを取得 → 集計 → Excel/CSVへ転記」の流れを、
APIキー不要のモックモードでそのまま実行できる形にしています。

含む要素:
- リトライ（429 / 5xx / ネットワークエラー時に指数バックオフ）
- エラー処理（4xxはリトライせず即時エラー）
- ページネーション（next カーソルを辿って全件取得）
- 取得データの集計とCSV出力
"""

from __future__ import annotations

import csv
import json
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Callable

# transport は (url) -> (status_code, body_bytes) を返す関数。
# テストやモックでは差し替えて、ネットワークなしで動作確認できます。
Transport = Callable[[str], tuple[int, bytes]]

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class ApiError(Exception):
    """リトライしても解消しない、またはリトライ対象外のAPIエラー。"""

    def __init__(self, status: int | None, message: str) -> None:
        super().__init__(message)
        self.status = status


def urllib_transport(url: str) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except urllib.error.URLError as e:
        raise ConnectionError(str(e)) from e


class ApiClient:
    def __init__(
        self,
        base_url: str,
        transport: Transport = urllib_transport,
        max_retries: int = 3,
        backoff_seconds: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.transport = transport
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.sleep = sleep

    def get_json(self, path: str) -> dict:
        url = f"{self.base_url}/{path.lstrip('/')}"
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                status, body = self.transport(url)
            except ConnectionError as e:
                last_error = e
                status, body = None, b""

            if status == 200:
                try:
                    return json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as e:
                    raise ApiError(status, f"レスポンスがJSONではありません: {url}") from e

            if status is not None and status not in RETRYABLE_STATUS:
                raise ApiError(status, f"APIエラー status={status}: {url}")

            last_error = ApiError(status, f"一時的なエラー status={status}: {url}")
            if attempt < self.max_retries:
                self.sleep(self.backoff_seconds * (2**attempt))

        raise ApiError(
            getattr(last_error, "status", None),
            f"{self.max_retries}回リトライしても取得できませんでした: {url}",
        ) from last_error

    def fetch_all_orders(self) -> list[dict]:
        """ページネーションを辿って注文を全件取得する。"""
        orders: list[dict] = []
        path: str | None = "orders"
        while path:
            page = self.get_json(path)
            orders.extend(page.get("items", []))
            path = page.get("next")
        return orders


def summarize_by_month(orders: list[dict]) -> list[dict]:
    monthly: dict[str, dict] = defaultdict(lambda: {"count": 0, "total": 0})
    for order in orders:
        month = str(order["ordered_at"])[:7]  # YYYY-MM
        monthly[month]["count"] += 1
        monthly[month]["total"] += int(order["amount"])
    return [
        {"month": month, "count": v["count"], "total": v["total"]}
        for month, v in sorted(monthly.items())
    ]


def write_csv(rows: list[dict], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["month", "count", "total"])
        writer.writeheader()
        writer.writerows(rows)


def mock_transport(url: str) -> tuple[int, bytes]:
    """APIキー不要のデモ用モック。2ページ分の架空データを返す。"""
    pages = {
        "https://api.example.com/orders": {
            "items": [
                {"id": 1, "ordered_at": "2026-11-03", "amount": 12000},
                {"id": 2, "ordered_at": "2026-11-18", "amount": 8500},
                {"id": 3, "ordered_at": "2026-12-02", "amount": 15000},
            ],
            "next": "orders?page=2",
        },
        "https://api.example.com/orders?page=2": {
            "items": [
                {"id": 4, "ordered_at": "2026-12-09", "amount": 9800},
                {"id": 5, "ordered_at": "2026-12-15", "amount": 21000},
            ],
            "next": None,
        },
    }
    page = pages.get(url)
    if page is None:
        return 404, b'{"error": "not found"}'
    return 200, json.dumps(page).encode("utf-8")


def main() -> int:
    base_url = sys.argv[1] if len(sys.argv) > 1 else "https://api.example.com"
    use_mock = base_url == "https://api.example.com"
    client = ApiClient(base_url, transport=mock_transport if use_mock else urllib_transport)
    try:
        orders = client.fetch_all_orders()
    except ApiError as e:
        print(f"取得に失敗しました: {e}", file=sys.stderr)
        return 1

    rows = summarize_by_month(orders)
    output_path = Path(__file__).resolve().parent / "output" / "monthly_orders.csv"
    write_csv(rows, output_path)
    print(f"取得: {len(orders)}件 / 集計: {len(rows)}か月分")
    for row in rows:
        print(f"{row['month']}: {row['count']}件 / {row['total']:,}円")
    print(f"出力先: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
