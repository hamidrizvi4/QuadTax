"""Keeps personal data out of the server log.

An exception often quotes the data that caused it: a rejected W-2 prints the whole W-2.
So the log gets the kind of error and the lines of code it passed through, not its
message. Filing ids open a finished return, so only their first letters are logged.
"""

from __future__ import annotations

import logging
import re
import traceback
from typing import Any

_FILING_ID = re.compile(r"\b([0-9a-f]{6})[0-9a-f]{26}\b")


def install() -> None:
    """Apply to every logger of this process, uvicorn's included."""
    make_record = logging.getLogRecordFactory()
    if getattr(make_record, "is_private", False):
        return

    def make_private_record(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = make_record(*args, **kwargs)
        if record.exc_info and record.exc_info[1]:
            record.exc_text = _outline(record.exc_info[1])  # formatters print this as it is
        record.msg = _mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_mask(arg) for arg in record.args)
        return record

    make_private_record.is_private = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(make_private_record)


def _mask(value: Any) -> Any:
    return _FILING_ID.sub(r"\1…", value) if isinstance(value, str) else value


def _outline(exc: BaseException) -> str:
    """A traceback with the type of each exception, but not what it says."""
    text = "".join(traceback.format_tb(exc.__traceback__)) + type(exc).__name__
    earlier = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    for inner in (*getattr(exc, "exceptions", ()), *([earlier] if earlier else [])):
        text += "\ncaused by\n" + _outline(inner)
    return text
