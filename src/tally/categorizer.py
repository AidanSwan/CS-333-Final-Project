from collections.abc import Iterable
from dataclasses import dataclass

from tally.errors import DuplicateRuleError, TallyError
from tally.models import Transaction

UNCATEGORIZED = "Uncategorized"


@dataclass(frozen=True)
class Rule:
    
    keyword: str
    category: str

    def matches(self, description: str) -> bool:
        return self.keyword.casefold() in description.casefold()


def _squash(text: str) -> str:
    return " ".join(text.split())


def make_rule(existing: Iterable[Rule], keyword: str, category: str) -> Rule:

    keyword = _squash(keyword)
    category = _squash(category)
    if not keyword:
        raise TallyError("rule keyword cannot be blank")
    if not category:
        raise TallyError("rule category cannot be blank")
    for rule in existing:
        if rule.keyword.casefold() == keyword.casefold():
            raise DuplicateRuleError(
                f"a rule for keyword {rule.keyword!r} already exists (-> {rule.category})"
            )
    return Rule(keyword=keyword, category=category)

def categorize(description: str, rules: Iterable[Rule]) -> str:
    for rule in rules:
        if rule.matches(description):
            return rule.category
    return UNCATEGORIZED

def needs_category(category: str | None) -> bool:
    return not category or category == UNCATEGORIZED


def categorize_all(transactions: Iterable[Transaction], rules: Iterable[Rule]) -> dict[int, str]:

    rules = list(rules)
    return {
        txn.id: categorize(txn.description, rules)
        for txn in transactions
        if txn.id is not None and needs_category(txn.category)
    }