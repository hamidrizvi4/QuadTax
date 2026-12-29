"""Shared ``slowapi`` rate limiter for the QuadTax API.

A single module-level :class:`Limiter` is imported by both ``main.py`` and
``ocr_endpoint.py`` so every LLM-calling POST endpoint shares one limiter
instance. This module exists separately from ``main.py`` (rather than
defining the limiter there) purely to avoid a circular import: ``main.py``
imports the OCR router from ``ocr_endpoint.py``, and ``ocr_endpoint.py``
needs the same limiter instance to decorate its own route.

``slowapi``'s built-in exception handler (``_rate_limit_exceeded_handler``)
looks up the limiter via ``request.app.state.limiter``, so ``main.py`` also
assigns this same instance to ``app.state.limiter``.
"""

from __future__ import annotations

import hmac
import os

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from src.api.auth import _API_KEY_ENV



def client_key(request: Request) -> str:
    """The end user's address.

    All traffic arrives from our own Next.js server, so the socket address is the
    same for everyone and would make all users share one quota. That server passes
    the browser's address in ``X-Forwarded-For``; it is believed only on requests
    that carry the valid API key.
    """
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    expected = os.getenv(_API_KEY_ENV, "")
    if forwarded and expected and hmac.compare_digest(token.encode(), expected.encode()):
        return forwarded
    return get_remote_address(request)


# Counters live in each worker process. Point this at Redis ("redis://...") when
# running several workers or machines, so they count together.
limiter = Limiter(
    key_func=client_key,
    storage_uri=os.getenv("QUADTAX_RATE_LIMIT_STORAGE", "memory://"),
)

# POST /ocr calls a paid model once or twice per file, one file per request.
# POST /submit renders PDFs. Healthz is deliberately not limited.
OCR_RATE_LIMIT = "60/minute"
SUBMIT_RATE_LIMIT = "20/minute"
