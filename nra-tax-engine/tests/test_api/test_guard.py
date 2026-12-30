"""Requests are refused before their body is read, and the log keeps no personal data."""

import asyncio
import io
import logging

import pytest
from fastapi.testclient import TestClient

from src.api import guard, private_logs
from src.api.main import app
from tests import signed_in

KEY = "Bearer test-key-not-a-secret"
client = TestClient(app)


def answer(path="/api/v1/ocr", chunks=None, method="POST", **headers):
    """Status of a raw request; without ``chunks`` its body must not be touched."""
    sent, waiting = [], iter(chunks or ())

    async def receive():
        assert chunks is not None, "the body was read"
        return {"type": "http.request", "body": next(waiting), "more_body": method == "POST"}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "method": method, "path": path, "query_string": b"", "client": ("t", 1),
        "headers": [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()],
    }
    asyncio.run(app(scope, receive, send))
    return sent[0]["status"]


def test_no_key_no_reading():
    assert answer() == 401
    assert answer(authorization="Bearer wrong") == 401
    assert answer(authorization="Bearer \u00fc\u4f1f") == 401


def test_no_sign_in_no_reading():
    assert answer(authorization=KEY) == 401
    assert answer(authorization=KEY, cookie="quadtax=made-up") == 401
    assert answer(authorization=KEY, cookie="\u00fc;;=;quadtax") == 401


def test_another_website_cannot_use_a_filers_sign_in():
    cookie = signed_in.cookie()
    path = "/api/v1/filings/" + "0" * 32
    for origin, status in (("https://evil.example", 403), ("http://localhost:3000", 204)):
        assert answer(path, [b""], "DELETE", authorization=KEY, cookie=cookie, origin=origin) == status


@pytest.mark.parametrize(
    "path,limit", [("/api/v1/ocr", guard._UPLOAD_LIMIT), ("/api/v1/submit", guard._JSON_LIMIT)]
)
def test_too_large_is_refused_with_or_without_a_stated_size(path, limit):
    who = {"authorization": KEY, "cookie": signed_in.cookie()}
    assert answer(path, **who, content_length=str(limit + 1)) == 413
    kind = "multipart/form-data; boundary=x" if path.endswith("ocr") else "application/json"
    endless = (bytes(500_000) for _ in range(100))
    assert answer(path, endless, **who, content_type=kind) == 413


def test_health_is_open_and_the_schema_is_not_shown():
    assert client.get("/api/v1/healthz").status_code == 200
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert signed_in.filer().get(path).status_code == 404


def test_refusals_carry_the_security_headers():
    headers = client.post("/api/v1/submit").headers
    assert headers["X-Content-Type-Options"] == "nosniff" and headers["Cache-Control"] == "no-store"


def test_the_log_has_the_place_of_an_error_but_not_the_data():
    private_logs.install()  # twice is once
    out = io.StringIO()
    logger = logging.getLogger("test.private")
    logger.addHandler(logging.StreamHandler(out))
    person = "".join(["PRIYA SHAR", "MA 234-", "56-7891"])  # code lines are logged, values not
    try:
        try:
            raise ValueError(f"input_value={person}")
        except ValueError as inner:
            raise RuntimeError(person) from inner
    except RuntimeError:
        logger.exception("Reading %s failed", "0123456789abcdef0123456789abcdef")
    logger.warning("GET /filings/0123456789abcdef0123456789abcdef/packets")
    text = out.getvalue()
    assert "SHARMA" not in text and "234-56" not in text
    assert "RuntimeError" in text and "ValueError" in text and "test_guard.py" in text
    assert text.count("012345…") == 2 and "0123456789abcdef" not in text
