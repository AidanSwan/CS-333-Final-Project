from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from tally.categorizer import UNCATEGORIZED
from tally.errors import TallyError
from tally.models import Transaction
from tally.parsers import parse_amount

ZERO = Decimal("0.00")

STATUS_OK = "ok"
STATUS_OVER = "over budget"
STATUS_UNBUDGETED = "unbudgeted"

@dataclass(frozen=True)
class BudgetLine:
    
    category: str
    spent: Decimal
    limit: Decimal | None = None

    @property
    def unbudgeted(self) -> bool:
        return self.limit is None

    @property
    def remaining(self) -> Decimal | None:
        return None if self.limit is None else self.limit - self.spent

    @property
    def over_budget(self) -> bool:
        # Spending exactly the limit is fine; one cent more is over.
        return self.limit is not None and self.spent > self.limit

    @property
    def status(self) -> str:
        if self.limit is None:
            return STATUS_UNBUDGETED
        return STATUS_OVER if self.over_budget else STATUS_OK


def parse_limit(text: str) -> Decimal:

    amount = parse_amount(text)
    if amount <= 0:
        raise TallyError("budget amount must be greater than zero")
    return amount


def spending_by_category(transactions: Iterable[Transaction]) -> dict[str, Decimal]:

    totals: dict[str, Decimal] = {}
    for txn in transactions:
        category = txn.category or UNCATEGORIZED
        totals[category] = totals.get(category, ZERO) - txn.amount
    return totals


def _sort_key(category: str) -> tuple[bool, str]:
    return (category == UNCATEGORIZED, category.casefold())


def compare(spending: Mapping[str, Decimal], budgets: Mapping[str, Decimal]) -> list[BudgetLine]:
    
    categories = sorted(set(spending) | set(budgets), key=_sort_key)
    return [BudgetLine(c, spending.get(c, ZERO), budgets.get(c)) for c in categories]