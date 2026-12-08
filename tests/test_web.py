"""Tests for the web UI and JSON API. They run a real server on a free local port."""  # module docstring

from __future__ import annotations  # modern annotation support

import json  # encodes request bodies and decodes responses
import threading  # runs the server in the background during tests
import urllib.error  # the exception urllib raises for 4xx and 5xx responses
import urllib.request  # the standard HTTP client, so the tests need no extra packages
from collections.abc import Iterator  # type for the fixture generator
from typing import Any  # loosely typed JSON

import pytest  # test framework

from expense_tracker.web import create_server  # builds the server under test


@pytest.fixture  # pytest runs this for every test that asks for a parameter named base_url
def base_url(tmp_path) -> Iterator[str]:  # yields the server's address, then shuts it down
    server = create_server("127.0.0.1", 0, tmp_path / "web.db")  # port 0 asks the OS for any free port
    thread = threading.Thread(target=server.serve_forever, daemon=True)  # run the server loop in a background thread
    thread.start()  # start serving
    host, port = server.server_address[:2]  # the real address the OS picked
    yield f"http://{host}:{port}"  # tests use this base URL
    server.shutdown()  # stop the serve_forever loop
    server.server_close()  # release the socket


def call(base: str, method: str, path: str, body: Any = None) -> tuple[int, Any]:  # helper: send a request and decode the JSON reply
    data = json.dumps(body).encode("utf-8") if body is not None else None  # encode the body only when one is given
    request = urllib.request.Request(  # build the request object
        base + path,  # full URL, e.g. http://127.0.0.1:54321/api/expenses
        data=data,  # the JSON bytes, or None for requests without a body
        method=method,  # GET, POST or DELETE
        headers={"Content-Type": "application/json"},  # tell the server the body is JSON
    )
    try:  # urlopen raises for error statuses, so catch them to return the status like any other
        with urllib.request.urlopen(request) as response:  # 2xx responses return normally
            raw = response.read()  # the response bytes
            return response.status, (json.loads(raw) if raw else None)  # decode JSON, or None for an empty body
    except urllib.error.HTTPError as error:  # 4xx and 5xx responses raise, but they still carry a body
        raw = error.read()  # read the error body
        return error.code, (json.loads(raw) if raw else None)  # return the status and decoded body


def test_index_page_is_served(base_url: str) -> None:  # the home page loads as HTML
    with urllib.request.urlopen(base_url + "/") as response:  # GET the home page
        html = response.read().decode("utf-8")  # the page text
        assert response.status == 200  # success
        assert "Expense Tracker" in html  # the title is present
        assert response.headers["Content-Type"].startswith("text/html")  # served as HTML


def test_static_file_has_security_headers(base_url: str) -> None:  # UI files are sent with the right type and security headers
    with urllib.request.urlopen(base_url + "/static/app.js") as response:  # GET a script
        assert "javascript" in response.headers["Content-Type"]  # correct content type
        assert response.headers["X-Content-Type-Options"] == "nosniff"  # browsers must not guess the type
        assert "script-src 'self'" in response.headers["Content-Security-Policy"]  # only our own scripts may run


def test_unlisted_static_path_is_not_found(base_url: str) -> None:  # only whitelisted files can be downloaded; no reading the source code
    status, _ = call(base_url, "GET", "/static/../web.py")  # a path-traversal attempt
    assert status == 404  # the whitelist refuses any name that is not listed


def test_create_list_summary_and_delete_flow(base_url: str) -> None:  # the whole API journey the UI uses, start to finish
    status, created = call(base_url, "POST", "/api/expenses", {  # create an expense with messy input
        "amount": "12.5",
        "category": "Food",
        "description": " lunch ",
        "spent_on": "2026-12-01",
    })
    assert status == 201  # 201 Created
    assert created["amount"] == "12.50"  # two decimal places
    assert created["category"] == "food"  # normalised
    assert created["description"] == "lunch"  # trimmed

    status, listing = call(base_url, "GET", "/api/expenses?start=2026-12-01&end=2026-12-31")  # list December
    assert status == 200  # 200 OK
    assert [e["id"] for e in listing["expenses"]] == [created["id"]]  # the new expense is listed
    assert listing["total"] == "12.50"  # and the total matches

    status, summary = call(base_url, "GET", "/api/summary?year=2026&month=12")  # December summary
    assert summary["totals"] == {"food": "12.50"}  # per-category totals
    assert summary["total"] == "12.50"  # grand total

    status, _ = call(base_url, "DELETE", f"/api/expenses/{created['id']}")  # delete it
    assert status == 204  # 204 No Content
    status, _ = call(base_url, "DELETE", f"/api/expenses/{created['id']}")  # delete again
    assert status == 404  # it no longer exists


def test_invalid_input_returns_400_with_message(base_url: str) -> None:  # bad input gets 400 Bad Request, never a server crash (500)
    # each block below sends one kind of invalid input
    status, body = call(base_url, "POST", "/api/expenses", {"amount": "abc", "category": "food", "description": "x"})
    assert status == 400  # bad amount
    assert "not a number" in body["error"]  # the message explains the problem

    status, _ = call(base_url, "POST", "/api/expenses", {"amount": "1", "category": "casino", "description": "x"})
    assert status == 400  # unknown category

    status, _ = call(base_url, "POST", "/api/expenses", {"amount": "1", "category": "food", "description": "x", "spent_on": "2026-02-30"})
    assert status == 400  # impossible date

    status, _ = call(base_url, "GET", "/api/expenses?start=not-a-date")
    assert status == 400  # bad query date

    status, _ = call(base_url, "DELETE", "/api/expenses/abc")
    assert status == 400  # id must be digits


def test_missing_body_and_unknown_routes(base_url: str) -> None:  # an empty POST is a 400, an unknown path is a 404
    status, body = call(base_url, "POST", "/api/expenses")  # no body at all
    assert status == 400  # 400 Bad Request
    assert "required" in body["error"]  # the message says what is missing

    status, _ = call(base_url, "GET", "/api/nope")  # no such route
    assert status == 404  # 404 Not Found


def test_categories_and_health_endpoints(base_url: str) -> None:  # the two small read-only endpoints answer correctly
    status, body = call(base_url, "GET", "/api/categories")  # the allowed categories
    assert status == 200  # 200 OK
    assert "food" in body["categories"]  # includes a known category

    status, body = call(base_url, "GET", "/api/health")  # used by the Docker health check
    assert body == {"status": "ok"}  # the exact reply the Docker health check looks for
