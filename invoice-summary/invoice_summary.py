"""請求書CSVを読み込み、月次集計レポート（Excel）を自動生成するサンプル。

ポートフォリオ用の架空データで動作します。
実務では、入力CSVの列名や集計ルールを依頼内容に合わせて調整します。
"""

from __future__ import annotations

import csv
import io
import sys
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

HEADER_FILL = PatternFill("solid", fgColor="2F5597")
HEADER_FONT = Font(color="FFFFFF", bold=True)
TITLE_FONT = Font(size=14, bold=True, color="2F5597")
MONEY_FORMAT = '#,##0"円"'
ALLOWED_STATUSES = ("入金済", "未入金")
REQUIRED_COLUMNS = (
    "invoice_no",
    "issue_date",
    "client",
    "category",
    "amount_excl_tax",
    "tax_rate",
    "status",
)


def sanitize_cell(value: Any) -> Any:
    """Excelで数式として解釈されうる文字列を無害化する（数式インジェクション対策）。"""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def sanitize_row(values: list[Any]) -> list[Any]:
    """行の全セルに数式インジェクション対策を適用する。"""
    return [sanitize_cell(v) for v in values]


def read_csv_rows(csv_path: Path) -> list[dict[str, str]]:
    """CSVを読み込む。UTF-8を優先し、失敗したらShift_JIS(cp932)で再試行する。

    Excelで保存したCSVはcp932が多いため、両対応にしています。
    必須列が不足している場合は、不足列を明示したValueErrorを送出します。
    余分な列は無視します。
    """
    raw_bytes = csv_path.read_bytes()
    text: str | None = None
    for encoding in ("utf-8-sig", "cp932"):
        try:
            text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(
            f"CSVの文字コードを判別できませんでした（UTF-8 / Shift_JIS）: {csv_path}"
        )

    reader = csv.DictReader(io.StringIO(text))
    fieldnames = [name.strip() for name in (reader.fieldnames or []) if name]
    missing = [c for c in REQUIRED_COLUMNS if c not in fieldnames]
    if missing:
        raise ValueError(f"CSVに必須列が不足しています: {', '.join(missing)}")

    rows: list[dict[str, str]] = []
    for raw in reader:
        rows.append(
            {
                column: (raw.get(column) or "")
                for column in REQUIRED_COLUMNS
            }
        )
    return rows


def parse_rows(csv_path: Path) -> tuple[list[dict], list[dict]]:
    """CSVを解析し、正常行とエラー行（行番号・理由付き）を返す。"""
    rows: list[dict] = []
    errors: list[dict] = []
    seen_invoice_numbers: set[str] = set()

    for line_no, raw in enumerate(read_csv_rows(csv_path), start=2):
        invoice_no = (raw.get("invoice_no") or "").strip()
        reasons: list[str] = []

        if not invoice_no:
            reasons.append("請求書番号が空です")
        elif invoice_no in seen_invoice_numbers:
            reasons.append("請求書番号が重複しています")
        seen_invoice_numbers.add(invoice_no)

        try:
            issue_date = datetime.strptime(
                (raw.get("issue_date") or "").strip(), "%Y-%m-%d"
            ).date()
        except ValueError:
            issue_date = None
            reasons.append("発行日が YYYY-MM-DD 形式ではありません")

        client = (raw.get("client") or "").strip()
        if not client:
            reasons.append("取引先名が空です")

        status = (raw.get("status") or "").strip()
        if status not in ALLOWED_STATUSES:
            reasons.append(
                f"入金状況は {'／'.join(ALLOWED_STATUSES)} のいずれかで入力してください"
            )

        try:
            amount_excl_tax = int((raw.get("amount_excl_tax") or "").strip())
            if amount_excl_tax < 0:
                reasons.append("税抜金額は0以上で入力してください")
        except ValueError:
            amount_excl_tax = None
            reasons.append("税抜金額が数値ではありません")

        try:
            tax_rate = Decimal((raw.get("tax_rate") or "").strip())
            if not tax_rate.is_finite() or not (Decimal(0) <= tax_rate <= Decimal(1)):
                reasons.append("税率は0〜1の範囲で入力してください（例: 0.10）")
        except InvalidOperation:
            tax_rate = None
            reasons.append("税率が数値ではありません")

        if reasons:
            errors.append(
                {
                    "line": line_no,
                    "invoice_no": invoice_no,
                    "reason": " / ".join(reasons),
                }
            )
            continue

        # 金額計算はDecimalで行い、端数は四捨五入（ROUND_HALF_UP）する
        tax = int(
            (Decimal(amount_excl_tax) * tax_rate).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        rows.append(
            {
                "invoice_no": invoice_no,
                "issue_date": issue_date,
                "month": issue_date.strftime("%Y-%m"),
                "client": client,
                "category": (raw.get("category") or "").strip(),
                "amount_excl_tax": amount_excl_tax,
                "tax": tax,
                "amount_incl_tax": amount_excl_tax + tax,
                "status": status,
            }
        )

    rows.sort(key=lambda r: (r["issue_date"], r["invoice_no"]))
    return rows, errors


def style_header(ws: Worksheet, row: int, columns: int) -> None:
    """ヘッダー行に塗り・文字色・中央寄せを適用する。"""
    for col in range(1, columns + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")


def set_widths(ws: Worksheet, widths: list[int]) -> None:
    """列幅をまとめて設定する。"""
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width


def aggregate(rows: list[dict], key: str) -> dict[str, dict[str, int]]:
    """指定キー（month / client）で件数・金額・入金状況別に集計する。"""
    totals: dict[str, dict[str, int]] = defaultdict(
        lambda: {"count": 0, "excl": 0, "tax": 0, "incl": 0, "paid": 0, "unpaid": 0}
    )
    for r in rows:
        bucket = totals[r[key]]
        bucket["count"] += 1
        bucket["excl"] += r["amount_excl_tax"]
        bucket["tax"] += r["tax"]
        bucket["incl"] += r["amount_incl_tax"]
        if r["status"] == "入金済":
            bucket["paid"] += r["amount_incl_tax"]
        else:
            bucket["unpaid"] += r["amount_incl_tax"]
    return totals


def build_report(rows: list[dict], errors: list[dict], output_path: Path) -> None:
    """月次集計・取引先別集計・明細・エラー一覧のExcelを生成する。"""
    wb = Workbook()

    # --- 月次集計 ---
    monthly_ws = wb.active
    monthly_ws.title = "月次集計"
    monthly_ws["A1"] = "請求書 月次集計レポート"
    monthly_ws["A1"].font = TITLE_FONT
    monthly_ws["A2"] = "CSVを取り込むだけで、月別・入金状況別の集計を自動生成します（架空データ）"
    headers = ["対象月", "件数", "税抜金額", "消費税", "税込金額", "入金済（税込）", "未入金（税込）"]
    monthly_ws.append([])
    monthly_ws.append(sanitize_row(headers))
    header_row = monthly_ws.max_row
    style_header(monthly_ws, header_row, len(headers))

    monthly = aggregate(rows, "month")

    first_data_row = monthly_ws.max_row + 1
    for month in sorted(monthly):
        m = monthly[month]
        monthly_ws.append(sanitize_row([month, m["count"], m["excl"], m["tax"], m["incl"], m["paid"], m["unpaid"]]))
    last_data_row = monthly_ws.max_row

    monthly_ws.append(
        sanitize_row([
            "合計",
            sum(m["count"] for m in monthly.values()),
            sum(m["excl"] for m in monthly.values()),
            sum(m["tax"] for m in monthly.values()),
            sum(m["incl"] for m in monthly.values()),
            sum(m["paid"] for m in monthly.values()),
            sum(m["unpaid"] for m in monthly.values()),
        ])
    )
    for cell in monthly_ws[monthly_ws.max_row]:
        cell.font = Font(bold=True)

    for row in monthly_ws.iter_rows(min_row=first_data_row, max_row=monthly_ws.max_row, min_col=3, max_col=7):
        for cell in row:
            cell.number_format = MONEY_FORMAT
    set_widths(monthly_ws, [14, 10, 16, 14, 16, 18, 18])
    monthly_ws.freeze_panes = f"A{header_row + 1}"

    if last_data_row >= first_data_row:
        chart = BarChart()
        chart.title = "月別 税込請求額"
        chart.y_axis.title = "円"
        data = Reference(monthly_ws, min_col=5, min_row=header_row, max_row=last_data_row)
        cats = Reference(monthly_ws, min_col=1, min_row=first_data_row, max_row=last_data_row)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        chart.height = 7
        chart.width = 13
        monthly_ws.add_chart(chart, f"A{monthly_ws.max_row + 2}")

    # --- 取引先別集計 ---
    client_ws = wb.create_sheet("取引先別集計")
    client_headers = ["取引先", "件数", "税込金額", "入金済（税込）", "未入金（税込）"]
    client_ws.append(sanitize_row(client_headers))
    style_header(client_ws, 1, len(client_headers))
    by_client = aggregate(rows, "client")
    for client in sorted(by_client, key=lambda name: -by_client[name]["incl"]):
        c = by_client[client]
        client_ws.append(sanitize_row([client, c["count"], c["incl"], c["paid"], c["unpaid"]]))
    for row in client_ws.iter_rows(min_row=2, max_row=client_ws.max_row, min_col=3, max_col=5):
        for cell in row:
            cell.number_format = MONEY_FORMAT
    set_widths(client_ws, [32, 10, 16, 18, 18])
    client_ws.freeze_panes = "A2"
    client_ws.auto_filter.ref = client_ws.dimensions

    # --- 明細 ---
    detail_ws = wb.create_sheet("明細（整形済み）")
    detail_headers = ["請求書番号", "発行日", "取引先", "区分", "税抜金額", "消費税", "税込金額", "入金状況"]
    detail_ws.append(sanitize_row(detail_headers))
    style_header(detail_ws, 1, len(detail_headers))
    for r in rows:
        detail_ws.append(
            sanitize_row([
                r["invoice_no"],
                r["issue_date"],
                r["client"],
                r["category"],
                r["amount_excl_tax"],
                r["tax"],
                r["amount_incl_tax"],
                r["status"],
            ])
        )
    for row in detail_ws.iter_rows(min_row=2, max_row=detail_ws.max_row, min_col=5, max_col=7):
        for cell in row:
            cell.number_format = MONEY_FORMAT
    for cell in detail_ws["B"][1:]:
        cell.number_format = "yyyy-mm-dd"
    set_widths(detail_ws, [16, 14, 32, 18, 16, 14, 16, 14])
    detail_ws.freeze_panes = "A2"
    detail_ws.auto_filter.ref = detail_ws.dimensions

    # --- エラー一覧 ---
    error_ws = wb.create_sheet("エラー一覧")
    error_headers = ["CSVの行番号", "請求書番号", "理由"]
    error_ws.append(sanitize_row(error_headers))
    style_header(error_ws, 1, len(error_headers))
    if errors:
        for e in errors:
            error_ws.append(sanitize_row([e["line"], e["invoice_no"], e["reason"]]))
    else:
        error_ws.append(sanitize_row(["-", "-", "エラーはありません"]))
    set_widths(error_ws, [16, 18, 56])
    error_ws.freeze_panes = "A2"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)


def main() -> int:
    base = Path(__file__).resolve().parent
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else base / "sample_data" / "invoices.csv"
    output_path = (
        Path(sys.argv[2]) if len(sys.argv) > 2 else base / "output" / "invoice_summary.xlsx"
    )
    try:
        rows, errors = parse_rows(csv_path)
    except (OSError, ValueError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    build_report(rows, errors, output_path)
    print(f"集計対象: {len(rows)}件 / エラー: {len(errors)}件")
    print(f"出力先: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
