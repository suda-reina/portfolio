import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook

from invoice_summary import build_report, parse_rows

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
