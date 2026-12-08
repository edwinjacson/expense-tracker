# Expense Tracker

A command-line expense tracker written in Python. It stores data in SQLite, uses exact decimal arithmetic for money, and has a test suite.

## Quick start

```bash
python -m venv .venv                 # create an isolated environment for this project
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"              # install the project in editable mode, plus pytest
expense-tracker add 12.50 food "lunch with Sam"
expense-tracker list
expense-tracker summary --year 2026 --month 12
expense-tracker delete 1
```

Set `EXPENSE_TRACKER_DB` to choose the database file. The default is `~/.expense_tracker/expenses.db`.

## Run the tests

```bash
python -m pytest
```

## Layout

| File | Responsibility |
|---|---|
| `expense_tracker/models.py` | Domain rules: allowed categories, amount parsing, `Expense` validation |
| `expense_tracker/storage.py` | SQLite access. The only module that writes SQL |
| `expense_tracker/service.py` | Business operations that the CLI calls |
| `expense_tracker/cli.py` | Argument parsing, output formatting, exit codes |
| `tests/` | Automated tests |

## Design decisions

- **Money is stored as integer cents.** Floats cannot represent most decimals exactly, so `0.1 + 0.2` is not `0.3`.
- **Layers do not reach across each other.** The CLI never writes SQL. Storage never prints. This makes each piece testable on its own.
- **Queries use `?` placeholders.** Values are never pasted into SQL text, which blocks SQL injection.
- **Errors have exit codes.** `0` is success, `1` is a system failure, and `2` is invalid input.
- **Each `with` block closes the database.** Connections are released even when an error happens.
