"""Local web UI and JSON API. Uses only the standard library, so there is nothing extra to install."""  # module purpose

from __future__ import annotations  # modern type hints in annotations

import json  # converts Python dicts to JSON text and back
import logging  # application logger for errors and access lines
from collections.abc import Callable, Iterator  # types for the guard callback and the per-request context manager
from contextlib import contextmanager  # lets a generator function act as a `with` block
from datetime import date  # calendar dates for filters and form input
from decimal import Decimal  # exact money type used when formatting totals
from http import HTTPStatus  # named status codes such as HTTPStatus.CREATED (201)
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # the standard web server classes
from pathlib import Path  # file paths for the static folder
from typing import Any  # loosely typed JSON values
from urllib.parse import parse_qs, urlsplit  # split a URL into path and query; parse 'a=1&b=2' into a dict

from expense_tracker.models import CATEGORIES, Expense  # allowed categories and the Expense type
from expense_tracker.service import ExpenseService  # business operations used by every route
from expense_tracker.storage import ExpenseRepository  # database access, opened fresh for each request

logger = logging.getLogger("expense_tracker.web")  # logger for web errors and access lines

STATIC_DIR = Path(__file__).resolve().parent / "static"  # absolute path to the folder that holds the UI files
STATIC_FILES: dict[str, str] = {  # whitelist of files we are willing to serve, with their content types
    "index.html": "text/html; charset=utf-8",  # the page itself
    "app.js": "application/javascript; charset=utf-8",  # the browser script
    "style.css": "text/css; charset=utf-8",  # the stylesheet
}
MAX_BODY_BYTES = 16 * 1024  # request bodies larger than 16 KB are refused; one expense is far smaller than this
SECURITY_HEADERS: dict[str, str] = {  # headers added to every response
    "Content-Security-Policy": "default-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'",  # only our own files may run
    "X-Content-Type-Options": "nosniff",  # stops browsers from guessing a different content type
    "Referrer-Policy": "no-referrer",  # do not send the page URL to other sites
}


class HTTPError(Exception):  # route code raises this to send a specific status code and message
    def __init__(self, status: int, message: str) -> None:  # e.g. HTTPError(404, "not found")
        super().__init__(message)  # store the message in the standard exception slot as well
        self.status = status  # HTTP status code to send, e.g. 404
        self.message = message  # text returned to the browser inside a JSON error


class ExpenseHTTPServer(ThreadingHTTPServer):  # a server that handles each request on its own thread
    daemon_threads = True  # worker threads do not keep the process alive when the server stops

    def __init__(self, address: tuple[str, int], db_path: Path) -> None:  # address is (host, port); db_path is the SQLite file
        super().__init__(address, ExpenseRequestHandler)  # bind the address and register the handler class
        self.db_path = db_path  # every handler reads this to know which database file to open


class ExpenseRequestHandler(BaseHTTPRequestHandler):  # handles one HTTP request: routes it and writes the response

    # ---------- low-level response helpers ----------

    def _send(self, status: int, body: bytes = b"", content_type: str | None = None) -> None:  # writes one complete HTTP response; every other helper ends here
        self.send_response(status)  # write the status line, e.g. HTTP/1.0 200 OK
        if status != HTTPStatus.NO_CONTENT:  # a 204 response must not carry a body or a length header
            self.send_header("Content-Type", content_type or "application/octet-stream")  # tell the browser what the bytes are
            self.send_header("Content-Length", str(len(body)))  # byte count so the browser knows when the response ends
        for name, value in SECURITY_HEADERS.items():  # add the security headers
            self.send_header(name, value)  # one header per loop turn
        self.end_headers()  # blank line that separates headers from the body
        if body:  # only write when there is something to send
            self.wfile.write(body)  # write the raw bytes to the socket

    def _json(self, status: int, payload: Any) -> None:  # sends a Python dict or list as a JSON response
        body = json.dumps(payload).encode("utf-8")  # turn the Python object into JSON bytes
        self._send(status, body, "application/json; charset=utf-8")  # send it as JSON

    def _error(self, status: int, message: str) -> None:  # sends an error response the UI can show to the user
        self._json(status, {"error": message})  # every error has the same shape: {"error": "..."}

    def log_message(self, format: str, *args: Any) -> None:  # override the default stderr logging to use our logger
        logger.info("%s %s", self.address_string(), format % args)  # e.g. '127.0.0.1 GET /api/health 200'

    # ---------- error and resource helpers ----------

    def _guard(self, action: Callable[[], None]) -> None:  # runs a route and converts exceptions into HTTP responses
        try:
            action()  # run the route code
        except HTTPError as exc:  # a deliberate error raised by a route, such as 404
            self._error(exc.status, exc.message)  # send its status and message
        except ValueError as exc:  # invalid input; InvalidExpenseError is a ValueError too
            self._error(HTTPStatus.BAD_REQUEST, str(exc))  # 400 with the validation message
        except Exception:  # anything else is a bug or a storage failure
            logger.exception("unhandled error for %s %s", self.command, self.path)  # full traceback goes to the server log
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "internal server error")  # never leak internal details to the browser

    @contextmanager  # turns this generator into a `with self._service() as service:` block
    def _service(self) -> Iterator[ExpenseService]:  # gives a route a service backed by its own database connection
        with ExpenseRepository(self.server.db_path) as repo:  # a new connection for this request only
            yield ExpenseService(repo)  # the route uses the service here; the connection closes afterwards

    def _read_json_body(self) -> dict[str, Any]:  # reads and validates a JSON object from the request body
        raw_length = self.headers.get("Content-Length")  # the size the client declared
        if raw_length is None:  # no size means no body
            raise HTTPError(HTTPStatus.BAD_REQUEST, "request body is required")
        length = int(raw_length)  # a non-number raises ValueError, which the guard turns into 400
        if length <= 0:  # an empty body cannot hold an expense
            raise HTTPError(HTTPStatus.BAD_REQUEST, "request body is required")
        if length > MAX_BODY_BYTES:  # refuse oversized bodies before reading them into memory
            raise HTTPError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request body too large")
        body = self.rfile.read(length)  # read exactly the declared number of bytes
        try:
            payload = json.loads(body)  # parse the bytes as JSON
        except json.JSONDecodeError:  # not valid JSON
            raise HTTPError(HTTPStatus.BAD_REQUEST, "body must be valid JSON") from None
        if not isinstance(payload, dict):  # we expect an object such as {"amount": "1"}, not a list or number
            raise HTTPError(HTTPStatus.BAD_REQUEST, "body must be a JSON object")
        return payload

    # ---------- HTTP method entry points ----------

    def do_GET(self) -> None:  # called by the server for every GET request
        url = urlsplit(self.path)  # split '/api/expenses?start=...' into path and query parts
        query = parse_qs(url.query)  # e.g. {"start": ["2026-12-01"]}
        self._guard(lambda: self._route_get(url.path, query))  # route the request inside the guard

    def do_POST(self) -> None:  # called for POST requests
        path = urlsplit(self.path).path  # only the path matters for POST
        self._guard(lambda: self._route_post(path))  # route inside the guard

    def do_DELETE(self) -> None:  # called for DELETE requests
        path = urlsplit(self.path).path  # only the path matters for DELETE
        self._guard(lambda: self._route_delete(path))  # route inside the guard

    # ---------- routing ----------

    def _route_get(self, path: str, query: dict[str, list[str]]) -> None:  # picks the handler for a GET request by its path
        if path == "/":  # the home page
            return self._serve_static("index.html")
        if path.startswith("/static/"):  # UI assets such as app.js
            return self._serve_static(path[len("/static/"):])  # strip the prefix to get the file name
        if path == "/api/health":  # used by Docker's health check
            return self._json(HTTPStatus.OK, {"status": "ok"})
        if path == "/api/categories":  # the allowed categories for the UI drop-downs
            return self._json(HTTPStatus.OK, {"categories": sorted(CATEGORIES)})
        if path == "/api/expenses":  # list expenses with optional filters
            return self._list_expenses(query)
        if path == "/api/summary":  # totals per category for one month
            return self._summary(query)
        raise HTTPError(HTTPStatus.NOT_FOUND, "not found")  # nothing matched

    def _route_post(self, path: str) -> None:  # picks the handler for a POST request by its path
        if path == "/api/expenses":  # create a new expense
            return self._create_expense()
        raise HTTPError(HTTPStatus.NOT_FOUND, "not found")  # any other POST path does not exist

    def _route_delete(self, path: str) -> None:  # picks the handler for a DELETE request by its path
        prefix = "/api/expenses/"  # every delete targets one expense by id
        if path.startswith(prefix):  # e.g. /api/expenses/7
            return self._delete_expense(path[len(prefix):])  # the rest of the path is the id text
        raise HTTPError(HTTPStatus.NOT_FOUND, "not found")  # any other DELETE path does not exist

    # ---------- route implementations ----------

    def _serve_static(self, name: str) -> None:  # sends one of the whitelisted UI files
        content_type = STATIC_FILES.get(name)  # None for anything that is not on the whitelist
        if content_type is None:  # refuse unknown names, which also blocks '../' tricks
            raise HTTPError(HTTPStatus.NOT_FOUND, "not found")
        body = (STATIC_DIR / name).read_bytes()  # safe: 'name' is one of our own file names
        self._send(HTTPStatus.OK, body, content_type)  # send the file with its content type

    def _list_expenses(self, query: dict[str, list[str]]) -> None:  # GET /api/expenses
        start = _optional_date(_first(query, "start"), "start")  # None when the parameter is missing
        end = _optional_date(_first(query, "end"), "end")  # None when the parameter is missing
        category = _first(query, "category")  # None or the category text
        with self._service() as service:  # open the database for this request
            expenses = service.list_expenses(category=category, start=start, end=end)  # run the filtered query
        total = ExpenseService.sum_amounts(e.amount for e in expenses)  # add up the matching amounts exactly
        self._json(HTTPStatus.OK, {  # send the rows and the total
            "expenses": [_expense_to_json(e) for e in expenses],  # convert each Expense to a plain dict
            "total": _money(total),  # e.g. "12.50"
        })

    def _create_expense(self) -> None:  # POST /api/expenses
        payload = self._read_json_body()  # parse and size-check the body
        with self._service() as service:  # open the database for this request
            expense = service.record(  # validation happens here; a bad value raises ValueError, which becomes 400
                amount=_text_field(payload, "amount"),  # the amount as text; the service turns it into a Decimal
                category=_text_field(payload, "category"),  # normalised by the service
                description=_text_field(payload, "description"),  # trimmed by the service
                spent_on=_optional_date(payload.get("spent_on"), "spent_on"),  # empty means today
            )
        self._json(HTTPStatus.CREATED, _expense_to_json(expense))  # 201 Created with the saved record

    def _delete_expense(self, raw_id: str) -> None:  # DELETE /api/expenses/<id>
        if not raw_id.isdigit():  # ids are plain digits; anything else is a bad request
            raise HTTPError(HTTPStatus.BAD_REQUEST, "expense id must be a whole number")
        with self._service() as service:  # open the database for this request
            removed = service.remove(int(raw_id))  # True when a row was deleted
        if not removed:  # nothing had that id
            raise HTTPError(HTTPStatus.NOT_FOUND, f"no expense with id {raw_id}")
        self._send(HTTPStatus.NO_CONTENT)  # 204 No Content: success with no body

    def _summary(self, query: dict[str, list[str]]) -> None:  # GET /api/summary?year=&month=
        year = _int_param(query, "year", default=date.today().year)  # default: this year
        month = _int_param(query, "month", default=date.today().month)  # default: this month
        with self._service() as service:  # open the database for this request
            totals = service.monthly_summary(year, month)  # category -> Decimal total
        self._json(HTTPStatus.OK, {  # send the summary
            "year": year,  # echo the year back
            "month": month,  # echo the month back
            "totals": {name: _money(value) for name, value in totals.items()},  # format every total as text with cents
            "total": _money(ExpenseService.sum_amounts(totals.values())),  # grand total of all categories
        })


# ---------- module-level helpers ----------

def _first(query: dict[str, list[str]], name: str) -> str | None:  # returns the first value of a query parameter
    values = query.get(name)  # list of values, or None when the parameter is absent
    return values[0] if values else None  # the first value, or None


def _int_param(query: dict[str, list[str]], name: str, default: int) -> int:  # reads an integer query parameter
    raw = _first(query, name)  # the text, or None
    if raw is None or raw == "":  # missing or empty: use the default
        return default
    try:
        return int(raw)  # convert the text to an integer
    except ValueError:  # such as 'abc'
        raise HTTPError(HTTPStatus.BAD_REQUEST, f"{name} must be a whole number") from None


def _optional_date(value: Any, name: str) -> date | None:  # converts 'YYYY-MM-DD' text to a date, or None when empty
    if value is None or value == "":  # missing or blank means "not given"
        return None
    if not isinstance(value, str):  # JSON numbers or objects are not dates
        raise ValueError(f"{name} must be a YYYY-MM-DD string")
    try:
        return date.fromisoformat(value)  # parse the text
    except ValueError:  # such as '2026-02-30'
        raise ValueError(f"{name} must be YYYY-MM-DD") from None


def _text_field(payload: dict[str, Any], name: str) -> str:  # reads a required field as text
    value = payload.get(name)  # None when the key is missing
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):  # reject null, lists, objects and booleans
        raise ValueError(f"{name} is required")
    return str(value)  # numbers are converted to text; the service validates the content


def _money(amount: Decimal) -> str:  # formats a Decimal with exactly two decimal places
    return f"{amount:.2f}"  # Decimal('12.5') becomes '12.50'


def _expense_to_json(expense: Expense) -> dict[str, Any]:  # converts an Expense into a JSON-friendly dict
    return {
        "id": expense.id,  # database id, used by the delete button
        "amount": _money(expense.amount),  # money as text so no precision is lost
        "category": expense.category,  # e.g. 'food'
        "description": expense.description,  # what the money was spent on
        "spent_on": expense.spent_on.isoformat(),  # 'YYYY-MM-DD' text
    }


# ---------- server construction ----------

def create_server(host: str, port: int, db_path: Path) -> ExpenseHTTPServer:  # builds the server without starting it
    with ExpenseRepository(db_path):  # opening the repository creates the table if it is missing
        pass  # nothing else to do; leaving the block closes the connection
    return ExpenseHTTPServer((host, port), Path(db_path))  # bind to host and port; port 0 means "any free port"


def serve(host: str, port: int, db_path: Path) -> None:  # runs the server until Ctrl+C
    server = create_server(host, port, db_path)  # build and bind the server
    actual_port = server.server_address[1]  # the real port in use, which matters when port is 0
    print(f"Expense tracker running at http://{host}:{actual_port}  (press Ctrl+C to stop)")  # message for the user
    try:
        server.serve_forever()  # handle requests until interrupted
    except KeyboardInterrupt:  # Ctrl+C is the normal way to stop a local server
        print("\nStopped.")  # friendly exit message
    finally:
        server.server_close()  # release the listening socket, even after an error
