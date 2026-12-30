"""Sends a message to the team's chat when the engine logs an error.

``QUADTAX_ALERT_WEBHOOK`` is the address that Slack, Google Chat or Discord gives for a
channel. The message says what kind of error happened and where in the code, never what
was in the filer's papers: it passes :mod:`src.api.private_logs` like the log does.

This cannot report that the whole server is down. An outside monitor that calls
``/api/health`` of the website does that (docs/operations.md).
"""

from __future__ import annotations

import json
import logging
import os
import queue
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, Tuple
from urllib.parse import urlsplit

WEBHOOK_ENV = "QUADTAX_ALERT_WEBHOOK"
_QUIET_SECONDS = 3600  # between two alerts about the same line of code
_OUR_CODE = str(Path(__file__).parents[2]) + "/"
_PLAIN = logging.getLogger("quadtax.alerts")  # its own failures must not cause alerts


def post(text: str) -> None:
    """Send one message now. Raises OSError when it does not arrive."""
    url = os.environ[WEBHOOK_ENV]
    host = urlsplit(url).hostname or ""
    field = "content" if host.endswith(("discord.com", "discordapp.com")) else "text"
    request = urllib.request.Request(
        url,
        data=json.dumps({field: text[:1900]}).encode(),
        # Discord refuses Python's own name.
        headers={"Content-Type": "application/json", "User-Agent": "error-alerts/1.0"},
    )
    with urllib.request.urlopen(request, timeout=10):  # noqa: S310 - our own setting
        pass


class AlertHandler(logging.Handler):
    """Queues errors for a background thread, so no filer waits for a chat service."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self._last: Dict[str, Tuple[float, int]] = {}  # when sent, how many held back
        self._waiting: "queue.Queue[str]" = queue.Queue(maxsize=50)
        threading.Thread(target=self._send_all, name="alerts", daemon=True).start()

    def emit(self, record: logging.LogRecord) -> None:
        if record.name == _PLAIN.name:
            return
        kind, now = _where(record), time.time()
        sent, held_back = self._last.get(kind, (0.0, 0))
        if now - sent < _QUIET_SECONDS:
            self._last[kind] = (sent, held_back + 1)
            return
        self._last[kind] = (now, 0)
        text = f"QuadTax engine: {record.getMessage()}\n{kind}"
        if held_back:
            text += f"\n{held_back} more like this since the last alert."
        try:
            self._waiting.put_nowait(text)
        except queue.Full:
            pass  # the log still has it

    def _send_all(self) -> None:
        while True:
            text = self._waiting.get()
            try:
                post(text)
            except (OSError, ValueError, KeyError) as exc:
                _PLAIN.warning("An alert could not be sent: %s", type(exc).__name__)
            finally:
                self._waiting.task_done()

    def flush(self) -> None:
        self._waiting.join()


def _where(record: logging.LogRecord) -> str:
    """The kind of the error and the last line of our own code it passed through."""
    outline = (record.exc_text or "").split("\ncaused by\n")[0].splitlines()
    places = [line.strip() for line in outline if line.lstrip().startswith("File ")]
    if not places:
        return f"{record.pathname}, line {record.lineno}".replace(_OUR_CODE, "")
    ours = [place for place in places if _OUR_CODE in place and "site-packages" not in place]
    return f"{outline[-1]} at {(ours or places)[-1]}".replace(_OUR_CODE, "")


def install() -> None:
    """Listen to every logger of this process, uvicorn's included."""
    if not os.getenv(WEBHOOK_ENV):
        logging.getLogger(__name__).warning("%s is not set: nobody is told of errors", WEBHOOK_ENV)
        return
    # Without a handler Python prints warnings by itself; with ours it would stop doing so.
    logging.basicConfig(format="%(levelname)s %(name)s: %(message)s")
    handler = AlertHandler()
    for name in ("", "uvicorn"):  # uvicorn does not pass its records on
        logging.getLogger(name).addHandler(handler)
