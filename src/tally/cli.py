import argparse
import datetime as dt
import os
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from tally import __version__, budget, categorizer, parsers, report
from tally.errors import TallyError
from tally.storage import Storage

DB_ENV_VAR = "TALLY_DB"

def default_db_path() -> Path:
    env = os.environ.get(DB_ENV_VAR)
    return Path(env) if env else Path.home() / ".tally" / "tally.db"

def open_storage(path: Path) -> Storage:
    return Storage.open(path)

def today() -> dt.date:
    return dt.date.today()

def cmd_import(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    transactions = parsers.parse_file(args.file, args.bank)
    added = store.add_transactions(transactions)
    skipped = len(transactions) - added
    print(
        f"Imported {added} new transaction(s) from {args.file} "
        f"({skipped} duplicate(s) skipped).",
        file=out,
    )
    return 0

def cmd_categorize(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    rules = store.list_rules()
    assignments = categorizer.categorize_all(store.list_transactions(), rules)
    store.set_categories(assignments)
    unmatched = sum(1 for c in assignments.values() if c == categorizer.UNCATEGORIZED)
    print(
        f"Categorized {len(assignments) - unmatched} transaction(s); "
        f"{unmatched} left as {categorizer.UNCATEGORIZED}.",
        file=out,
    )
    return 0

def cmd_rules_add(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    rule = categorizer.make_rule(store.list_rules(), args.keyword, args.category)
    store.add_rule(rule)
    print(f"Added rule: {rule.keyword!r} -> {rule.category}", file=out)
    return 0

def cmd_rules_list(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    rules = store.list_rules()
    if not rules:
        print("No rules defined. Add one with: tally rules add <keyword> <category>", file=out)
    for number, rule in enumerate(rules, start=1):
        print(f"{number:>3}. {rule.keyword!r} -> {rule.category}", file=out)
    return 0

def cmd_rules_remove(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    if not store.remove_rule(args.keyword):
        raise TallyError(f"no rule with keyword {args.keyword!r}")
    print(f"Removed rule {args.keyword!r}.", file=out)
    return 0

def cmd_budget_set(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    category = " ".join(args.category.split())
    if not category:
        raise TallyError("budget category cannot be blank")
    amount = budget.parse_limit(args.amount)
    store.set_budget(category, amount)
    print(f"Budget for {category} set to ${report.format_money(amount)} per month.", file=out)
    return 0

def cmd_budget_list(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    budgets = store.budgets()
    if not budgets:
        print("No budgets set. Add one with: tally budget set <category> <amount>", file=out)
    for category, amount in budgets.items():
        print(f"{category}: ${report.format_money(amount)}", file=out)
    return 0

def _build_month_report(args: argparse.Namespace, store: Storage) -> report.MonthlyReport:
    month = report.normalize_month(args.month or report.current_month(today()))
    return report.build_report(store.list_transactions(month), store.budgets(), month)


def cmd_report(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    print(report.format_report(_build_month_report(args, store)), file=out)
    return 0

def cmd_export(args: argparse.Namespace, store: Storage, out: TextIO) -> int:
    monthly = _build_month_report(args, store)
    path = args.output or Path(f"tally-report-{monthly.month}.csv")
    report.export_csv(monthly, path)
    print(f"Wrote {len(monthly.lines)} row(s) to {path}.", file=out)
    return 0

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tally", description="Track spending from bank CSV exports against a budget."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--db", type=Path, help=f"database file (default: ${DB_ENV_VAR} or ~/.tally/tally.db)"
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = commands.add_parser("import", help="import a bank CSV export")
    p.add_argument("file", type=Path, help="CSV file exported from your bank")
    p.add_argument(
        "--bank",
        required=True,
        type=str.lower,
        choices=parsers.supported_banks(),
        help="which bank's column layout the file uses",
    )
    p.set_defaults(handler=cmd_import)

    p = commands.add_parser("categorize", help="categorize uncategorized transactions")
    p.set_defaults(handler=cmd_categorize)

    rules = commands.add_parser("rules", help="manage keyword -> category rules")
    rule_commands = rules.add_subparsers(dest="rules_command", required=True, metavar="ACTION")
    p = rule_commands.add_parser("add", help="add a rule")
    p.add_argument("keyword", help="text to look for in the description (case insensitive)")
    p.add_argument("category", help="category to assign")
    p.set_defaults(handler=cmd_rules_add)
    p = rule_commands.add_parser("list", help="list rules in match order")
    p.set_defaults(handler=cmd_rules_list)
    p = rule_commands.add_parser("remove", help="remove a rule")
    p.add_argument("keyword")
    p.set_defaults(handler=cmd_rules_remove)

    budgets = commands.add_parser("budget", help="manage monthly budgets")
    budget_commands = budgets.add_subparsers(dest="budget_command", required=True, metavar="ACTION")
    p = budget_commands.add_parser("set", help="set a category's monthly limit")
    p.add_argument("category")
    p.add_argument("amount", help="monthly limit in dollars, e.g. 250 or 99.50")
    p.set_defaults(handler=cmd_budget_set)
    p = budget_commands.add_parser("list", help="list budgets")
    p.set_defaults(handler=cmd_budget_list)

    for name, handler, text in (
        ("report", cmd_report, "print the monthly budget report"),
        ("export", cmd_export, "write the monthly report to a CSV file"),
    ):
        p = commands.add_parser(name, help=text)
        p.add_argument("--month", help="month as YYYY-MM (default: current month)")
        if name == "export":
            p.add_argument("-o", "--output", type=Path, help="output file")
        p.set_defaults(handler=handler)

    return parser

def main(
    argv: Sequence[str] | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr

    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1

    try:
        store = open_storage(args.db or default_db_path())
    except (OSError, sqlite3.Error) as exc:
        print(f"error: cannot open database: {exc}", file=err)
        return 1

    try:
        return args.handler(args, store, out)
    except TallyError as exc:
        print(f"error: {exc}", file=err)
        return 1
    finally:
        store.close()

def run() -> None:
    sys.exit(main())
