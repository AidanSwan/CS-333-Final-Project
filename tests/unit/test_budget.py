import datetime as dt
import unittest
from decimal import Decimal

from tally import budget
from tally.budget import BudgetLine
from tally.categorizer import UNCATEGORIZED
from tally.errors import TallyError
from tally.models import Transaction


def txn(amount, category):
    return Transaction(dt.date(2026, 11, 1), "X", Decimal(amount), category)


class BudgetLineTests(unittest.TestCase):
    def test_remaining_is_limit_minus_spent(self):
        line = BudgetLine("Dining", Decimal("60.25"), Decimal("100.00"))
        self.assertEqual(line.remaining, Decimal("39.75"))

    def test_exactly_at_limit_is_not_over_budget(self):
        line = BudgetLine("Dining", Decimal("100.00"), Decimal("100.00"))

        self.assertFalse(line.over_budget)
        self.assertEqual(line.remaining, Decimal("0.00"))
        self.assertEqual(line.status, budget.STATUS_OK)

    def test_one_cent_over_limit_is_over_budget(self):
        line = BudgetLine("Dining", Decimal("100.01"), Decimal("100.00"))

        self.assertTrue(line.over_budget)
        self.assertEqual(line.remaining, Decimal("-0.01"))
        self.assertEqual(line.status, budget.STATUS_OVER)

    def test_one_cent_under_limit_is_ok(self):
        line = BudgetLine("Dining", Decimal("99.99"), Decimal("100.00"))
        self.assertFalse(line.over_budget)

    def test_category_without_budget_is_unbudgeted(self):
        line = BudgetLine("Hobbies", Decimal("500.00"))

        self.assertTrue(line.unbudgeted)
        self.assertIsNone(line.remaining)
        self.assertFalse(line.over_budget)
        self.assertEqual(line.status, budget.STATUS_UNBUDGETED)


class SpendingTests(unittest.TestCase):
    def test_purchases_add_to_spending(self):
        result = budget.spending_by_category([txn("-5.75", "Dining"), txn("-14.25", "Dining")])
        self.assertEqual(result, {"Dining": Decimal("20.00")})

    def test_refunds_reduce_spending(self):
        transactions = [txn("-82.40", "Groceries"), txn("12.40", "Groceries")]
        result = budget.spending_by_category(transactions)
        self.assertEqual(result, {"Groceries": Decimal("70.00")})

    def test_missing_category_counts_as_uncategorized(self):
        result = budget.spending_by_category([txn("-3.00", None)])
        self.assertEqual(result, {UNCATEGORIZED: Decimal("3.00")})

    def test_no_transactions_gives_no_spending(self):
        self.assertEqual(budget.spending_by_category([]), {})


class CompareTests(unittest.TestCase):
    def test_includes_budgeted_categories_with_no_spending(self):
        lines = budget.compare({}, {"Travel": Decimal("200.00")})
        self.assertEqual(lines, [BudgetLine("Travel", Decimal("0.00"), Decimal("200.00"))])

    def test_includes_unbudgeted_spending(self):
        lines = budget.compare({"Hobbies": Decimal("15.00")}, {})
        self.assertEqual(lines, [BudgetLine("Hobbies", Decimal("15.00"), None)])

    def test_sorted_by_name_with_uncategorized_last(self):
        spending = {UNCATEGORIZED: Decimal("1"), "groceries": Decimal("1"), "Dining": Decimal("1")}
        names = [line.category for line in budget.compare(spending, {"Auto": Decimal("9")})]
        self.assertEqual(names, ["Auto", "Dining", "groceries", UNCATEGORIZED])


class ParseLimitTests(unittest.TestCase):
    def test_valid_limit(self):
        self.assertEqual(budget.parse_limit("$250"), Decimal("250.00"))

    def test_zero_and_negative_rejected(self):
        for text in ("0", "-10"):
            with self.subTest(text=text), self.assertRaisesRegex(TallyError, "greater than zero"):
                budget.parse_limit(text)

    def test_non_numeric_rejected(self):
        with self.assertRaises(TallyError):
            budget.parse_limit("lots")


if __name__ == "__main__":
    unittest.main()
