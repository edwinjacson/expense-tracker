"""Tests for parsing, validation, storage, service and CLI behaviour."""  # module docstring

from __future__ import annotations  # modern annotation support

from datetime import date  # calendar dates used in test data
from decimal import Decimal  # expected exact money values

import pytest  # the testing framework; provides fixtures, parametrize and raises helpers

from expense_tracker.cli import main  # the CLI entry point, called directly by one test
from expense_tracker.models import InvalidExpenseError, parse_amount  # the code under test
from expense_tracker.service import ExpenseService  # the service layer under test
from expense_tracker.storage import ExpenseRepository  # the storage layer used to build test services


@pytest.fixture  # pytest runs this before each test that asks for a parameter named `service`
def service(tmp_path):  # tmp_path is a built-in fixture: a fresh temporary folder for every test
    repo = ExpenseRepository(tmp_path / "test.db")  # a brand-new database file that no other test shares
    yield ExpenseService(repo)  # hand the service to the test; code after yield is cleanup
    repo.close()  # runs after the test finishes, even if the test failed


def test_parse_amount_rounds_to_two_places() -> None:  # test names start with test_ so pytest finds them
    assert parse_amount("12") == Decimal("12.00")  # a whole number gets two decimals
    assert parse_amount(" 3.5 ") == Decimal("3.50")  # spaces are stripped and the result is padded


@pytest.mark.parametrize(  # runs the same test once for each bad value below
    "bad",  # the name of the test argument that receives each value
    ["", "abc", "-1", "0", "1.005", "NaN", "Infinity", "2000000000"],  # each should be rejected
)
def test_parse_amount_rejects_bad_input(bad: str) -> None:  # empty, non-numeric, negative, zero, >2 decimals and huge amounts all fail
    with pytest.raises(InvalidExpenseError):  # the test passes only if this exception is raised
        parse_amount(bad)  # calling this with a bad value should raise


def test_record_normalises_and_stores(service: ExpenseService) -> None:  # input is cleaned up, saved, and read back exactly
    saved = service.record(  # save an expense with messy input
        amount="12.50",  # amounts arrive as text, as they would from the CLI or a form
        category="  Food ",  # extra spaces and capital letter
        description="  lunch  ",  # extra spaces
        spent_on=date(2026, 12, 1),  # a fixed date keeps the test independent of today's date
    )
    assert saved.id is not None  # the database assigned an id
    assert saved.category == "food"  # category was normalised
    assert saved.description == "lunch"  # description was trimmed
    rows = service.list_expenses()  # read everything back
    assert len(rows) == 1  # exactly one row exists
    assert rows[0].amount == Decimal("12.50")  # the amount survived the round trip exactly


def test_unknown_category_is_rejected(service: ExpenseService) -> None:  # only the categories in models.CATEGORIES are accepted
    with pytest.raises(InvalidExpenseError):  # 'casino' is not an allowed category
        service.record(amount="1", category="casino", description="x")  # should raise before anything is saved


def test_date_filter_is_inclusive(service: ExpenseService) -> None:  # expenses on the start and end dates are both included
    service.record(amount="1", category="food", description="a", spent_on=date(2026, 12, 1))  # first day
    service.record(amount="2", category="food", description="b", spent_on=date(2026, 12, 31))  # last day
    service.record(amount="3", category="food", description="c", spent_on=date(2026, 11, 30))  # outside range
    rows = service.list_expenses(start=date(2026, 12, 1), end=date(2026, 12, 31))  # both ends included
    assert sorted(e.description for e in rows) == ["a", "b"]  # only the two inside the range


def test_monthly_summary_totals_by_category(service: ExpenseService) -> None:  # totals per category, counting only the chosen month
    service.record(amount="10.00", category="food", description="a", spent_on=date(2026, 12, 1))  # December food
    service.record(amount="5.25", category="food", description="b", spent_on=date(2026, 12, 31))  # December food, last day
    service.record(amount="100", category="housing", description="rent", spent_on=date(2026, 12, 15))  # December housing
    service.record(amount="99", category="food", description="november", spent_on=date(2026, 11, 30))  # excluded
    totals = service.monthly_summary(2026, 12)  # ask for December only
    assert totals == {"food": Decimal("15.25"), "housing": Decimal("100.00")}  # exact totals per category


def test_february_leap_year_is_handled(service: ExpenseService) -> None:  # the month's last day is worked out correctly, including 29 February
    service.record(amount="7", category="other", description="leap day", spent_on=date(2028, 2, 29))  # 2028 is a leap year
    assert service.monthly_summary(2028, 2) == {"other": Decimal("7.00")}  # the 29th is included


def test_invalid_month_is_rejected(service: ExpenseService) -> None:  # a month outside 1-12 is an input error, not a crash
    with pytest.raises(InvalidExpenseError):  # month 13 does not exist
        service.monthly_summary(2026, 13)  # should raise InvalidExpenseError


def test_delete_returns_true_then_false(service: ExpenseService) -> None:  # remove() reports whether a row was actually deleted
    saved = service.record(amount="1", category="other", description="x", spent_on=date(2026, 1, 1))  # create one row
    assert saved.id is not None  # needed for the delete call below
    assert service.remove(saved.id) is True  # first delete removes it
    assert service.remove(saved.id) is False  # second delete finds nothing


def test_data_persists_between_connections(tmp_path) -> None:  # tmp_path gives this test its own folder
    db = tmp_path / "persist.db"  # a database file shared by two connections
    with ExpenseRepository(db) as repo:  # first connection writes data
        ExpenseService(repo).record(amount="4.00", category="health", description="pharmacy")  # saved and committed before the connection closes
    with ExpenseRepository(db) as repo:  # second connection, opened after the first closed
        rows = ExpenseService(repo).list_expenses()  # read it back
    assert [(e.amount, e.category) for e in rows] == [(Decimal("4.00"), "health")]  # the data survived


def test_cli_add_and_list(tmp_path, monkeypatch, capsys) -> None:  # monkeypatch and capsys are built-in fixtures
    monkeypatch.setenv("EXPENSE_TRACKER_DB", str(tmp_path / "cli.db"))  # point the CLI at a temporary database
    assert main(["add", "9.99", "food", "coffee", "--date", "2026-12-02"]) == 0  # add succeeds with exit code 0
    assert main(["list"]) == 0  # list succeeds
    output = capsys.readouterr().out  # read everything printed to stdout so far
    assert "coffee" in output  # the description appears in the table
    assert "9.99" in output  # so does the amount
    assert main(["add", "0", "food", "free"]) == 2  # a zero amount is invalid input, exit code 2
