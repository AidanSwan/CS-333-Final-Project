import dataclasses
import datetime as dt
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tally.categorizer import Rule
from tally.errors import DuplicateRuleError
from tally.models import Transaction
from tally.storage import Storage


def txn(day, description, amount, category=None):
    return Transaction(day, description, Decimal(amount), category)


COFFEE = txn(dt.date(2026, 11, 2), "STARBUCKS", "-5.75")
GAS = txn(dt.date(2026, 11, 12), "SHELL OIL", "-45.00")
DEC = txn(dt.date(2026, 12, 1), "WHOLE FOODS", "-55.00")


class StorageTestCase(unittest.TestCase):
    def setUp(self):
        self.store = Storage.in_memory()
        self.addCleanup(self.store.close)


class TransactionStorageTests(StorageTestCase):
    def test_save_then_load_returns_same_transaction(self):
        self.store.add_transactions([COFFEE])

        [loaded] = self.store.list_transactions()

        self.assertIsNotNone(loaded.id)
        self.assertEqual(dataclasses.replace(loaded, id=None), COFFEE)
        self.assertIsInstance(loaded.amount, Decimal)
        self.assertEqual(str(loaded.amount), "-5.75")

    def test_add_returns_number_of_new_rows(self):
        self.assertEqual(self.store.add_transactions([COFFEE, GAS]), 2)

    def test_same_date_amount_and_description_is_a_duplicate(self):
        self.store.add_transactions([COFFEE])

        added = self.store.add_transactions([txn(dt.date(2026, 11, 2), "STARBUCKS", "-5.75")])

        self.assertEqual(added, 0)
        self.assertEqual(self.store.count_transactions(), 1)

    def test_duplicates_within_one_batch_are_collapsed(self):
        self.assertEqual(self.store.add_transactions([COFFEE, COFFEE]), 1)

    def test_differing_field_is_not_a_duplicate(self):
        self.store.add_transactions([COFFEE])
        variants = [
            dataclasses.replace(COFFEE, date=dt.date(2026, 11, 3)),
            dataclasses.replace(COFFEE, amount=Decimal("-5.76")),
            dataclasses.replace(COFFEE, description="STARBUCKS #2"),
        ]

        self.assertEqual(self.store.add_transactions(variants), 3)

    def test_query_by_month_returns_only_that_month(self):
        self.store.add_transactions([DEC, GAS, COFFEE])

        november = self.store.list_transactions("2026-11")

        self.assertEqual([t.description for t in november], ["STARBUCKS", "SHELL OIL"])
        self.assertEqual(len(self.store.list_transactions()), 3)
        self.assertEqual(self.store.list_transactions("2027-01"), [])

    def test_set_categories_updates_rows(self):
        self.store.add_transactions([COFFEE, GAS])
        coffee_id, gas_id = (t.id for t in self.store.list_transactions())

        self.store.set_categories({coffee_id: "Dining", gas_id: "Transport"})

        categories = [t.category for t in self.store.list_transactions()]
        self.assertEqual(categories, ["Dining", "Transport"])


class RuleStorageTests(StorageTestCase):
    def test_rules_listed_in_insertion_order(self):
        self.store.add_rule(Rule("uber eats", "Dining"))
        self.store.add_rule(Rule("uber", "Transport"))

        self.assertEqual(
            self.store.list_rules(), [Rule("uber eats", "Dining"), Rule("uber", "Transport")]
        )

    def test_duplicate_keyword_rejected_case_insensitively(self):
        self.store.add_rule(Rule("starbucks", "Dining"))
        with self.assertRaises(DuplicateRuleError):
            self.store.add_rule(Rule("STARBUCKS", "Coffee"))

    def test_remove_rule(self):
        self.store.add_rule(Rule("starbucks", "Dining"))

        self.assertTrue(self.store.remove_rule("Starbucks"))
        self.assertEqual(self.store.list_rules(), [])
        self.assertFalse(self.store.remove_rule("starbucks"))


class BudgetStorageTests(StorageTestCase):
    def test_set_and_read_budget(self):
        self.store.set_budget("Dining", Decimal("100.00"))
        self.assertEqual(self.store.budgets(), {"Dining": Decimal("100.00")})

    def test_setting_again_replaces_limit(self):
        self.store.set_budget("Dining", Decimal("100.00"))
        self.store.set_budget("Dining", Decimal("150.00"))
        self.assertEqual(self.store.budgets(), {"Dining": Decimal("150.00")})


class FileStorageTests(unittest.TestCase):
    def test_open_creates_parent_folder_and_persists(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = Path(tmp) / "nested" / "tally.db"

            with Storage.open(path) as store:
                store.add_transactions([COFFEE])
            with Storage.open(path) as store:
                count = store.count_transactions()

            self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
