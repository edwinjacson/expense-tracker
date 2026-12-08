"""Command-line interface: parses arguments, calls the service layer and prints results."""  # module purpose

from __future__ import annotations  # modern annotation support

import argparse  # standard library for subcommands, options and help text
import logging  # to configure logging from the --verbose flag
import os  # to read environment variables
import sqlite3  # the database error type, so we can report failures politely
import sys  # access to stdout, stderr and exit codes
from collections.abc import Callable  # type for the handler functions stored in COMMANDS
from datetime import date  # calendar dates for --date, --start, --end
from decimal import Decimal  # exact money type used when printing totals
from pathlib import Path  # OS-independent file paths

from expense_tracker.models import CATEGORIES  # allowed category names, used to limit CLI choices
from expense_tracker.service import ExpenseService  # the business layer every command goes through
from expense_tracker.storage import ExpenseRepository  # the database layer, opened inside main()
from expense_tracker.web import serve  # starts the local web UI and JSON API

DB_ENV_VAR = "EXPENSE_TRACKER_DB"  # environment variable that lets users choose a different database file
DEFAULT_DB_PATH = Path.home() / ".expense_tracker" / "expenses.db"  # default location in the user's home folder; / joins path parts
HOST_ENV_VAR = "EXPENSE_TRACKER_HOST"  # environment variable for the address the web server listens on
PORT_ENV_VAR = "EXPENSE_TRACKER_PORT"  # environment variable for the port the web server listens on
DEFAULT_HOST = "127.0.0.1"  # local-only by default; Docker sets 0.0.0.0 so the container port can be published
DEFAULT_PORT = 8000  # the port used when neither --port nor the environment variable is given

EXIT_OK = 0  # success
EXIT_FAILURE = 1  # unexpected problem, such as the database being unavailable
EXIT_INVALID = 2  # the user's input was wrong

logger = logging.getLogger("expense_tracker")  # application-wide logger name


def parse_iso_date(text: str) -> date:  # argparse calls this to convert --date text into a date
    """Convert 'YYYY-MM-DD' text into a date, or raise a clean argparse error."""  # docstring
    try:  # attempt the conversion
        return date.fromisoformat(text)  # built-in parser for ISO dates
    except ValueError:  # bad text such as '2026-13-01' lands here
        raise argparse.ArgumentTypeError(f"invalid date {text!r}, use YYYY-MM-DD") from None  # argparse prints this nicely


def build_parser() -> argparse.ArgumentParser:  # creates the full command-line grammar
    """Describe every command and option the program accepts."""  # docstring
    parser = argparse.ArgumentParser(  # the top-level parser
        prog="expense-tracker",  # name shown in help and usage messages
        description="Track your spending from the terminal.",  # short description for --help
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")  # a flag: present means True
    subparsers = parser.add_subparsers(dest="command", required=True)  # each command is a subcommand; the user must pick one

    add = subparsers.add_parser("add", help="record an expense")  # the 'add' subcommand
    add.add_argument("amount", help="amount spent, e.g. 12.50")  # required positional argument
    add.add_argument("category", choices=sorted(CATEGORIES), help="spending category")  # argparse rejects anything not in the list
    add.add_argument("description", help="what you bought")  # required free-text argument
    add.add_argument("--date", type=parse_iso_date, default=None, help="YYYY-MM-DD (defaults to today)")  # optional, converted by parse_iso_date

    listing = subparsers.add_parser("list", help="list expenses")  # the 'list' subcommand
    listing.add_argument("--category", choices=sorted(CATEGORIES), default=None, help="only this category")  # optional filter
    listing.add_argument("--start", type=parse_iso_date, default=None, help="earliest date, YYYY-MM-DD")  # optional lower bound
    listing.add_argument("--end", type=parse_iso_date, default=None, help="latest date, YYYY-MM-DD")  # optional upper bound

    delete = subparsers.add_parser("delete", help="delete an expense by id")  # the 'delete' subcommand
    delete.add_argument("id", type=int, help="id shown by the list command")  # argparse converts the text to an int

    summary = subparsers.add_parser("summary", help="totals per category for one month")  # the 'summary' subcommand
    summary.add_argument("--year", type=int, default=date.today().year, help="year, default: this year")  # default is the current year
    summary.add_argument("--month", type=int, default=date.today().month, help="month 1-12, default: this month")  # default is the current month

    serve_cmd = subparsers.add_parser("serve", help="start the web UI in your browser")  # the 'serve' subcommand
    serve_cmd.add_argument("--host", default=None, help=f"address to listen on (default: ${HOST_ENV_VAR} or {DEFAULT_HOST})")  # None means "use the env var or default"
    serve_cmd.add_argument("--port", type=int, default=None, help=f"port to listen on (default: ${PORT_ENV_VAR} or {DEFAULT_PORT})")  # None means "use the env var or default"
    return parser  # hand the finished parser back to main()


def resolve_db_path() -> Path:  # decide which database file to use
    """Use $EXPENSE_TRACKER_DB when it is set, otherwise the default path."""  # docstring
    override = os.environ.get(DB_ENV_VAR)  # returns None when the variable is not set
    return Path(override).expanduser() if override else DEFAULT_DB_PATH  # expanduser turns '~' into the home folder


def cmd_serve(args: argparse.Namespace) -> int:  # handler for 'serve'; it does not use the service, the server opens its own connections
    """Start the web server using the flags, then the environment, then the defaults."""  # docstring
    host = args.host or os.environ.get(HOST_ENV_VAR, DEFAULT_HOST)  # command-line flag first, then env var, then default
    port = args.port if args.port is not None else int(os.environ.get(PORT_ENV_VAR, DEFAULT_PORT))  # int() turns env text into a number
    serve(host, port, resolve_db_path())  # blocks until the user presses Ctrl+C
    return EXIT_OK  # success after a clean shutdown


def cmd_add(service: ExpenseService, args: argparse.Namespace) -> int:  # handler for 'add'
    """Record a new expense and report it."""  # docstring
    expense = service.record(  # send the raw arguments to the service, which validates them
        amount=args.amount,  # text from the command line
        category=args.category,  # already restricted to valid names by argparse
        description=args.description,  # free text
        spent_on=args.date,  # a date object, or None for today
    )
    print(f"Added #{expense.id}: {expense.amount} {expense.category} on {expense.spent_on.isoformat()}")  # confirmation line
    return EXIT_OK  # tell main() the command succeeded


def cmd_list(service: ExpenseService, args: argparse.Namespace) -> int:  # handler for 'list'
    """Print a table of matching expenses and their total."""  # docstring
    expenses = service.list_expenses(  # fetch rows that match the optional filters
        category=args.category,  # None means no category filter
        start=args.start,  # None means no lower bound
        end=args.end,  # None means no upper bound
    )
    if not expenses:  # an empty list is falsy in Python
        print("No expenses found.")  # friendly message instead of an empty table
        return EXIT_OK  # still a success
    print(f"{'ID':>4}  {'DATE':<10}  {'CATEGORY':<13}  {'AMOUNT':>10}  DESCRIPTION")  # header; f-string widths align the columns
    for expense in expenses:  # print one line per expense
        print(  # format each column with a fixed width so the table lines up
            f"{expense.id:>4}  {expense.spent_on.isoformat():<10}  {expense.category:<13}  "
            f"{expense.amount:>10}  {expense.description}"  # the description is last, so its length does not matter
        )
    total = ExpenseService.sum_amounts(e.amount for e in expenses)  # add up the amounts with exact Decimal maths
    print(f"Total: {total}")  # show the total under the table
    return EXIT_OK  # success


def cmd_delete(service: ExpenseService, args: argparse.Namespace) -> int:  # handler for 'delete'
    """Delete an expense by id."""  # docstring
    if service.remove(args.id):  # True when the row existed and was removed
        print(f"Deleted #{args.id}")  # confirmation
        return EXIT_OK  # success
    print(f"error: no expense with id {args.id}", file=sys.stderr)  # errors go to stderr, so pipes still see only real output
    return EXIT_FAILURE  # the command could not do what was asked


def cmd_summary(service: ExpenseService, args: argparse.Namespace) -> int:  # handler for 'summary'
    """Print spending per category for one month."""  # docstring
    totals: dict[str, Decimal] = service.monthly_summary(args.year, args.month)  # category -> total for the month
    label = f"{args.year}-{args.month:02d}"  # e.g. '2026-03'; :02d pads the month with a leading zero
    if not totals:  # no spending recorded that month
        print(f"No expenses recorded for {label}.")  # say so explicitly
        return EXIT_OK  # nothing to report is still a success
    print(f"Spending for {label}")  # heading
    for category, total in totals.items():  # one line per category; dict order is biggest first from storage
        print(f"  {category:<13} {total:>10}")  # aligned columns
    print(f"  {'TOTAL':<13} {ExpenseService.sum_amounts(totals.values()):>10}")  # grand total of all categories
    return EXIT_OK  # success


# Maps each subcommand name to the function that handles it. A dictionary lookup replaces a long if/elif chain.
COMMANDS: dict[str, Callable[[ExpenseService, argparse.Namespace], int]] = {
    "add": cmd_add,  # 'add' runs cmd_add
    "list": cmd_list,  # 'list' runs cmd_list
    "delete": cmd_delete,  # 'delete' runs cmd_delete
    "summary": cmd_summary,  # 'summary' runs cmd_summary
}


def main(argv: list[str] | None = None) -> int:  # entry point; returns an exit code instead of exiting, so tests can call it
    """Run the CLI. Returns a process exit code."""  # docstring
    args = build_parser().parse_args(argv)  # None means argparse reads sys.argv; bad input exits with a usage message
    logging.basicConfig(  # set up logging once for the whole program
        level=logging.DEBUG if args.verbose else logging.WARNING,  # show debug messages only when -v is given
        format="%(levelname)s %(name)s: %(message)s",  # line format, e.g. 'INFO expense_tracker.storage: Saved expense id=3'
    )
    try:  # catch expected failures and turn them into friendly messages
        if args.command == "serve":  # the server manages its own database connections, so handle it before opening one here
            return cmd_serve(args)  # start the web UI
        with ExpenseRepository(resolve_db_path()) as repo:  # open the database; the with block closes it automatically
            service = ExpenseService(repo)  # build the service on top of the open repository
            return COMMANDS[args.command](service, args)  # look up the right handler by name and run it
    except ValueError as exc:  # invalid input; InvalidExpenseError is a ValueError, so it is caught here
        print(f"error: {exc}", file=sys.stderr)  # the message explains what to fix
        return EXIT_INVALID  # exit code 2 means the user should correct their input
    except (sqlite3.Error, OSError) as exc:  # database or file-system problems that the user cannot fix by retyping
        logger.exception("storage failure")  # log the full traceback for developers
        print(f"error: could not use the database: {exc}", file=sys.stderr)  # short message for the user
        return EXIT_FAILURE  # exit code 1 means an unexpected failure
