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
import random
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

# transport は (url) -> (status_code, body_bytes) または
# (status_code, body_bytes, headers) を返す関数。
# headers があれば 429 の Retry-After を尊重します。
# テストやモックでは差し替えて、ネットワークなしで動作確認できます。
Transport = Callable[[str], tuple[int, bytes] | tuple[int, bytes, dict[str, str]]]

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class ApiError(Exception):
    """リトライしても解消しない、またはリトライ対象外のAPIエラー。"""

    def __init__(self, status: int | None, message: str) -> None:
        super().__init__(message)
        self.status = status


def urllib_transport(url: str) -> tuple[int, bytes, dict[str, str]]:
    """標準ライブラリでGETする実transport。レスポンスヘッダーも返す。"""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read(), dict(response.headers.items())
    except urllib.error.HTTPError as e:
        headers = dict(e.headers.items()) if e.headers else {}
        return e.code, e.read(), headers
    except urllib.error.URLError as e:
        raise ConnectionError(str(e)) from e


def parse_retry_after(headers: dict[str, str] | None) -> float | None:
    """Retry-Afterヘッダー（秒数形式）を秒数として返す。読めなければNone。"""
    if not headers:
        return None
    for key, value in headers.items():
        if key.lower() == "retry-after":
            try:
                seconds = float(value)
            except (TypeError, ValueError):
                return None
            return min(max(seconds, 0.0), 60.0)
    return None


class ApiClient:
    """リトライ付きAPIクライアント。

    max_retries は「初回失敗後に再試行する回数」で、
    llm-inquiry-classifier 側の classify() と意味を統一しています。
    """

    def __init__(
        self,
        base_url: str,
        transport: Transport = urllib_transport,
        max_retries: int = 3,
        backoff_seconds: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[float], float] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.transport = transport
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.sleep = sleep
        # ジッター: バックオフ上限までの乱数を上乗せし、再試行の集中を避ける
        self.jitter = jitter if jitter is not None else (lambda cap: random.uniform(0, cap))

    def _resolve_url(self, path: str) -> str:
        """相対パスはbase_urlと結合し、絶対URLはそのまま使う。"""
        if path.startswith(("http://", "https://")):
            return path
        return f"{self.base_url}/{path.lstrip('/')}"

    def _wait_seconds(self, attempt: int, headers: dict[str, str] | None) -> float:
        """次回再試行までの待ち時間。Retry-Afterがあればそれを尊重する。"""
        retry_after = parse_retry_after(headers)
        if retry_after is not None:
            return retry_after
        backoff = self.backoff_seconds * (2**attempt)
        return backoff + self.jitter(backoff)

    def get_json(self, path: str) -> dict:
        """GETしてJSON(dict)を返す。429/5xx/ネットワークエラーは再試行する。"""
        url = self._resolve_url(path)
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            headers: dict[str, str] | None = None
            try:
                result = self.transport(url)
                status, body = result[0], result[1]
                if len(result) > 2:
                    headers = result[2]
            except ConnectionError as e:
                last_error = e
                status, body = None, b""

            if status is not None and 200 <= status < 300:
                if not body:
                    return {}
                try:
                    data = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as e:
                    raise ApiError(status, f"レスポンスがJSONではありません: {url}") from e
                if not isinstance(data, dict):
                    raise ApiError(
                        status, f"レスポンスがJSONオブジェクトではありません: {url}"
                    )
                return data

            if status is not None and status not in RETRYABLE_STATUS:
                raise ApiError(status, f"APIエラー status={status}: {url}")

            last_error = ApiError(status, f"一時的なエラー status={status}: {url}")
            if attempt < self.max_retries:
                self.sleep(self._wait_seconds(attempt, headers))

        raise ApiError(
            getattr(last_error, "status", None),
            f"{self.max_retries}回リトライしても取得できませんでした: {url}",
        ) from last_error

    def fetch_all_orders(self, max_pages: int = 100) -> list[dict]:
        """ページネーションを辿って注文を全件取得する。

        nextカーソルの循環と、最大ページ数超過を検出してApiErrorにします。
        """
        orders: list[dict] = []
        path: str | None = "orders"
        visited: set[str] = set()
        for _ in range(max_pages):
            if not path:
                return orders
            url = self._resolve_url(path)
            if url in visited:
                raise ApiError(None, f"ページネーションが循環しています: {url}")
            visited.add(url)
            page = self.get_json(path)
            items = page.get("items", [])
            if not isinstance(items, list):
                raise ApiError(None, f"itemsがリストではありません: {url}")
            orders.extend(items)
            next_path = page.get("next")
            if next_path is not None and not isinstance(next_path, str):
                raise ApiError(None, f"nextが文字列ではありません: {url}")
            path = next_path
        if path:
            raise ApiError(None, f"最大ページ数({max_pages})を超えました")
        return orders


def _parse_amount(value: Any) -> int | None:
    """金額をintとして読む。読めない値・小数・真偽値はNone。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def summarize_by_month_with_skipped(
    orders: list[dict],
) -> tuple[list[dict], int]:
    """注文を月別に集計し、(集計結果, スキップ件数) を返す。

    ordered_at が日付として読めない・amount が数値でないレコードは
    集計から外し、件数を数えます。
    """
    monthly: dict[str, dict[str, int]] = defaultdict(lambda: {"count": 0, "total": 0})
    skipped = 0
    for order in orders:
        if not isinstance(order, dict):
            skipped += 1
            continue
        amount = _parse_amount(order.get("amount"))
        try:
            ordered_at = datetime.fromisoformat(str(order.get("ordered_at", "")))
        except ValueError:
            ordered_at = None
        if amount is None or ordered_at is None:
            skipped += 1
            continue
        month = ordered_at.strftime("%Y-%m")
        monthly[month]["count"] += 1
        monthly[month]["total"] += amount
    rows = [
        {"month": month, "count": v["count"], "total": v["total"]}
        for month, v in sorted(monthly.items())
    ]
    return rows, skipped


def summarize_by_month(orders: list[dict]) -> list[dict]:
    """注文を月別に集計する（不正レコードはスキップ）。"""
    rows, _skipped = summarize_by_month_with_skipped(orders)
    return rows


def write_csv(rows: list[dict], output_path: Path) -> None:
    """月別集計をCSVへ書き出す。"""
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
    use_mock = base_url.rstrip("/") == "https://api.example.com"
    client = ApiClient(base_url, transport=mock_transport if use_mock else urllib_transport)
    try:
        orders = client.fetch_all_orders()
    except ApiError as e:
        print(f"取得に失敗しました: {e}", file=sys.stderr)
        return 1

    rows, skipped = summarize_by_month_with_skipped(orders)
    if skipped:
        print(f"注意: 日付・金額が不正な{skipped}件を集計から除外しました")
    output_path = Path(__file__).resolve().parent / "output" / "monthly_orders.csv"
    write_csv(rows, output_path)
    print(f"取得: {len(orders)}件 / 集計: {len(rows)}か月分")
    for row in rows:
        print(f"{row['month']}: {row['count']}件 / {row['total']:,}円")
    print(f"出力先: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
