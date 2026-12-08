import csv
import datetime as dt
import io
import unittest
from decimal import Decimal
from unittest.mock import mock_open, patch

from tally import report
from tally.errors import TallyError
from tally.models import Transaction


def txn(day, amount, category):
    return Transaction(day, "X", Decimal(amount), category)


NOV = [
    txn(dt.date(2026, 11, 1), "-40.00", "Dining"),
    txn(dt.date(2026, 11, 30), "-70.00", "Dining"),
    txn(dt.date(2026, 11, 15), "-20.00", "Groceries"),
    txn(dt.date(2026, 11, 16), "-9.99", "Hobbies"),
]
OUTSIDE = [
    txn(dt.date(2026, 10, 31), "-500.00", "Dining"),
    txn(dt.date(2026, 12, 1), "-500.00", "Dining"),
    txn(dt.date(2025, 11, 15), "-500.00", "Dining"),
]
BUDGETS = {"Dining": Decimal("100.00"), "Groceries": Decimal("20.00")}


class MonthTests(unittest.TestCase):
    def test_parse_month(self):
        self.assertEqual(report.parse_month("2026-11"), (2026, 11))

    def test_invalid_months_rejected(self):
        for text in ("2026-13", "2026-00", "11-2026", "2026/11", "2026-1", ""):
            with self.subTest(text=text), self.assertRaisesRegex(TallyError, "invalid month"):
                report.parse_month(text)

    def test_current_month_uses_given_date(self):
        self.assertEqual(report.current_month(dt.date(2026, 3, 9)), "2026-03")

    def test_transactions_in_month_excludes_other_months_and_years(self):
        self.assertEqual(report.transactions_in_month(NOV + OUTSIDE, "2026-11"), NOV)


class BuildReportTests(unittest.TestCase):
    def setUp(self):
        self.report = report.build_report(NOV + OUTSIDE, BUDGETS, "2026-11")

    def test_totals_per_category(self):
        spent = {line.category: line.spent for line in self.report.lines}
        self.assertEqual(
            spent,
            {"Dining": Decimal("110.00"), "Groceries": Decimal("20.00"),
             "Hobbies": Decimal("9.99")},
        )

    def test_transactions_outside_month_excluded(self):
        self.assertEqual(self.report.transaction_count, 4)
        self.assertEqual(self.report.total_spent, Decimal("139.99"))

    def test_over_budget_categories_flagged(self):
        self.assertEqual([line.category for line in self.report.over_budget], ["Dining"])

    def test_month_with_no_data_gives_empty_report(self):
        empty = report.build_report(NOV, BUDGETS, "2027-01")

        self.assertTrue(empty.is_empty)
        self.assertEqual(empty.lines, ())
        self.assertEqual(empty.total_spent, Decimal("0.00"))

    def test_month_is_normalized(self):
        self.assertEqual(report.build_report([], {}, " 2026-11 ").month, "2026-11")


class FormatReportTests(unittest.TestCase):
    def test_empty_report_message(self):
        text = report.format_report(report.build_report([], {}, "2026-11"))
        self.assertEqual(text, "No transactions found for 2026-11.")

    def test_report_lists_categories_and_over_budget_line(self):
        text = report.format_report(report.build_report(NOV, BUDGETS, "2026-11"))

        self.assertIn("Tally report for 2026-11", text)
        self.assertRegex(text, r"Dining\s+110\.00\s+100\.00\s+-10\.00\s+over budget")
        self.assertRegex(text, r"Hobbies\s+9\.99\s+-\s+-\s+unbudgeted")
        self.assertIn("Net total", text)
        self.assertIn("Over budget: Dining by $10.00", text)

    def test_report_without_overspending(self):
        text = report.format_report(report.build_report(NOV[2:3], BUDGETS, "2026-11"))
        self.assertIn("No categories are over budget.", text)

    def test_format_money(self):
        self.assertEqual(report.format_money(Decimal("1234.5")), "1,234.50")
        self.assertEqual(report.format_money(None), "-")


class CsvExportTests(unittest.TestCase):
    def test_csv_has_expected_header_and_rows(self):
        stream = io.StringIO()

        report.write_csv(report.build_report(NOV, BUDGETS, "2026-11"), stream)

        rows = list(csv.reader(io.StringIO(stream.getvalue())))
        self.assertEqual(rows[0], ["category", "spent", "budget", "remaining", "status"])
        self.assertEqual(
            rows[1:],
            [
                ["Dining", "110.00", "100.00", "-10.00", "over budget"],
                ["Groceries", "20.00", "20.00", "0.00", "ok"],
                ["Hobbies", "9.99", "", "", "unbudgeted"],
            ],
        )

    def test_empty_report_writes_only_header(self):
        stream = io.StringIO()
        report.write_csv(report.build_report([], {}, "2026-11"), stream)
        self.assertEqual(stream.getvalue().splitlines(), [",".join(report.CSV_HEADER)])

    def test_export_csv_opens_path_for_writing(self):
        with patch("builtins.open", mock_open()) as mocked:
            report.export_csv(report.build_report([], {}, "2026-11"), "out.csv")

        mocked.assert_called_once_with("out.csv", "w", encoding="utf-8", newline="")
        written = "".join(call.args[0] for call in mocked().write.call_args_list)
        self.assertTrue(written.startswith("category,spent,budget,remaining,status"))

    def test_export_csv_write_failure_is_tally_error(self):
        with patch("builtins.open", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaisesRegex(TallyError, "cannot write out.csv: Permission denied"):
                report.export_csv(report.build_report([], {}, "2026-11"), "out.csv")


if __name__ == "__main__":
    unittest.main()
