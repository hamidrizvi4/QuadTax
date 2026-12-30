"""The call to the model ends in time, whatever the provider does."""

import http.server
import threading
import time

import pytest
from pydantic import BaseModel

from src import llm_config
from src.llm_config import ModelUnavailableError, get_openai_client


class Answer(BaseModel):
    amount: float


def silent(handler):
    time.sleep(3)


def trickling(handler):
    """Like OpenRouter, which sends blanks while it waits for a busy host."""
    handler.send_response(200)
    handler.send_header("content-type", "application/json")
    handler.end_headers()
    for _ in range(30):
        handler.wfile.write(b" \n")
        handler.wfile.flush()
        time.sleep(0.1)


def asking_for_patience(handler):
    handler.send_response(429)
    handler.send_header("retry-after", "30")
    handler.end_headers()


def without_credit(handler):
    handler.send_response(402)
    handler.end_headers()


@pytest.fixture
def provider(monkeypatch):
    """Starts a provider on this machine that behaves as told."""
    servers = []

    def start(behaviour):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                try:
                    behaviour(self)
                except OSError:
                    pass  # the engine hung up

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
        monkeypatch.setenv("OPENAI_API_KEY", "x")
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")

    yield start
    for server in servers:
        server.shutdown()


@pytest.mark.parametrize("behaviour", [silent, trickling, asking_for_patience, without_credit])
def test_a_filer_does_not_wait_longer_than_the_limit(provider, monkeypatch, behaviour):
    monkeypatch.setattr(llm_config, "ANSWER_SECONDS", 0.6)
    provider(behaviour)
    client, start = get_openai_client(), time.monotonic()
    for _ in range(2):  # the limit is for one paper, however often we ask about it
        with pytest.raises(ModelUnavailableError):
            client.beta.chat.completions.parse(model="m", messages=[], response_format=Answer)
    assert time.monotonic() - start < 2
