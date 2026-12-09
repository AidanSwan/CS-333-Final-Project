import contextlib
import datetime as dt
import io
import os
import sqlite3
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

from tally import __version__, cli
from tally.categorizer import UNCATEGORIZED, Rule
from tally.errors import ParseError


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.parser = cli.build_parser()

    def test_import_arguments(self):
        args = self.parser.parse_args(["import", "nov.csv", "--bank", "Chase"])

        self.assertEqual(args.file, Path("nov.csv"))
        self.assertEqual(args.bank, "chase")
        self.assertIs(args.handler, cli.cmd_import)

    def test_global_db_option(self):
        args = self.parser.parse_args(["--db", "x.db", "categorize"])
        self.assertEqual(args.db, Path("x.db"))
        self.assertIs(args.handler, cli.cmd_categorize)

    def test_rules_subcommands(self):
        cases = [
            (["rules", "add", "k", "c"], cli.cmd_rules_add),
            (["rules", "list"], cli.cmd_rules_list),
            (["rules", "remove", "k"], cli.cmd_rules_remove),
        ]
        for argv, handler in cases:
            with self.subTest(argv=argv):
                self.assertIs(self.parser.parse_args(argv).handler, handler)

    def test_budget_subcommands(self):
        args = self.parser.parse_args(["budget", "set", "Dining", "100"])
        self.assertEqual((args.category, args.amount), ("Dining", "100"))
        self.assertIs(self.parser.parse_args(["budget", "list"]).handler, cli.cmd_budget_list)

    def test_report_and_export_month(self):
        self.assertEqual(self.parser.parse_args(["report", "--month", "2026-11"]).month, "2026-11")
        args = self.parser.parse_args(["export", "--month", "2026-11", "-o", "r.csv"])
        self.assertEqual((args.month, args.output), ("2026-11", Path("r.csv")))
        self.assertIsNone(self.parser.parse_args(["report"]).month)


class ArgumentErrorTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, {"PYTHON_COLORS": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, argv):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = cli.main(argv)
        return code, stderr.getvalue()

    def test_no_command_is_an_error(self):
        code, stderr = self.run_main([])
        self.assertEqual(code, 2)
        self.assertIn("usage: tally", stderr)

    def test_unknown_bank_is_an_error(self):
        code, stderr = self.run_main(["import", "f.csv", "--bank", "mybank"])
        self.assertEqual(code, 2)
        self.assertIn("invalid choice: 'mybank'", stderr)

    def test_missing_bank_is_an_error(self):
        code, stderr = self.run_main(["import", "f.csv"])
        self.assertEqual(code, 2)
        self.assertIn("--bank", stderr)

    def test_version_flag(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = cli.main(["--version"])
        self.assertEqual(code, 0)
        self.assertEqual(stdout.getvalue().strip(), f"tally {__version__}")


class CommandTestCase(unittest.TestCase):
    """Runs cli.main with storage replaced by a MagicMock."""

    def setUp(self):
        self.store = MagicMock(name="store")
        patcher = patch("tally.cli.open_storage", return_value=self.store)
        self.open_storage = patcher.start()
        self.addCleanup(patcher.stop)
        self.out = io.StringIO()
        self.err = io.StringIO()

    def run_main(self, *argv):
        return cli.main(["--db", "test.db", *argv], out=self.out, err=self.err)


class StorageLifecycleTests(CommandTestCase):
    def test_opens_requested_db_and_closes_it(self):
        self.run_main("rules", "list")

        self.open_storage.assert_called_once_with(Path("test.db"))
        self.store.close.assert_called_once_with()

    def test_store_closed_even_when_command_fails(self):
        self.store.remove_rule.return_value = False
        self.assertEqual(self.run_main("rules", "remove", "x"), 1)
        self.store.close.assert_called_once_with()

    def test_database_open_failure(self):
        self.open_storage.side_effect = sqlite3.OperationalError("unable to open database file")

        self.assertEqual(self.run_main("rules", "list"), 1)
        self.assertIn("error: cannot open database: unable to open", self.err.getvalue())

    def test_uses_default_db_path_when_not_given(self):
        with patch("tally.cli.default_db_path", return_value=Path("default.db")):
            cli.main(["rules", "list"], out=self.out, err=self.err)
        self.open_storage.assert_called_once_with(Path("default.db"))


class ImportCommandTests(CommandTestCase):
    @patch("tally.cli.parsers.parse_file")
    def test_parses_file_and_saves_transactions(self, parse_file):
        transactions = [MagicMock(), MagicMock(), MagicMock()]
        parse_file.return_value = transactions
        self.store.add_transactions.return_value = 2

        code = self.run_main("import", "nov.csv", "--bank", "chase")

        self.assertEqual(code, 0)
        parse_file.assert_called_once_with(Path("nov.csv"), "chase")
        self.store.add_transactions.assert_called_once_with(transactions)
        self.assertIn("Imported 2 new transaction(s)", self.out.getvalue())
        self.assertIn("1 duplicate(s) skipped", self.out.getvalue())

    @patch("tally.cli.parsers.parse_file", side_effect=ParseError("line 3: invalid amount 'x'"))
    def test_parse_error_prints_error_and_saves_nothing(self, parse_file):
        code = self.run_main("import", "bad.csv", "--bank", "chase")

        self.assertEqual(code, 1)
        self.assertEqual(self.err.getvalue(), "error: line 3: invalid amount 'x'\n")
        self.store.add_transactions.assert_not_called()


class CategorizeCommandTests(CommandTestCase):
    @patch("tally.cli.categorizer.categorize_all")
    def test_categorizes_with_stored_rules(self, categorize_all):
        rules = [Rule("starbucks", "Dining")]
        self.store.list_rules.return_value = rules
        categorize_all.return_value = {1: "Dining", 2: UNCATEGORIZED}

        code = self.run_main("categorize")

        self.assertEqual(code, 0)
        categorize_all.assert_called_once_with(self.store.list_transactions.return_value, rules)
        self.store.set_categories.assert_called_once_with({1: "Dining", 2: UNCATEGORIZED})
        self.assertIn("Categorized 1 transaction(s); 1 left as Uncategorized.", self.out.getvalue())


class RulesCommandTests(CommandTestCase):
    def test_add_rule(self):
        self.store.list_rules.return_value = []

        code = self.run_main("rules", "add", "starbucks", "Dining")

        self.assertEqual(code, 0)
        self.store.add_rule.assert_called_once_with(Rule("starbucks", "Dining"))

    def test_add_duplicate_rule_fails(self):
        self.store.list_rules.return_value = [Rule("starbucks", "Dining")]

        code = self.run_main("rules", "add", "Starbucks", "Coffee")

        self.assertEqual(code, 1)
        self.assertIn("already exists", self.err.getvalue())
        self.store.add_rule.assert_not_called()

    def test_list_rules(self):
        self.store.list_rules.return_value = [Rule("starbucks", "Dining"), Rule("shell", "Gas")]

        self.run_main("rules", "list")

        self.assertEqual(
            self.out.getvalue().splitlines(),
            ["  1. 'starbucks' -> Dining", "  2. 'shell' -> Gas"],
        )

    def test_list_no_rules(self):
        self.store.list_rules.return_value = []
        self.run_main("rules", "list")
        self.assertIn("No rules defined", self.out.getvalue())

    def test_remove_rule(self):
        self.store.remove_rule.return_value = True

        self.assertEqual(self.run_main("rules", "remove", "starbucks"), 0)
        self.store.remove_rule.assert_called_once_with("starbucks")

    def test_remove_missing_rule_fails(self):
        self.store.remove_rule.return_value = False

        self.assertEqual(self.run_main("rules", "remove", "nope"), 1)
        self.assertIn("error: no rule with keyword 'nope'", self.err.getvalue())


class BudgetCommandTests(CommandTestCase):
    def test_set_budget(self):
        code = self.run_main("budget", "set", "Dining", "$1,000")

        self.assertEqual(code, 0)
        self.store.set_budget.assert_called_once_with("Dining", Decimal("1000.00"))
        self.assertIn("Budget for Dining set to $1,000.00", self.out.getvalue())

    def test_invalid_amount_fails(self):
        for amount in ("abc", "0", "-5"):
            with self.subTest(amount=amount):
                self.assertEqual(self.run_main("budget", "set", "Dining", amount), 1)
        self.store.set_budget.assert_not_called()

    def test_blank_category_fails(self):
        self.assertEqual(self.run_main("budget", "set", "  ", "10"), 1)
        self.assertIn("category cannot be blank", self.err.getvalue())

    def test_list_budgets(self):
        self.store.budgets.return_value = {"Dining": Decimal("100.00")}
        self.run_main("budget", "list")
        self.assertEqual(self.out.getvalue(), "Dining: $100.00\n")

    def test_list_no_budgets(self):
        self.store.budgets.return_value = {}
        self.run_main("budget", "list")
        self.assertIn("No budgets set", self.out.getvalue())


@patch("tally.cli.report.format_report", return_value="REPORT TEXT")
@patch("tally.cli.report.build_report")
class ReportCommandTests(CommandTestCase):
    def test_report_for_given_month(self, build_report, format_report):
        code = self.run_main("report", "--month", "2026-11")

        self.assertEqual(code, 0)
        self.store.list_transactions.assert_called_once_with("2026-11")
        build_report.assert_called_once_with(
            self.store.list_transactions.return_value, self.store.budgets.return_value, "2026-11"
        )
        format_report.assert_called_once_with(build_report.return_value)
        self.assertEqual(self.out.getvalue(), "REPORT TEXT\n")

    @patch("tally.cli.today", return_value=dt.date(2026, 12, 7))
    def test_report_defaults_to_current_month(self, _today, build_report, format_report):
        self.run_main("report")
        self.assertEqual(build_report.call_args.args[2], "2026-12")

    def test_invalid_month_fails(self, build_report, format_report):
        code = self.run_main("report", "--month", "November")

        self.assertEqual(code, 1)
        self.assertIn("error: invalid month 'November'", self.err.getvalue())
        build_report.assert_not_called()


@patch("tally.cli.report.export_csv")
@patch("tally.cli.report.build_report")
class ExportCommandTests(CommandTestCase):
    def test_export_to_default_file(self, build_report, export_csv):
        build_report.return_value.month = "2026-11"
        build_report.return_value.lines = (1, 2)

        code = self.run_main("export", "--month", "2026-11")

        self.assertEqual(code, 0)
        export_csv.assert_called_once_with(
            build_report.return_value, Path("tally-report-2026-11.csv")
        )
        self.assertIn("Wrote 2 row(s) to tally-report-2026-11.csv", self.out.getvalue())

    def test_export_to_chosen_file(self, build_report, export_csv):
        self.run_main("export", "--month", "2026-11", "--output", "mine.csv")
        export_csv.assert_called_once_with(build_report.return_value, Path("mine.csv"))


class HelperTests(unittest.TestCase):
    def test_default_db_path_from_environment(self):
        with patch.dict(os.environ, {cli.DB_ENV_VAR: "custom.db"}):
            self.assertEqual(cli.default_db_path(), Path("custom.db"))

    def test_default_db_path_in_home_folder(self):
        with patch.dict(os.environ, clear=True), patch("pathlib.Path.home", return_value=Path("h")):
            self.assertEqual(cli.default_db_path(), Path("h") / ".tally" / "tally.db")

    @patch("tally.cli.Storage.open")
    def test_open_storage_uses_storage_open(self, storage_open):
        self.assertIs(cli.open_storage(Path("a.db")), storage_open.return_value)
        storage_open.assert_called_once_with(Path("a.db"))

    def test_today_returns_a_date(self):
        self.assertIsInstance(cli.today(), dt.date)

    @patch("tally.cli.main", return_value=3)
    def test_run_exits_with_main_return_code(self, main):
        with self.assertRaises(SystemExit) as ctx:
            cli.run()
        self.assertEqual(ctx.exception.code, 3)


if __name__ == "__main__":
    unittest.main()
