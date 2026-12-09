import csv
import io
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tally import cli
from tally.storage import Storage

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
CHASE = FIXTURES / "chase_november.csv"
CAPITALONE = FIXTURES / "capitalone_november.csv"
DISCOVER = FIXTURES / "discover_november.csv"
GENERIC = FIXTURES / "generic_november.csv"

ALL_RULES = [
    ("starbucks", "Dining"),
    ("chipotle", "Dining"),
    ("whole foods", "Groceries"),
    ("trader joe", "Groceries"),
    ("amazon", "Shopping"),
    ("netflix", "Subscriptions"),
    ("shell", "Transport"),
    ("payroll", "Income"),
    ("payment", "Transfers"),
    ("water", "Utilities"),
]


class WorkflowTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "data" / "tally.db"

    def tally(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["--db", str(self.db), *map(str, argv)], out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        code, out, err = self.tally(*argv)
        self.assertEqual(code, 0, msg=f"tally {argv} failed: {err}")
        self.assertEqual(err, "")
        return out

    def stored(self):
        with Storage.open(self.db) as store:
            return store.list_transactions()

    def export_rows(self, month):
        path = self.tmp / f"report-{month}.csv"
        self.ok("export", "--month", month, "-o", path)
        with open(path, newline="", encoding="utf-8") as handle:
            return list(csv.reader(handle))


class MonthlyWorkflowTests(WorkflowTestCase):
    def test_import_categorize_budget_report_and_export(self):
        out = self.ok("import", CHASE, "--bank", "chase")
        self.assertIn("Imported 6 new transaction(s)", out)
        self.assertIn("(0 duplicate(s) skipped)", out)

        self.ok("rules", "add", "starbucks", "Dining")
        self.ok("rules", "add", "whole foods", "Groceries")
        self.assertEqual(
            self.ok("rules", "list"),
            "  1. 'starbucks' -> Dining\n  2. 'whole foods' -> Groceries\n",
        )

        self.assertEqual(
            self.ok("categorize"),
            "Categorized 4 transaction(s); 2 left as Uncategorized.\n",
        )
        self.ok("budget", "set", "Dining", "10")

        report = self.ok("report", "--month", "2026-11")
        self.assertIn("Tally report for 2026-11", report)
        self.assertIn("Net total", report)
        self.assertIn("-2,259.60", report)
        self.assertIn("Over budget: Dining by $1.85", report)

        self.assertEqual(
            self.export_rows("2026-11"),
            [
                ["category", "spent", "budget", "remaining", "status"],
                ["Dining", "11.85", "10.00", "-1.85", "over budget"],
                ["Groceries", "82.40", "", "", "unbudgeted"],
                ["Uncategorized", "-2353.85", "", "", "unbudgeted"],
            ],
        )

    def test_staying_within_budget_reports_no_overspend(self):
        self.ok("import", CHASE, "--bank", "chase")
        self.ok("rules", "add", "starbucks", "Dining")
        self.ok("categorize")
        self.ok("budget", "set", "Dining", "11.85")

        report = self.ok("report", "--month", "2026-11")

        self.assertIn("No categories are over budget.", report)
        self.assertEqual(
            self.export_rows("2026-11")[1],
            ["Dining", "11.85", "11.85", "0.00", "ok"],
        )

    def test_budget_without_spending_still_appears(self):
        self.ok("import", CHASE, "--bank", "chase")
        self.ok("budget", "set", "Entertainment", "50")

        rows = self.export_rows("2026-11")

        self.assertIn(["Entertainment", "0.00", "50.00", "50.00", "ok"], rows)

    def test_reports_are_limited_to_the_requested_month(self):
        self.ok("import", CHASE, "--bank", "chase")
        self.ok("rules", "add", "starbucks", "Dining")
        self.ok("categorize")

        self.assertEqual(
            self.export_rows("2026-10"),
            [
                ["category", "spent", "budget", "remaining", "status"],
                ["Dining", "4.95", "", "", "unbudgeted"],
            ],
        )
        self.assertEqual(
            self.ok("report", "--month", "2026-12"),
            "No transactions found for 2026-12.\n",
        )


class MultiBankTests(WorkflowTestCase):
    def import_all(self):
        outputs = [
            self.ok("import", CHASE, "--bank", "chase"),
            self.ok("import", CAPITALONE, "--bank", "capitalone"),
            self.ok("import", DISCOVER, "--bank", "discover"),
            self.ok("import", GENERIC, "--bank", "generic"),
        ]
        for keyword, category in ALL_RULES:
            self.ok("rules", "add", keyword, category)
        self.ok("categorize")
        return outputs

    def test_every_bank_layout_imports_with_the_same_sign_convention(self):
        outputs = self.import_all()

        self.assertIn("Imported 6 new", outputs[0])
        self.assertIn("Imported 4 new", outputs[1])
        self.assertIn("Imported 4 new", outputs[2])
        self.assertIn("Imported 2 new transaction(s) from", outputs[3])
        self.assertIn("(1 duplicate(s) skipped)", outputs[3])

        amounts = {(t.date.isoformat(), t.description): t.amount for t in self.stored()}
        self.assertEqual(amounts[("2026-11-03", "CHIPOTLE 0456")], Decimal("-12.40"))
        self.assertEqual(amounts[("2026-11-18", "CHIPOTLE 0456")], Decimal("12.40"))
        self.assertEqual(amounts[("2026-11-05", "AMAZON MKTPLACE")], Decimal("-34.99"))
        self.assertEqual(
            amounts[("2026-11-21", "INTERNET PAYMENT - THANK YOU")], Decimal("150.00")
        )
        self.assertEqual(amounts[("2026-11-28", "TRADER JOE'S #552")], Decimal("-43.10"))
        self.assertEqual(amounts[("2026-11-30", "CITY WATER, UTILITY")], Decimal("-61.00"))
        self.assertEqual(amounts[("2026-11-15", "PAYROLL DEPOSIT ACME CORP")], Decimal("2400.00"))

    def test_combined_month_report_across_banks(self):
        self.import_all()
        self.ok("budget", "set", "Groceries", "150")

        rows = self.export_rows("2026-11")

        self.assertEqual(
            rows[1:],
            [
                ["Dining", "19.10", "", "", "unbudgeted"],
                ["Groceries", "180.70", "150.00", "-30.70", "over budget"],
                ["Income", "-2400.00", "", "", "unbudgeted"],
                ["Shopping", "0.00", "", "", "unbudgeted"],
                ["Subscriptions", "15.49", "", "", "unbudgeted"],
                ["Transfers", "-150.00", "", "", "unbudgeted"],
                ["Transport", "46.15", "", "", "unbudgeted"],
                ["Utilities", "61.00", "", "", "unbudgeted"],
            ],
        )
        report = self.ok("report", "--month", "2026-11")
        self.assertIn("-2,227.56", report)
        self.assertIn("Over budget: Groceries by $30.70", report)
        self.assertNotIn("Uncategorized", report)


class PersistenceTests(WorkflowTestCase):
    def test_reimporting_the_same_file_adds_nothing(self):
        self.ok("import", CHASE, "--bank", "chase")

        out = self.ok("import", CHASE, "--bank", "chase")

        self.assertIn("Imported 0 new transaction(s)", out)
        self.assertIn("(6 duplicate(s) skipped)", out)
        self.assertEqual(len(self.stored()), 6)

    def test_new_rules_only_categorize_uncategorized_transactions(self):
        self.ok("import", CHASE, "--bank", "chase")
        self.ok("rules", "add", "starbucks", "Dining")
        self.assertEqual(
            self.ok("categorize"),
            "Categorized 3 transaction(s); 3 left as Uncategorized.\n",
        )

        self.ok("rules", "add", "store", "Shopping")
        self.ok("rules", "add", "shell", "Transport")
        self.assertEqual(
            self.ok("categorize"),
            "Categorized 1 transaction(s); 2 left as Uncategorized.\n",
        )

        categories = {(t.date.isoformat(), t.description): t.category for t in self.stored()}
        self.assertEqual(categories[("2026-11-02", "STARBUCKS STORE 1234")], "Dining")
        self.assertEqual(categories[("2026-11-20", "SHELL OIL 5566")], "Transport")
        self.assertEqual(categories[("2026-11-04", "WHOLE FOODS MARKET #101")], "Uncategorized")

    def test_rules_and_budgets_survive_between_runs(self):
        self.ok("rules", "add", "starbucks", "Dining")
        self.ok("budget", "set", "Dining", "99.50")
        self.ok("rules", "remove", "starbucks")
        self.ok("rules", "add", "chipotle", "Dining")

        self.assertEqual(self.ok("rules", "list"), "  1. 'chipotle' -> Dining\n")
        self.assertEqual(self.ok("budget", "list"), "Dining: $99.50\n")
        with Storage.open(self.db) as store:
            self.assertEqual(store.budgets(), {"Dining": Decimal("99.50")})

    def test_database_directory_is_created(self):
        self.assertFalse(self.db.parent.exists())

        self.ok("rules", "list")

        self.assertTrue(self.db.exists())


class ErrorHandlingTests(WorkflowTestCase):
    def test_wrong_bank_layout_is_rejected_and_nothing_is_stored(self):
        code, out, err = self.tally("import", DISCOVER, "--bank", "chase")

        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "error: missing required column(s) for chase: Posting Date\n")
        self.assertEqual(self.stored(), [])

    def test_bad_row_rejects_the_whole_file(self):
        bad = self.tmp / "bad.csv"
        bad.write_text(
            "Date,Description,Amount\n2026-11-01,COFFEE,-3.00\n2026-11-02,TEA,abc\n",
            encoding="utf-8",
        )

        code, _, err = self.tally("import", bad, "--bank", "generic")

        self.assertEqual(code, 1)
        self.assertEqual(err, "error: line 3: invalid amount 'abc'\n")
        self.assertEqual(self.stored(), [])

    def test_missing_file_reports_an_error(self):
        code, _, err = self.tally("import", self.tmp / "nope.csv", "--bank", "chase")

        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("error: cannot read "))

    def test_duplicate_rule_is_rejected(self):
        self.ok("rules", "add", "starbucks", "Dining")

        code, _, err = self.tally("rules", "add", "STARBUCKS", "Coffee")

        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        self.assertEqual(self.ok("rules", "list"), "  1. 'starbucks' -> Dining\n")

    def test_export_to_missing_directory_fails_cleanly(self):
        self.ok("import", CHASE, "--bank", "chase")

        code, _, err = self.tally(
            "export", "--month", "2026-11", "-o", self.tmp / "missing" / "out.csv"
        )

        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("error: cannot write "))


class CommandLineTests(WorkflowTestCase):
    def run_module(self, *argv):
        env = dict(os.environ)
        env["TALLY_DB"] = str(self.db)
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(ROOT / "src"), env.get("PYTHONPATH")])
        )
        return subprocess.run(
            [sys.executable, "-m", "tally", *map(str, argv)],
            capture_output=True,
            text=True,
            env=env,
            cwd=self.tmp,
            timeout=60,
        )

    def test_python_dash_m_runs_a_full_session_using_tally_db(self):
        result = self.run_module("import", CHASE, "--bank", "chase")
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.run_module("rules", "add", "starbucks", "Dining")
        self.run_module("categorize")

        result = self.run_module("report", "--month", "2026-11")

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Dining", result.stdout)
        self.assertIn("11.85", result.stdout)
        self.assertTrue(self.db.exists())

    def test_export_default_filename_is_written_to_working_directory(self):
        self.run_module("import", CHASE, "--bank", "chase")

        result = self.run_module("export", "--month", "2026-11")

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertTrue((self.tmp / "tally-report-2026-11.csv").exists())

    def test_errors_exit_nonzero_on_stderr(self):
        result = self.run_module("report", "--month", "2026-13")

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("invalid month", result.stderr)


if __name__ == "__main__":
    unittest.main()
