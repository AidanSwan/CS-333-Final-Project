import datetime as dt
import unittest
from decimal import Decimal

from tally import categorizer
from tally.categorizer import UNCATEGORIZED, Rule
from tally.errors import DuplicateRuleError, TallyError
from tally.models import Transaction


def txn(txn_id, description, category=None):
    return Transaction(dt.date(2026, 11, 1), description, Decimal("-1.00"), category, txn_id)


class CategorizeTests(unittest.TestCase):
    def test_keyword_match_is_case_insensitive(self):
        rules = [Rule("starbucks", "Dining")]
        self.assertEqual(categorizer.categorize("STARBUCKS STORE 1234", rules), "Dining")

    def test_keyword_can_appear_anywhere_in_description(self):
        rules = [Rule("Foods", "Groceries")]
        self.assertEqual(categorizer.categorize("whole foods market", rules), "Groceries")

    def test_first_matching_rule_wins(self):
        rules = [Rule("uber eats", "Dining"), Rule("uber", "Transport")]

        self.assertEqual(categorizer.categorize("UBER EATS ORDER", rules), "Dining")
        self.assertEqual(categorizer.categorize("UBER TRIP", rules), "Transport")

    def test_no_match_returns_uncategorized(self):
        rules = [Rule("starbucks", "Dining")]
        self.assertEqual(categorizer.categorize("SHELL OIL", rules), UNCATEGORIZED)

    def test_empty_rule_list_categorizes_nothing(self):
        self.assertEqual(categorizer.categorize("STARBUCKS", []), UNCATEGORIZED)


class MakeRuleTests(unittest.TestCase):
    def test_creates_rule_with_tidied_text(self):
        rule = categorizer.make_rule([], "  whole   foods ", " Groceries ")
        self.assertEqual(rule, Rule("whole foods", "Groceries"))

    def test_duplicate_keyword_rejected_ignoring_case(self):
        existing = [Rule("starbucks", "Dining")]
        with self.assertRaisesRegex(DuplicateRuleError, "'starbucks' already exists"):
            categorizer.make_rule(existing, "STARBUCKS", "Coffee")

    def test_same_category_different_keyword_allowed(self):
        existing = [Rule("starbucks", "Dining")]
        self.assertEqual(categorizer.make_rule(existing, "chipotle", "Dining").keyword, "chipotle")

    def test_blank_keyword_rejected(self):
        with self.assertRaisesRegex(TallyError, "keyword cannot be blank"):
            categorizer.make_rule([], "   ", "Dining")

    def test_blank_category_rejected(self):
        with self.assertRaisesRegex(TallyError, "category cannot be blank"):
            categorizer.make_rule([], "starbucks", "")


class CategorizeAllTests(unittest.TestCase):
    def test_assigns_categories_to_uncategorized_transactions(self):
        transactions = [txn(1, "STARBUCKS"), txn(2, "SHELL OIL")]
        rules = [Rule("starbucks", "Dining")]

        result = categorizer.categorize_all(transactions, rules)

        self.assertEqual(result, {1: "Dining", 2: UNCATEGORIZED})

    def test_already_categorized_transactions_are_left_alone(self):
        transactions = [txn(1, "STARBUCKS", "Coffee")]
        result = categorizer.categorize_all(transactions, [Rule("starbucks", "Dining")])
        self.assertEqual(result, {})

    def test_previously_unmatched_transactions_are_retried(self):
        transactions = [txn(1, "SHELL OIL", UNCATEGORIZED)]
        result = categorizer.categorize_all(transactions, [Rule("shell", "Transport")])
        self.assertEqual(result, {1: "Transport"})

    def test_unsaved_transactions_without_id_are_skipped(self):
        self.assertEqual(categorizer.categorize_all([txn(None, "STARBUCKS")], []), {})

    def test_rules_iterator_is_usable_for_every_transaction(self):
        transactions = [txn(1, "STARBUCKS"), txn(2, "STARBUCKS")]
        rules = iter([Rule("starbucks", "Dining")])

        result = categorizer.categorize_all(transactions, rules)

        self.assertEqual(result, {1: "Dining", 2: "Dining"})

    def test_needs_category(self):
        self.assertTrue(categorizer.needs_category(None))
        self.assertTrue(categorizer.needs_category(""))
        self.assertTrue(categorizer.needs_category(UNCATEGORIZED))
        self.assertFalse(categorizer.needs_category("Dining"))


if __name__ == "__main__":
    unittest.main()
