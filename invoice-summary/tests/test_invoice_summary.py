import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook

from invoice_summary import build_report, parse_rows, sanitize_cell

SAMPLE_CSV = Path(__file__).resolve().parent.parent / "sample_data" / "invoices.csv"


class ParseRowsTest(unittest.TestCase):
    def test_sample_data_counts(self):
        rows, errors = parse_rows(SAMPLE_CSV)
        self.assertEqual(len(rows), 9)
        self.assertEqual(len(errors), 2)

    def test_duplicate_invoice_number_is_error(self):
        _, errors = parse_rows(SAMPLE_CSV)
        reasons = " ".join(e["reason"] for e in errors)
        self.assertIn("重複", reasons)

    def test_invalid_date_and_missing_amount_are_errors(self):
        _, errors = parse_rows(SAMPLE_CSV)
        reasons = " ".join(e["reason"] for e in errors)
        self.assertIn("YYYY-MM-DD", reasons)
        self.assertIn("数値ではありません", reasons)

    def test_tax_is_calculated(self):
        rows, _ = parse_rows(SAMPLE_CSV)
        first = rows[0]
        self.assertEqual(first["amount_excl_tax"], 180000)
        self.assertEqual(first["tax"], 18000)
        self.assertEqual(first["amount_incl_tax"], 198000)


def parse_csv_text(text: str):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "invoices.csv"
        path.write_text(text, encoding="utf-8")
        return parse_rows(path)


HEADER = "invoice_no,issue_date,client,category,amount_excl_tax,tax_rate,status\n"


class ValidationTest(unittest.TestCase):
    def test_tax_rounds_half_up(self):
        # 25円 × 10% = 2.5円 → 四捨五入で3円（銀行丸めなら2円）
        rows, errors = parse_csv_text(
            HEADER + "INV-1,2026-12-01,青空商事,開発,25,0.10,入金済\n"
        )
        self.assertEqual(errors, [])
        self.assertEqual(rows[0]["tax"], 3)

    def test_out_of_range_tax_rate_and_amount_are_errors(self):
        _, errors = parse_csv_text(
            HEADER
            + "INV-1,2026-12-01,青空商事,開発,1000,10,入金済\n"
            + "INV-2,2026-12-01,青空商事,開発,1000,nan,入金済\n"
            + "INV-3,2026-12-01,青空商事,開発,1000,inf,入金済\n"
            + "INV-4,2026-12-01,青空商事,開発,-500,0.10,入金済\n"
        )
        self.assertEqual(len(errors), 4)

    def test_unknown_status_and_empty_client_are_errors(self):
        rows, errors = parse_csv_text(
            HEADER
            + "INV-1,2026-12-01,青空商事,開発,1000,0.10,入金済み\n"
            + "INV-2,2026-12-01,,開発,1000,0.10,未入金\n"
        )
        self.assertEqual(rows, [])
        reasons = " ".join(e["reason"] for e in errors)
        self.assertIn("入金状況", reasons)
        self.assertIn("取引先名が空", reasons)

    def test_sanitize_cell(self):
        for dangerous in ("=SUM(A1:A2)", "+1+1", "-1+1", "@SUM(A1)", "\t=x", "\r=x"):
            self.assertEqual(sanitize_cell(dangerous), "'" + dangerous)
        self.assertEqual(sanitize_cell("青空商事"), "青空商事")
        self.assertEqual(sanitize_cell(123), 123)

    def test_formula_like_client_is_sanitized_in_report(self):
        rows, errors = parse_csv_text(
            HEADER + "INV-1,2026-12-01,=SUM(A1:A2),開発,1000,0.10,入金済\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.xlsx"
            build_report(rows, errors, output)
            wb = load_workbook(output)
        ws = wb["明細（整形済み）"]
        self.assertEqual(ws.cell(row=2, column=3).value, "'=SUM(A1:A2)")


class BuildReportTest(unittest.TestCase):
    def test_report_has_four_sheets_and_totals(self):
        rows, errors = parse_rows(SAMPLE_CSV)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.xlsx"
            build_report(rows, errors, output)
            wb = load_workbook(output)

        self.assertEqual(
            wb.sheetnames,
            ["月次集計", "取引先別集計", "明細（整形済み）", "エラー一覧"],
        )
        ws = wb["月次集計"]
        total_row = [c.value for c in ws[ws.max_row]]
        # 合計行: 件数9件、税込金額は明細の合計と一致する
        self.assertEqual(total_row[0], "合計")
        self.assertEqual(total_row[1], 9)
        self.assertEqual(total_row[4], sum(r["amount_incl_tax"] for r in rows))
        self.assertEqual(total_row[5] + total_row[6], total_row[4])


if __name__ == "__main__":
    unittest.main()


class CsvLoadingTest(unittest.TestCase):
    def _parse_bytes(self, data: bytes):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invoices.csv"
            path.write_bytes(data)
            return parse_rows(path)

    def test_cp932_csv_is_read(self):
        text = HEADER + "INV-1,2026-12-01,青空商事,開発,1000,0.10,入金済\n"
        rows, errors = self._parse_bytes(text.encode("cp932"))
        self.assertEqual(errors, [])
        self.assertEqual(rows[0]["client"], "青空商事")

    def test_header_only_csv_is_empty(self):
        rows, errors = parse_csv_text(HEADER)
        self.assertEqual(rows, [])
        self.assertEqual(errors, [])

    def test_empty_csv_reports_missing_columns(self):
        with self.assertRaises(ValueError) as ctx:
            parse_csv_text("")
        self.assertIn("必須列が不足", str(ctx.exception))
        self.assertIn("invoice_no", str(ctx.exception))

    def test_missing_column_is_named(self):
        with self.assertRaises(ValueError) as ctx:
            parse_csv_text("invoice_no,issue_date\nINV-1,2026-12-01\n")
        self.assertIn("client", str(ctx.exception))
        self.assertIn("status", str(ctx.exception))

    def test_extra_columns_are_ignored(self):
        rows, errors = parse_csv_text(
            HEADER.rstrip("\n") + ",memo\n"
            + "INV-1,2026-12-01,青空商事,開発,1000,0.10,入金済,備考\n"
        )
        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 1)
