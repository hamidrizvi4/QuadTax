"""An error in the engine reaches the team's chat, without the filer's data."""

import http.server
import json
import logging
import threading

import pytest

from src import cli
from src.api import alerts, private_logs


@pytest.fixture
def chat(monkeypatch):
    received = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv(alerts.WEBHOOK_ENV, f"http://127.0.0.1:{server.server_port}/secret")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    yield received
    server.shutdown()


@pytest.fixture
def logger():
    private_logs.install()
    handler, logger = alerts.AlertHandler(), logging.getLogger("test.alerts")
    logger.addHandler(handler)
    logger.flush = handler.flush
    yield logger
    logger.removeHandler(handler)


def fail(logger, exc):
    try:
        raise exc
    except Exception:
        logger.exception("Pipeline failure [%s]", "4e018c156c38")


def test_an_error_says_what_and_where_but_not_whose(chat, logger):
    fail(logger, ValueError("PRIYA SHARMA 234-56-7891"))
    logger.warning("nothing serious")
    logger.flush()
    (message,) = chat
    assert "Pipeline failure [4e018c156c38]" in message["text"]
    assert "ValueError at File" in message["text"] and "test_alerts.py" in message["text"]
    assert "SHARMA" not in message["text"] and "234-56" not in message["text"]


def test_a_repeated_error_is_counted_not_repeated(chat, logger, monkeypatch):
    for _ in range(5):
        fail(logger, ValueError())
    fail(logger, KeyError())  # another kind is told at once
    logger.flush()
    assert len(chat) == 2
    monkeypatch.setattr(alerts, "_QUIET_SECONDS", 0)
    fail(logger, ValueError())
    logger.flush()
    assert "4 more like this" in chat[-1]["text"]


def test_a_dead_chat_stops_nothing(monkeypatch, logger):
    monkeypatch.setenv(alerts.WEBHOOK_ENV, "http://127.0.0.1:1/")
    fail(logger, ValueError())
    logger.flush()


def test_discord_names_the_field_differently(monkeypatch):
    sent = []
    monkeypatch.setattr(alerts.urllib.request, "urlopen", lambda r, timeout: sent.append(r) or open("/dev/null"))
    for url in ("https://discord.com/api/webhooks/1/x", "https://hooks.slack.com/services/x"):
        monkeypatch.setenv(alerts.WEBHOOK_ENV, url)
        alerts.post("hello")
    assert [list(json.loads(r.data)) for r in sent] == [["content"], ["text"]]


def test_the_operator_can_try_it(chat, monkeypatch, capsys):
    assert cli.main(["test-alert"]) == 0
    assert "this is a test" in chat[0]["text"]
    monkeypatch.delenv(alerts.WEBHOOK_ENV)
    assert cli.main(["test-alert"]) == 2
