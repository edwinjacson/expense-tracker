"""Domain models and money parsing. Pure logic: no database and no printing."""  # module docstring: what this file is responsible for

from __future__ import annotations  # lets modern type hints such as `int | None` be used in annotations

from dataclasses import dataclass  # decorator that auto-writes __init__, __repr__ and __eq__ for a class
from datetime import date  # calendar date type holding year, month and day
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation  # exact decimal maths, rounding rule, and the error for bad input
from typing import Final  # marks a name as a constant so type checkers flag any reassignment

CATEGORIES: Final[frozenset[str]] = frozenset(  # the only categories we allow; frozenset is an immutable set with fast lookups
    {"food", "transport", "housing", "utilities", "entertainment", "health", "other"}  # the allowed category names
)
MAX_DESCRIPTION_LENGTH: Final[int] = 200  # longest allowed description, measured in characters
MAX_AMOUNT: Final[Decimal] = Decimal("1000000000")  # ceiling that catches typos such as an extra zero
CENT: Final[Decimal] = Decimal("0.01")  # one cent; quantize() uses it to force exactly two decimal places


class InvalidExpenseError(ValueError):  # our own error type; subclassing ValueError lets generic handlers catch it too
    """Raised when input breaks a business rule."""  # docstring shown by help(InvalidExpenseError)


def parse_amount(raw: str) -> Decimal:  # convert text such as " 12.5 " into a validated, exact Decimal
    """Parse and validate a money amount typed by the user."""  # docstring describing the purpose
    try:  # attempt the conversion; bad text raises InvalidOperation instead of crashing the program
        amount = Decimal(raw.strip())  # remove surrounding spaces, then parse; Decimal avoids float rounding errors
    except (InvalidOperation, AttributeError):  # AttributeError happens if raw is not a string at all
        raise InvalidExpenseError(f"amount is not a number: {raw!r}") from None  # our friendly message; from None hides the inner traceback
    if not amount.is_finite():  # Decimal accepts 'NaN' and 'Infinity', which are not real money amounts
        raise InvalidExpenseError("amount must be a finite number")  # reject them
    if amount <= 0:  # an expense must be strictly positive; refunds would need their own feature
        raise InvalidExpenseError("amount must be greater than zero")  # explain the rule
    if amount > MAX_AMOUNT:  # guard against unrealistically large values
        raise InvalidExpenseError(f"amount must be at most {MAX_AMOUNT}")  # state the limit in the message
    if amount.as_tuple().exponent < -2:  # exponent counts places after the decimal point; -3 means three decimals
        raise InvalidExpenseError("amount can have at most two decimal places")  # money has cents, not fractions of cents
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)  # give exactly two decimals, e.g. 12 becomes 12.00


@dataclass(frozen=True)  # frozen=True makes instances read-only after creation, preventing accidental changes
class Expense:
    """One recorded spending event."""  # class docstring

    amount: Decimal  # money as an exact Decimal, never a float
    category: str  # must be one of CATEGORIES
    description: str  # what the money was spent on
    spent_on: date  # the day the money was spent
    id: int | None = None  # database primary key; None until the record has been saved

    def __post_init__(self) -> None:  # dataclass hook that runs right after the generated __init__; the place to validate
        """Reject invalid values so an invalid Expense can never exist."""  # docstring explaining the guard
        if self.amount <= 0:  # checked again here so Expense is safe even when built directly, not only via parse_amount
            raise InvalidExpenseError("amount must be greater than zero")  # same rule as parse_amount
        if self.category not in CATEGORIES:  # membership test against the allowed set
            raise InvalidExpenseError(f"unknown category: {self.category!r}")  # !r adds quotes so typos stand out
        if not self.description.strip():  # strip() removes spaces; an empty result is falsy, so `not` catches it
            raise InvalidExpenseError("description cannot be empty")  # tell the user what went wrong
        if len(self.description) > MAX_DESCRIPTION_LENGTH:  # count characters and compare with the limit
            raise InvalidExpenseError(f"description must be at most {MAX_DESCRIPTION_LENGTH} characters")  # state the limit
