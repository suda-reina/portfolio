"""問い合わせメールをLLM APIで分類・要約し、CSV/Excelに記録するツール。

デフォルトはモックモード（APIキー不要）でそのまま動きます。
環境変数 LLM_API_KEY が設定されている場合のみ、実APIを呼び出します。

使い方:
    python inquiry_classifier.py                      # モックモード
    LLM_API_KEY=xxxx python inquiry_classifier.py     # 実APIモード
"""

from __future__ import annotations

import csv
import io
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

CATEGORIES = ["請求・支払い", "障害・不具合", "使い方の質問", "見積・契約", "要望", "その他"]
URGENCIES = ["高", "中", "低"]
REQUIRED_COLUMNS = ("id", "received_at", "sender", "subject", "body")


def sanitize_cell(value: Any) -> Any:
    """Excel/CSVで数式として解釈されうる文字列を無害化する（数式インジェクション対策）。"""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def sanitize_row(values: list[Any]) -> list[Any]:
    """行の全セルに数式インジェクション対策を適用する。"""
    return [sanitize_cell(v) for v in values]

SYSTEM_PROMPT = (
    "あなたは問い合わせ対応の担当者です。次の問い合わせメールを読み、"
    "JSONだけを返してください（説明文は不要です）。\n"
    f'{{"category": "{"/".join(CATEGORIES)} のいずれか", '
    f'"urgency": "{"/".join(URGENCIES)} のいずれか", '
    '"summary": "50字以内の要約", '
    '"reply_draft": "丁寧な返信案の下書き（200字程度）"}'
)


@dataclass
class Inquiry:
    id: str
    received_at: str
    sender: str
    subject: str
    body: str


@dataclass
class Classification:
    inquiry: Inquiry
    category: str = "その他"
    urgency: str = "中"
    summary: str = ""
    reply_draft: str = ""
    source: str = "mock"  # mock / api / fallback
    error: str = field(default="")


class LLMClientProtocol(Protocol):
    """classify() が必要とする最小インターフェース（実API/モック共通）。"""

    def complete(self, system: str, user: str) -> str:
        """system/userプロンプトを渡し、応答テキストを返す。"""
        ...


def parse_retry_after(headers: Any) -> float | None:
    """Retry-Afterヘッダー（秒数形式）を秒数として返す。読めなければNone。"""
    if headers is None:
        return None
    try:
        value = headers.get("Retry-After")
    except AttributeError:
        return None
    if value is None:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return min(max(seconds, 0.0), 60.0)


# ---------------------------------------------------------------------------
# LLMクライアント（ベンダー非依存の抽象化）
# ---------------------------------------------------------------------------
class LLMClient:
    """chat completions 形式のAPIを叩く最小クライアント。

    OpenAI互換のエンドポイントを想定していますが、URL・モデル名は
    環境変数で差し替えられるため、特定ベンダーに固定されません。
    """

    def __init__(
        self, api_key: str, base_url: str, model: str, timeout: float = 30.0
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "LLMClient | None":
        api_key = os.environ.get("LLM_API_KEY")
        if not api_key:
            return None
        return cls(
            api_key=api_key,
            base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
            model=os.environ.get("LLM_MODEL", "gpt-4o-mini"),
        )

    def complete(self, system: str, user: str) -> str:
        """1回のAPI呼び出し。失敗時は例外を送出する（リトライは呼び出し側）。"""
        payload = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        # 応答構造が想定外でも全体を止めないよう、ValueErrorに変換する
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"LLM応答の形式が想定外です: {data!r:.200}") from exc
        if not isinstance(content, str):
            raise ValueError(f"LLM応答のcontentが文字列ではありません: {content!r:.200}")
        return content


class MockLLMClient:
    """APIキーなしで動かすためのモック。キーワードで分類する簡易ルール。"""

    RULES = [
        ("請求・支払い", ["請求", "引き落とし", "返金", "支払い", "明細"]),
        ("障害・不具合", ["ログインできません", "エラー", "止まって", "届いていません", "遅れ"]),
        ("使い方の質問", ["教えてください", "手順", "マニュアル", "分かりません", "忘れました"]),
        ("見積・契約", ["見積", "契約", "更新"]),
        ("要望", ["要望", "機能があると", "検討してもらえ"]),
    ]
    URGENT_WORDS = ["至急", "すぐに", "困っています", "止まっています"]
    LOW_WORDS = ["急ぎではありません", "お礼", "ありがとう"]

    def complete(self, system: str, user: str) -> str:
        category = "その他"
        for name, keywords in self.RULES:
            if any(word in user for word in keywords):
                category = name
                break
        if any(word in user for word in self.URGENT_WORDS):
            urgency = "高"
        elif any(word in user for word in self.LOW_WORDS):
            urgency = "低"
        else:
            urgency = "中"
        subject = ""
        match = re.search(r"件名: (.+)", user)
        if match:
            subject = match.group(1).strip()
        return json.dumps(
            {
                "category": category,
                "urgency": urgency,
                "summary": f"「{subject}」に関する{category}の問い合わせ",
                "reply_draft": (
                    "お問い合わせありがとうございます。内容を確認のうえ、"
                    "担当者より改めてご連絡いたします。今しばらくお待ちください。"
                ),
            },
            ensure_ascii=False,
        )


# ---------------------------------------------------------------------------
# 分類処理（リトライ・フォールバック付き）
# ---------------------------------------------------------------------------
def parse_classification(text: str) -> dict:
    """LLMの応答からJSONを取り出す。コードフェンス付きでも読める。"""
    if not isinstance(text, str):
        raise ValueError(f"LLM応答が文字列ではありません: {text!r:.100}")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    if cleaned.startswith("["):
        raise ValueError(f"LLM応答のJSONがオブジェクトではありません: {text[:100]}")
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not match:
        raise ValueError(f"JSONが見つかりません: {text[:100]}")
    data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError(f"LLM応答のJSONがオブジェクトではありません: {data!r:.100}")
    if data.get("category") not in CATEGORIES:
        data["category"] = "その他"
    if data.get("urgency") not in URGENCIES:
        data["urgency"] = "中"
    return data


def classify(
    inquiry: Inquiry,
    client: LLMClientProtocol,
    max_retries: int = 3,
    backoff_seconds: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
    jitter: Callable[[float], float] | None = None,
) -> Classification:
    """1件を分類する。429/5xx/ネットワークエラーは指数バックオフで再試行し、
    最終的に失敗した場合はフォールバック（要手動確認）として記録する。

    max_retries は「初回失敗後に再試行する回数」で、
    api-integration-sample 側の ApiClient と意味を統一しています。
    429でRetry-Afterヘッダーがあれば、その秒数を尊重します。
    """
    if jitter is None:
        jitter = lambda cap: random.uniform(0, cap)  # noqa: E731
    user_prompt = f"件名: {inquiry.subject}\n差出人: {inquiry.sender}\n本文: {inquiry.body}"
    is_mock = isinstance(client, MockLLMClient)
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        retry_after: float | None = None
        try:
            raw = client.complete(SYSTEM_PROMPT, user_prompt)
            data = parse_classification(raw)
            return Classification(
                inquiry=inquiry,
                category=data["category"],
                urgency=data["urgency"],
                summary=str(data.get("summary", "")),
                reply_draft=str(data.get("reply_draft", "")),
                source="mock" if is_mock else "api",
            )
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in (429,) and exc.code < 500:
                break  # 4xxはリトライしても直らない
            if exc.code == 429:
                retry_after = parse_retry_after(exc.headers)
        except (
            urllib.error.URLError,
            TimeoutError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ) as exc:
            last_error = exc
        if attempt < max_retries:
            if retry_after is not None:
                sleep(retry_after)
            else:
                backoff = backoff_seconds * (2**attempt)
                sleep(backoff + jitter(backoff))

    return Classification(
        inquiry=inquiry,
        category="その他",
        urgency="中",
        summary="（自動分類に失敗。要手動確認）",
        reply_draft="",
        source="fallback",
        error=str(last_error),
    )


# ---------------------------------------------------------------------------
# 入出力
# ---------------------------------------------------------------------------
def load_inquiries(path: Path) -> list[Inquiry]:
    """問い合わせCSVを読み込む。UTF-8を優先し、失敗したらcp932で再試行する。

    必須列が不足している場合は、不足列を明示したValueErrorを送出します。
    余分な列は無視します。
    """
    raw_bytes = path.read_bytes()
    text: str | None = None
    for encoding in ("utf-8-sig", "cp932"):
        try:
            text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(
            f"CSVの文字コードを判別できませんでした（UTF-8 / Shift_JIS）: {path}"
        )

    reader = csv.DictReader(io.StringIO(text))
    fieldnames = [name.strip() for name in (reader.fieldnames or []) if name]
    missing = [c for c in REQUIRED_COLUMNS if c not in fieldnames]
    if missing:
        raise ValueError(f"CSVに必須列が不足しています: {', '.join(missing)}")

    return [
        Inquiry(**{column: (row.get(column) or "") for column in REQUIRED_COLUMNS})
        for row in reader
    ]


def write_csv(results: list[Classification], path: Path) -> None:
    """分類結果をCSVへ書き出す（数式インジェクション対策済み）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(sanitize_row(
            ["id", "受信日時", "差出人", "件名", "カテゴリ", "緊急度", "要約", "返信案", "判定元", "エラー"]
        ))
        for r in results:
            writer.writerow(sanitize_row(
                [r.inquiry.id, r.inquiry.received_at, r.inquiry.sender, r.inquiry.subject,
                 r.category, r.urgency, r.summary, r.reply_draft, r.source, r.error]
            ))


def write_excel(results: list[Classification], path: Path) -> None:
    """分類結果をExcelへ書き出す（緊急度で色分け、数式対策済み）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "問い合わせ一覧"
    headers = ["id", "受信日時", "差出人", "件名", "カテゴリ", "緊急度", "要約", "返信案", "判定元", "エラー"]
    widths = [6, 18, 20, 28, 16, 10, 44, 60, 10, 40]
    for col, (header, width) in enumerate(zip(headers, widths), start=1):
        cell = ws.cell(row=1, column=col, value=sanitize_cell(header))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="4472C4")
        ws.column_dimensions[get_column_letter(col)].width = width
    urgency_fill = {"高": "FCE4E4", "中": "FFF4D6", "低": "E6F4EA"}
    for row, r in enumerate(results, start=2):
        values = [r.inquiry.id, r.inquiry.received_at, r.inquiry.sender, r.inquiry.subject,
                  r.category, r.urgency, r.summary, r.reply_draft, r.source, r.error]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=sanitize_cell(value))
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=row, column=6).fill = PatternFill("solid", fgColor=urgency_fill[r.urgency])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    wb.save(path)


def main() -> int:
    """サンプルCSVを分類し、CSV/Excelへ出力する。"""
    base = Path(__file__).parent
    try:
        inquiries = load_inquiries(base / "sample_data" / "inquiries.csv")
    except (OSError, ValueError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1

    client = LLMClient.from_env()
    mode = "実API" if client else "モック"
    if client is None:
        client = MockLLMClient()

    results = [classify(inquiry, client) for inquiry in inquiries]

    csv_path = base / "output" / "classified_inquiries.csv"
    xlsx_path = base / "output" / "classified_inquiries.xlsx"
    write_csv(results, csv_path)
    write_excel(results, xlsx_path)

    print(f"モード: {mode} / 分類: {len(results)}件")
    for r in results:
        print(f"[{r.urgency}] {r.category:<10} {r.inquiry.subject}（{r.inquiry.sender}）")
    print(f"出力先: {csv_path.relative_to(base)} / {xlsx_path.relative_to(base)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
