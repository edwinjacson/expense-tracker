"""SQLite persistence layer. This is the only module that knows SQL exists."""  # docstring: this module owns all database code

from __future__ import annotations  # allows forward references and modern type hints in annotations

import logging  # standard library logging for diagnostic messages
import sqlite3  # built-in database driver; nothing to install
from dataclasses import replace  # copies a frozen dataclass while changing some fields
from datetime import date  # calendar dates, used for storing and filtering
from decimal import Decimal  # exact money type used when reading totals back
from pathlib import Path  # file path objects that work on Windows, macOS and Linux
from types import TracebackType  # type of the traceback argument in __exit__

from expense_tracker.models import CENT, Expense  # the domain object and the cent constant

logger = logging.getLogger(__name__)  # logger named after this module, e.g. "expense_tracker.storage"

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,         -- unique id, assigned by the database
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0), -- money as whole cents, so no float rounding errors
    category     TEXT    NOT NULL,                           -- one of the allowed category names
    description  TEXT    NOT NULL,                           -- what the money was spent on
    spent_on     TEXT    NOT NULL,                           -- ISO date 'YYYY-MM-DD'; sorts correctly as text
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))  -- when the row was inserted, in UTC
);
CREATE INDEX IF NOT EXISTS idx_expenses_spent_on ON expenses (spent_on);  -- speeds up date-range queries
"""  # the schema is created only if the table does not already exist, so running it twice is safe


class ExpenseRepository:
    """Stores and retrieves Expense objects in a SQLite database file."""  # class docstring

    def __init__(self, db_path: str | Path) -> None:  # the caller chooses where the database file lives
        self._db_path = Path(db_path)  # convert to a Path object so we can use path methods
        self._db_path.parent.mkdir(parents=True, exist_ok=True)  # create missing parent folders; no error if they exist
        self._conn = sqlite3.connect(self._db_path)  # open the file, creating it if it does not exist yet
        self._conn.row_factory = sqlite3.Row  # rows can then be read by column name: row["amount_cents"]
        self._conn.executescript(SCHEMA)  # run the CREATE statements to make sure the table and index exist
        logger.debug("Opened expense database at %s", self._db_path)  # shown only when debug logging is enabled

    def __enter__(self) -> ExpenseRepository:  # called when a `with` block starts
        return self  # hand back this object so `with ExpenseRepository(p) as repo:` works

    def __exit__(  # called when a `with` block ends, whether it finished normally or raised an error
        self,
        exc_type: type[BaseException] | None,  # the exception class, or None when there was no error
        exc: BaseException | None,  # the exception instance, or None
        tb: TracebackType | None,  # the traceback, or None
    ) -> None:
        self.close()  # always release the connection, even if an error happened inside the block

    def close(self) -> None:  # explicit cleanup method for code that does not use `with`
        self._conn.close()  # close the database connection and free the file handle

    def add(self, expense: Expense) -> Expense:  # insert one expense and return the saved copy with its id
        """Insert an expense and return a copy that includes its new id."""  # docstring
        cents = int(expense.amount / CENT)  # convert dollars to whole cents: 12.50 / 0.01 = 1250
        with self._conn:  # transaction: the insert is committed on success, rolled back if an error is raised
            cursor = self._conn.execute(  # run the statement and keep the cursor so we can read lastrowid
                "INSERT INTO expenses (amount_cents, category, description, spent_on) VALUES (?, ?, ?, ?)",  # ? placeholders
                (cents, expense.category, expense.description, expense.spent_on.isoformat()),  # values passed separately, so SQL injection is impossible
            )
        if cursor.lastrowid is None:  # lastrowid is the id SQLite just generated; None would mean something went badly wrong
            raise RuntimeError("database did not return an id for the new expense")  # fail loudly rather than return a bad object
        logger.info("Saved expense id=%s", cursor.lastrowid)  # log the successful save at INFO level
        return replace(expense, id=cursor.lastrowid)  # copy the expense with the new id; frozen dataclasses cannot be edited in place

    def list_expenses(  # return stored expenses with optional filters
        self,
        *,  # the star forces every filter to be passed by name, which avoids mix-ups
        category: str | None = None,  # only this category when given
        start: date | None = None,  # only dates on or after this day when given
        end: date | None = None,  # only dates on or before this day when given
    ) -> list[Expense]:
        """Return expenses, newest first, optionally filtered."""  # docstring
        where, params = self._build_filters(category, start, end)  # build the WHERE clause and its values together
        sql = (  # the SQL text; only fixed fragments and our own ? placeholders are joined into it
            "SELECT id, amount_cents, category, description, spent_on FROM expenses"  # columns we need
            f"{where} ORDER BY spent_on DESC, id DESC"  # where is either empty or a fixed string built above, so this is safe
        )
        rows = self._conn.execute(sql, params).fetchall()  # run the query and load every matching row into memory
        return [self._row_to_expense(row) for row in rows]  # convert each database row into an Expense object

    def delete(self, expense_id: int) -> bool:  # remove one expense by id
        """Delete an expense. Returns True if a row was removed."""  # docstring
        with self._conn:  # transaction for the delete
            cursor = self._conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))  # the trailing comma makes a one-item tuple
        deleted = cursor.rowcount > 0  # rowcount is how many rows the statement changed; 0 means the id did not exist
        logger.info("Delete id=%s removed=%s", expense_id, deleted)  # log the outcome
        return deleted  # tell the caller whether anything was removed

    def totals_by_category(self, start: date, end: date) -> dict[str, Decimal]:  # sum amounts per category in a date range
        """Return the total spent in each category between two dates, inclusive."""  # docstring
        rows = self._conn.execute(  # run an aggregate query; the database does the adding for us
            """
            SELECT category, SUM(amount_cents) AS total_cents   -- total per category in cents
            FROM expenses
            WHERE spent_on BETWEEN ? AND ?                      -- inclusive range on ISO date text
            GROUP BY category                                   -- one output row per category
            ORDER BY total_cents DESC                           -- biggest spenders first
            """,
            (start.isoformat(), end.isoformat()),  # bind the two dates as parameters
        ).fetchall()  # load all summary rows
        return {  # build a dict: category name -> Decimal total
            row["category"]: (Decimal(row["total_cents"]) / Decimal(100)).quantize(CENT)  # cents back to dollars, exactly two places
            for row in rows  # loop over each summary row
        }

    @staticmethod  # no self is needed, so the method is marked static
    def _build_filters(  # helper that turns optional filters into SQL and values
        category: str | None,
        start: date | None,
        end: date | None,
    ) -> tuple[str, list[object]]:
        clauses: list[str] = []  # SQL fragments such as "category = ?"; joined with AND later
        params: list[object] = []  # the values for the ? placeholders, in the same order as the clauses
        if category is not None:  # only add a clause when the filter was given
            clauses.append("category = ?")  # placeholder keeps the value out of the SQL text
            params.append(category)  # value stored separately
        if start is not None:  # date lower bound
            clauses.append("spent_on >= ?")  # ISO text compares correctly, so >= works on dates
            params.append(start.isoformat())  # convert the date to its 'YYYY-MM-DD' text form
        if end is not None:  # date upper bound
            clauses.append("spent_on <= ?")  # inclusive upper bound
            params.append(end.isoformat())  # convert to text
        if not clauses:  # no filters at all
            return "", params  # an empty string adds no WHERE clause
        return " WHERE " + " AND ".join(clauses), params  # join the fragments with AND and prefix WHERE

    @staticmethod  # does not use self
    def _row_to_expense(row: sqlite3.Row) -> Expense:  # converts one stored row into a domain object
        return Expense(  # build a validated Expense from the stored values
            id=row["id"],  # primary key
            amount=(Decimal(row["amount_cents"]) / Decimal(100)).quantize(CENT),  # cents back to a two-decimal Decimal
            category=row["category"],  # text category
            description=row["description"],  # text description
            spent_on=date.fromisoformat(row["spent_on"]),  # parse 'YYYY-MM-DD' text back into a date object
        )
