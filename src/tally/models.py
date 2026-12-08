import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

@dataclass(frozen=True)
class Transaction:
    
    date: dt.date
    description: str
    amount: Decimal
    category: str | None = None
    id: int | None = None