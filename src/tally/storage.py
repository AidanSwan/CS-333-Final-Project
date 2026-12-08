import datetime as dt
import sqlite3
from collections.abc import Iterable, Mapping
from decimal import Decimal
from pathlib import Path
from typing import Self

from tally.categorizer import Rule
from tally.errors import DuplicateRuleError
from tally.models import Transaction

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id          INTEGER PRIMARY KEY,
    date        TEXT NOT NULL,
    description TEXT NOT NULL,
    amount      TEXT NOT NULL,
    category    TEXT,
    UNIQUE (date, amount, description)
);
CREATE TABLE IF NOT EXISTS rules (
    id       INTEGER PRIMARY KEY,
    keyword  TEXT NOT NULL UNIQUE COLLATE NOCASE,
    category TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS budgets (
    category TEXT PRIMARY KEY,
    amount   TEXT NOT NULL
);
"""

class Storage:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.connection.executescript(SCHEMA)

    @classmethod
    def open(cls, path: str | Path) -> Self:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(sqlite3.connect(path))

    @classmethod
    def in_memory(cls) -> Self:
        return cls(sqlite3.connect(":memory:"))

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def add_transactions(self, transactions: Iterable[Transaction]) -> int:

        inserted = 0
        with self.connection:
            for txn in transactions:
                cursor = self.connection.execute(
                    "INSERT OR IGNORE INTO transactions (date, description, amount, category) "
                    "VALUES (?, ?, ?, ?)",
                    (txn.date.isoformat(), txn.description, str(txn.amount), txn.category),
                )
                inserted += cursor.rowcount
        return inserted

    def list_transactions(self, month: str | None = None) -> list[Transaction]:
        query = "SELECT id, date, description, amount, category FROM transactions"
        params: tuple[str, ...] = ()
        if month is not None:
            query += " WHERE date LIKE ?"
            params = (f"{month}-%",)
        query += " ORDER BY date, id"
        return [
            Transaction(
                id=row[0],
                date=dt.date.fromisoformat(row[1]),
                description=row[2],
                amount=Decimal(row[3]),
                category=row[4],
            )
            for row in self.connection.execute(query, params)
        ]

    def count_transactions(self) -> int:
        return self.connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

    def set_categories(self, assignments: Mapping[int, str]) -> None:
        with self.connection:
            self.connection.executemany(
                "UPDATE transactions SET category = ? WHERE id = ?",
                [(category, txn_id) for txn_id, category in assignments.items()],
            )

    def list_rules(self) -> list[Rule]:
        rows = self.connection.execute("SELECT keyword, category FROM rules ORDER BY id")
        return [Rule(keyword=row[0], category=row[1]) for row in rows]

    def add_rule(self, rule: Rule) -> None:
        try:
            with self.connection:
                self.connection.execute(
                    "INSERT INTO rules (keyword, category) VALUES (?, ?)",
                    (rule.keyword, rule.category),
                )
        except sqlite3.IntegrityError:
            message = f"a rule for keyword {rule.keyword!r} already exists"
            raise DuplicateRuleError(message) from None

    def remove_rule(self, keyword: str) -> bool:
        with self.connection:
            cursor = self.connection.execute("DELETE FROM rules WHERE keyword = ?", (keyword,))
        return cursor.rowcount > 0

    def set_budget(self, category: str, amount: Decimal) -> None:
        with self.connection:
            self.connection.execute(
                "INSERT INTO budgets (category, amount) VALUES (?, ?) "
                "ON CONFLICT(category) DO UPDATE SET amount = excluded.amount",
                (category, str(amount)),
            )

    def budgets(self) -> dict[str, Decimal]:
        rows = self.connection.execute("SELECT category, amount FROM budgets ORDER BY category")
        return {row[0]: Decimal(row[1]) for row in rows}
