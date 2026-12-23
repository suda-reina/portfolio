"""請求書CSVを読み込み、月次集計レポート（Excel）を自動生成するサンプル。

ポートフォリオ用の架空データで動作します。
実務では、入力CSVの列名や集計ルールを依頼内容に合わせて調整します。
"""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="2F5597")
HEADER_FONT = Font(color="FFFFFF", bold=True)
TITLE_FONT = Font(size=14, bold=True, color="2F5597")
MONEY_FORMAT = '#,##0"円"'
ALLOWED_STATUSES = ("入金済", "未入金")


def sanitize_cell(value):
    """Excelで数式として解釈されうる文字列を無害化する（数式インジェクション対策）。"""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def sanitize_row(values: list) -> list:
    return [sanitize_cell(v) for v in values]


def parse_rows(csv_path: Path) -> tuple[list[dict], list[dict]]:
    rows: list[dict] = []
    errors: list[dict] = []
    seen_invoice_numbers: set[str] = set()

    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for line_no, raw in enumerate(reader, start=2):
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


def style_header(ws, row: int, columns: int) -> None:
    for col in range(1, columns + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")


def set_widths(ws, widths: list[int]) -> None:
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width


def build_report(rows: list[dict], errors: list[dict], output_path: Path) -> None:
    wb = Workbook()

    # --- 月次集計 ---
    ws = wb.active
    ws.title = "月次集計"
    ws["A1"] = "請求書 月次集計レポート"
    ws["A1"].font = TITLE_FONT
    ws["A2"] = "CSVを取り込むだけで、月別・入金状況別の集計を自動生成します（架空データ）"
    headers = ["対象月", "件数", "税抜金額", "消費税", "税込金額", "入金済（税込）", "未入金（税込）"]
    ws.append([])
    ws.append(sanitize_row(headers))
    header_row = ws.max_row
    style_header(ws, header_row, len(headers))

    monthly: dict[str, dict] = defaultdict(
        lambda: {"count": 0, "excl": 0, "tax": 0, "incl": 0, "paid": 0, "unpaid": 0}
    )
    for r in rows:
        m = monthly[r["month"]]
        m["count"] += 1
        m["excl"] += r["amount_excl_tax"]
        m["tax"] += r["tax"]
        m["incl"] += r["amount_incl_tax"]
        if r["status"] == "入金済":
            m["paid"] += r["amount_incl_tax"]
        else:
            m["unpaid"] += r["amount_incl_tax"]

    first_data_row = ws.max_row + 1
    for month in sorted(monthly):
        m = monthly[month]
        ws.append(sanitize_row([month, m["count"], m["excl"], m["tax"], m["incl"], m["paid"], m["unpaid"]]))
    last_data_row = ws.max_row

    ws.append(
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
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)

    for row in ws.iter_rows(min_row=first_data_row, max_row=ws.max_row, min_col=3, max_col=7):
        for cell in row:
            cell.number_format = MONEY_FORMAT
    set_widths(ws, [14, 10, 16, 14, 16, 18, 18])
    ws.freeze_panes = f"A{header_row + 1}"

    if last_data_row >= first_data_row:
        chart = BarChart()
        chart.title = "月別 税込請求額"
        chart.y_axis.title = "円"
        data = Reference(ws, min_col=5, min_row=header_row, max_row=last_data_row)
        cats = Reference(ws, min_col=1, min_row=first_data_row, max_row=last_data_row)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        chart.height = 7
        chart.width = 13
        ws.add_chart(chart, f"A{ws.max_row + 2}")

    # --- 取引先別集計 ---
    ws2 = wb.create_sheet("取引先別集計")
    headers2 = ["取引先", "件数", "税込金額", "入金済（税込）", "未入金（税込）"]
    ws2.append(sanitize_row(headers2))
    style_header(ws2, 1, len(headers2))
    by_client: dict[str, dict] = defaultdict(
        lambda: {"count": 0, "incl": 0, "paid": 0, "unpaid": 0}
    )
    for r in rows:
        c = by_client[r["client"]]
        c["count"] += 1
        c["incl"] += r["amount_incl_tax"]
        if r["status"] == "入金済":
            c["paid"] += r["amount_incl_tax"]
        else:
            c["unpaid"] += r["amount_incl_tax"]
    for client in sorted(by_client, key=lambda name: -by_client[name]["incl"]):
        c = by_client[client]
        ws2.append(sanitize_row([client, c["count"], c["incl"], c["paid"], c["unpaid"]]))
    for row in ws2.iter_rows(min_row=2, max_row=ws2.max_row, min_col=3, max_col=5):
        for cell in row:
            cell.number_format = MONEY_FORMAT
    set_widths(ws2, [32, 10, 16, 18, 18])
    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = ws2.dimensions

    # --- 明細 ---
    ws3 = wb.create_sheet("明細（整形済み）")
    headers3 = ["請求書番号", "発行日", "取引先", "区分", "税抜金額", "消費税", "税込金額", "入金状況"]
    ws3.append(sanitize_row(headers3))
    style_header(ws3, 1, len(headers3))
    for r in rows:
        ws3.append(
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
    for row in ws3.iter_rows(min_row=2, max_row=ws3.max_row, min_col=5, max_col=7):
        for cell in row:
            cell.number_format = MONEY_FORMAT
    for cell in ws3["B"][1:]:
        cell.number_format = "yyyy-mm-dd"
    set_widths(ws3, [16, 14, 32, 18, 16, 14, 16, 14])
    ws3.freeze_panes = "A2"
    ws3.auto_filter.ref = ws3.dimensions

    # --- エラー一覧 ---
    ws4 = wb.create_sheet("エラー一覧")
    headers4 = ["CSVの行番号", "請求書番号", "理由"]
    ws4.append(sanitize_row(headers4))
    style_header(ws4, 1, len(headers4))
    if errors:
        for e in errors:
            ws4.append(sanitize_row([e["line"], e["invoice_no"], e["reason"]]))
    else:
        ws4.append(sanitize_row(["-", "-", "エラーはありません"]))
    set_widths(ws4, [16, 18, 56])
    ws4.freeze_panes = "A2"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)


def main() -> int:
    base = Path(__file__).resolve().parent
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else base / "sample_data" / "invoices.csv"
    output_path = (
        Path(sys.argv[2]) if len(sys.argv) > 2 else base / "output" / "invoice_summary.xlsx"
    )
    rows, errors = parse_rows(csv_path)
    build_report(rows, errors, output_path)
    print(f"集計対象: {len(rows)}件 / エラー: {len(errors)}件")
    print(f"出力先: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
