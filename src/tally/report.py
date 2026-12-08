import csv
import datetime as dt
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TextIO

from tally import budget
from tally.budget import BudgetLine
from tally.errors import TallyError
from tally.models import Transaction

MONTH_PATTERN = re.compile(r"^(\d{4})-(\d{2})$")
CSV_HEADER = ("category", "spent", "budget", "remaining", "status")


def parse_month(text: str) -> tuple[int, int]:
    match = MONTH_PATTERN.match(text.strip())
    if not match or not 1 <= int(match.group(2)) <= 12:
        raise TallyError(f"invalid month {text!r}; expected YYYY-MM, e.g. 2026-11")
    return int(match.group(1)), int(match.group(2))


def normalize_month(text: str) -> str:
    year, month = parse_month(text)
    return f"{year:04d}-{month:02d}"


def current_month(today: dt.date) -> str:
    return f"{today.year:04d}-{today.month:02d}"


def transactions_in_month(transactions: Iterable[Transaction], month: str) -> list[Transaction]:
    year, mon = parse_month(month)
    return [t for t in transactions if t.date.year == year and t.date.month == mon]


@dataclass(frozen=True)
class MonthlyReport:
    month: str
    lines: tuple[BudgetLine, ...]
    transaction_count: int

    @property
    def is_empty(self) -> bool:
        return self.transaction_count == 0

    @property
    def total_spent(self) -> Decimal:
        return sum((line.spent for line in self.lines), budget.ZERO)

    @property
    def over_budget(self) -> tuple[BudgetLine, ...]:
        return tuple(line for line in self.lines if line.over_budget)


def build_report(
    transactions: Iterable[Transaction], budgets: Mapping[str, Decimal], month: str
) -> MonthlyReport:
    month = normalize_month(month)
    selected = transactions_in_month(transactions, month)
    if not selected:
        return MonthlyReport(month=month, lines=(), transaction_count=0)
    lines = budget.compare(budget.spending_by_category(selected), budgets)
    return MonthlyReport(month=month, lines=tuple(lines), transaction_count=len(selected))


def format_money(value: Decimal | None) -> str:
    return "-" if value is None else f"{value:,.2f}"


def format_report(report: MonthlyReport) -> str:
    if report.is_empty:
        return f"No transactions found for {report.month}."

    width = max(len("Category"), *(len(line.category) for line in report.lines))
    header = f"{'Category':<{width}}  {'Spent':>12}  {'Budget':>12}  {'Remaining':>12}  Status"
    rule = "-" * len(header)
    out = [f"Tally report for {report.month}", "", header, rule]
    for line in report.lines:
        out.append(
            f"{line.category:<{width}}  {format_money(line.spent):>12}  "
            f"{format_money(line.limit):>12}  {format_money(line.remaining):>12}  {line.status}"
        )
    out += [rule, f"{'Net total':<{width}}  {format_money(report.total_spent):>12}", ""]

    if report.over_budget:
        for line in report.over_budget:
            out.append(f"Over budget: {line.category} by ${format_money(-line.remaining)}")
    else:
        out.append("No categories are over budget.")
    return "\n".join(out)


def report_rows(report: MonthlyReport) -> list[list[str]]:
    def text(value: Decimal | None) -> str:
        return "" if value is None else str(value)

    return [
        [line.category, text(line.spent), text(line.limit), text(line.remaining), line.status]
        for line in report.lines
    ]


def write_csv(report: MonthlyReport, stream: TextIO) -> None:
    writer = csv.writer(stream)
    writer.writerow(CSV_HEADER)
    writer.writerows(report_rows(report))


def export_csv(report: MonthlyReport, path: str | Path) -> None:
    try:
        with open(path, "w", encoding="utf-8", newline="") as handle:
            write_csv(report, handle)
    except OSError as exc:
        raise TallyError(f"cannot write {path}: {exc.strerror or exc}") from exc
