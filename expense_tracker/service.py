"""Application logic: validates input and coordinates storage. The CLI talks to this layer, not to SQL."""  # module purpose

from __future__ import annotations  # modern annotations on older tools

import calendar  # standard library helpers for calendar facts, such as days in a month
import logging  # logging for this module
from collections.abc import Iterable  # type for any sequence or generator of values
from datetime import date  # calendar date type
from decimal import Decimal  # exact money type

from expense_tracker.models import Expense, InvalidExpenseError, parse_amount  # domain objects, error type and parser
from expense_tracker.storage import ExpenseRepository  # the storage class this service depends on

logger = logging.getLogger(__name__)  # logger named "expense_tracker.service"


class ExpenseService:  # business operations, independent of how the CLI looks
    """Validates and performs expense operations using a repository it is given."""  # class docstring

    def __init__(self, repository: ExpenseRepository) -> None:  # dependency injection: the caller supplies the storage
        self._repo = repository  # keep a private reference; the leading underscore marks it as internal

    def record(  # validate raw text input and save it
        self,
        *,  # keyword-only arguments keep calls readable
        amount: str,  # the amount exactly as typed, e.g. "12.5"
        category: str,  # the category as typed, e.g. " Food "
        description: str,  # free text
        spent_on: date | None = None,  # optional date; None means today
    ) -> Expense:
        """Validate the input, then store it as a new expense."""  # docstring
        expense = Expense(  # constructing the Expense runs __post_init__ validation automatically
            amount=parse_amount(amount),  # validate and convert the amount text into a two-decimal Decimal
            category=category.strip().lower(),  # normalise so " Food " and "food" are the same category
            description=description.strip(),  # remove spaces at both ends
            spent_on=date.today() if spent_on is None else spent_on,  # default to today when no date was given
        )
        logger.debug("Recording expense: %s", expense)  # debug-only message showing the validated object
        return self._repo.add(expense)  # save it and return the copy that now has an id

    def list_expenses(  # return expenses matching optional filters
        self,
        *,
        category: str | None = None,  # optional category filter
        start: date | None = None,  # optional lower date bound
        end: date | None = None,  # optional upper date bound
    ) -> list[Expense]:
        """Return matching expenses, newest first."""  # docstring
        normalised = category.strip().lower() if category else None  # same normalisation as record(); empty text becomes None
        return self._repo.list_expenses(category=normalised, start=start, end=end)  # delegate the query to storage

    def remove(self, expense_id: int) -> bool:  # delete an expense by id
        """Delete an expense. Returns False if the id did not exist."""  # docstring
        if expense_id <= 0:  # database ids start at 1, so zero or negative numbers are caller mistakes
            raise InvalidExpenseError("id must be a positive integer")  # reject them early with a clear message
        return self._repo.delete(expense_id)  # True when a row was actually deleted

    def monthly_summary(self, year: int, month: int) -> dict[str, Decimal]:  # total spending per category for one month
        """Return each category's total for the given calendar month."""  # docstring
        if not 1 <= month <= 12:  # a chained comparison reads like maths: month is between 1 and 12
            raise InvalidExpenseError("month must be between 1 and 12")  # explain the valid range
        last_day = calendar.monthrange(year, month)[1]  # monthrange returns (weekday of day 1, days in month); [1] picks the count
        return self._repo.totals_by_category(  # ask storage for totals in the date range
            date(year, month, 1),  # first day of the month
            date(year, month, last_day),  # last day of the month, so February and leap years are handled
        )

    @staticmethod  # no self needed; this is a plain calculation
    def sum_amounts(amounts: Iterable[Decimal]) -> Decimal:  # add up a collection of Decimal amounts
        """Add amounts together exactly."""  # docstring
        return sum(amounts, Decimal("0"))  # start from Decimal 0 so the result is a Decimal, not an int
