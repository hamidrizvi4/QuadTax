"""Who may call the engine: our own website, for a filer who is signed in.

Every data endpoint requires a ``Bearer`` API key matching ``QUADTAX_API_KEY``, which
only the website's server holds. The server fails closed (HTTP 503) if the key is not
configured, so the tax API never runs unprotected.

Every endpoint that touches a filer's data also needs the filer's session cookie
(:mod:`src.api.sign_in`). :mod:`src.api.guard` checks both before a request is read.
"""

from __future__ import annotations

import hmac
import logging
import os

from http.cookies import CookieError, SimpleCookie
from typing import Mapping

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

logger = logging.getLogger(__name__)

API_KEY_HEADER_NAME = "Authorization"
_api_key_header = APIKeyHeader(name=API_KEY_HEADER_NAME, auto_error=False)

_API_KEY_ENV = "QUADTAX_API_KEY"

# The literal example value shipped in .env.example. A deployer who copies
# that file to .env and forgets to change this line would otherwise expose
# every SSN/ITIN-bearing endpoint behind a publicly-known "secret".
_PLACEHOLDER_API_KEY = "change-me-to-a-long-random-secret"


def require_api_key(api_key: str | None = Security(_api_key_header)) -> str:
    """Validate the ``Bearer`` API key. Returns the token on success.

    Fails closed:
      * 503 if ``QUADTAX_API_KEY`` is not configured on the server, or is
        still set to the ``.env.example`` placeholder value.
      * 401 if the header is missing or the token is invalid.

    Comparison uses :func:`hmac.compare_digest` (constant-time) to avoid
    timing side-channels.
    """
    expected = os.getenv(_API_KEY_ENV)
    if not expected:
        logger.critical(
            "%s is not set — refusing all authenticated requests.", _API_KEY_ENV
        )
        raise HTTPException(
            status_code=503,
            detail="Service unavailable: authentication not configured.",
        )
    if expected == _PLACEHOLDER_API_KEY:
        logger.critical(
            "%s is still set to the .env.example placeholder value — "
            "refusing all authenticated requests.",
            _API_KEY_ENV,
        )
        raise HTTPException(
            status_code=503,
            detail="Service unavailable: authentication not configured.",
        )
    if not api_key or not api_key.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing API key.")
    token = api_key[len("Bearer ") :]
    if not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid API key.")
    return token


def site_url() -> str:
    """The address filers see, e.g. https://example.com. Passkeys work only there."""
    return os.getenv("QUADTAX_SITE_URL", "http://localhost:3000").rstrip("/")


def session_cookie() -> str:
    # Browsers accept a __Host- cookie only over https and only from this exact host.
    return "__Host-quadtax" if site_url().startswith("https:") else "quadtax"


def session_token(headers: Mapping[str, str]) -> str:
    try:
        cookie = SimpleCookie(headers.get("cookie", "")).get(session_cookie())
    except CookieError:
        return ""
    return cookie.value if cookie else ""


def signed_in_account(request: Request) -> str:
    """The account that the guard found for this request."""
    account = getattr(request.state, "account", None)
    if not account:
        raise HTTPException(status_code=401, detail={"error": "signed_out"})
    return account
