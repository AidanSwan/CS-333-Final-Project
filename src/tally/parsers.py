import csv
import datetime as dt
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TextIO

from tally.errors import ParseError
from tally.models import Transaction

CENT = Decimal("0.01")
DATE_FORMATS = (
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%Y/%m/%d",
    "%d %b %Y",
    "%b %d, %Y",
)


@dataclass(frozen=True)
class BankLayout:
    
    date: str
    description: str
    amount: str | None = None
    debit: str | None = None
    credit: str | None = None
    charges_positive: bool = False

    @property
    def required_columns(self) -> tuple[str, ...]:
        if self.amount is not None:
            return (self.date, self.description, self.amount)
        return (self.date, self.description, self.debit, self.credit)


BANK_LAYOUTS: dict[str, BankLayout] = {
    "chase": BankLayout(date="Posting Date", description="Description", amount="Amount"),
    "capitalone": BankLayout(
        date="Transaction Date", description="Description", debit="Debit", credit="Credit"
    ),
    "discover": BankLayout(
        date="Trans. Date", description="Description", amount="Amount", charges_positive=True
    ),
    "generic": BankLayout(date="Date", description="Description", amount="Amount"),
}


def supported_banks() -> list[str]:
    return sorted(BANK_LAYOUTS)


def get_layout(bank: str) -> BankLayout:
    try:
        return BANK_LAYOUTS[bank.strip().lower()]
    except KeyError:
        raise ParseError(
            f"unknown bank {bank!r}; supported banks: {', '.join(supported_banks())}"
        ) from None


def _clean(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def parse_amount(text: str | None) -> Decimal:
    raw = _clean(text)
    if not raw:
        raise ParseError("amount is blank")

    cleaned = raw
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1]
    cleaned = cleaned.replace("$", "").replace(",", "").strip()

    try:
        value = Decimal(cleaned)
        if not value.is_finite():
            raise InvalidOperation
        rounded = value.quantize(CENT)
    except InvalidOperation:
        raise ParseError(f"invalid amount {raw!r}") from None
    if rounded != value:
        raise ParseError(f"amount {raw!r} has fractions of a cent")
    return -rounded if negative else rounded


def parse_date(text: str | None) -> dt.date:
    raw = _clean(text)
    if not raw:
        raise ParseError("date is blank")
    for fmt in DATE_FORMATS:
        try:
            return dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ParseError(f"unrecognized date {raw!r}")


def _row_amount(row: Mapping[str, object], layout: BankLayout) -> Decimal:
    if layout.amount is not None:
        amount = parse_amount(row.get(layout.amount))
        return -amount if layout.charges_positive else amount

    debit = _clean(row.get(layout.debit))
    credit = _clean(row.get(layout.credit))
    if debit and credit:
        raise ParseError("row has both a debit and a credit")
    if debit:
        return -abs(parse_amount(debit))
    if credit:
        return abs(parse_amount(credit))
    raise ParseError("row has neither a debit nor a credit")


def parse_row(row: Mapping[str, object], layout: BankLayout) -> Transaction:
    date = parse_date(row.get(layout.date))
    description = " ".join(_clean(row.get(layout.description)).split())
    if not description:
        raise ParseError("description is blank")
    return Transaction(date=date, description=description, amount=_row_amount(row, layout))


def _is_blank(row: Mapping[str | None, object]) -> bool:
    # csv.DictReader stores surplus fields under the key None; ignore them.
    return all(not _clean(value) for key, value in row.items() if key is not None)


def parse_csv(stream: Iterable[str] | TextIO, bank: str) -> list[Transaction]:
    layout = get_layout(bank)
    reader = csv.DictReader(stream)
    if reader.fieldnames is None:
        raise ParseError("CSV file is empty")
    reader.fieldnames = [name.strip() for name in reader.fieldnames]

    missing = [col for col in layout.required_columns if col not in reader.fieldnames]
    if missing:
        raise ParseError(f"missing required column(s) for {bank}: {', '.join(missing)}")

    transactions = []
    for row in reader:
        if _is_blank(row):
            continue
        try:
            transactions.append(parse_row(row, layout))
        except ParseError as exc:
            raise ParseError(f"line {reader.line_num}: {exc}") from exc
    return transactions


def parse_file(path: str | Path, bank: str) -> list[Transaction]:
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            return parse_csv(handle, bank)
    except OSError as exc:
        raise ParseError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise ParseError(f"{path} is not a UTF-8 text file") from exc