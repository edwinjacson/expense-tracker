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

## Web UI

Start the browser interface:

```bash
expense-tracker serve                # then open http://127.0.0.1:8000
expense-tracker serve --port 9000    # choose another port
```

The UI and JSON API use only the Python standard library, so there is nothing extra to install.

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | The web UI |
| GET | `/api/expenses?start=&end=&category=` | List expenses and their total |
| POST | `/api/expenses` | Add an expense: `{"amount", "category", "description", "spent_on"?}` |
| DELETE | `/api/expenses/<id>` | Delete an expense |
| GET | `/api/summary?year=&month=` | Totals per category for one month |
| GET | `/api/categories` | Allowed categories |
| GET | `/api/health` | Health check |

## Run with Docker

Requires Docker Desktop (or any Docker engine with Compose).

```bash
docker compose up --build            # build the image and start the app
# open http://localhost:8000
docker compose down                  # stop it; your data stays in the named volume
```

The app listens on `0.0.0.0` inside the container, and `docker-compose.yml` publishes it only on `127.0.0.1`, so it is reachable from your computer but not from your network. Data lives in the `expense-data` volume at `/data/expenses.db`.

To run without Compose:

```bash
docker build -t expense-tracker .
docker run --rm -p 127.0.0.1:8000:8000 -v expense-data:/data expense-tracker
```

## Docker Hub

The image is published as [`edwinjacson/expense-tracker`](https://hub.docker.com/r/edwinjacson/expense-tracker), tagged with the version from `pyproject.toml` and `latest`.

Run it without cloning anything:

```bash
docker run -d --name expense-tracker -p 127.0.0.1:8000:8000 -v expense-data:/data edwinjacson/expense-tracker:latest
```

Publish a new version (log in once with `docker login`):

```powershell
./scripts/push-dockerhub.ps1                                   # version from pyproject.toml, plus latest
./scripts/push-dockerhub.ps1 -Version 1.1.0                     # explicit version
./scripts/push-dockerhub.ps1 -Platforms linux/amd64,linux/arm64 # multi-arch build with buildx
```

GitHub Actions (`.github/workflows/python-app.yml`) also publishes automatically: every push to `main` that passes the tests pushes `<version>` and `latest` for amd64 and arm64, and a `v1.2.3` git tag pushes `1.2.3` and `1.2`. It needs the repository secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`.

Bump `version` in `pyproject.toml` and `expense_tracker/__init__.py` before each release so tags do not overwrite each other.

## Deploy on Railway

1. New service → **Docker Image** → `edwinjacson/expense-tracker:latest`.
2. Add a **Volume** to the service with mount path `/data`, so the database survives redeploys.
3. Under Networking, generate a domain. Railway sets `$PORT` and the app listens on it.

Railway mounts volumes owned by root. `docker-entrypoint.sh` gives `/data` to `appuser` at start-up and then drops root, so the app never runs as root. Without that step SQLite fails with `unable to open database file`.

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
