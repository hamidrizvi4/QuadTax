"""Turns away requests without the key or a sign-in, or too large, before their body is read.

FastAPI reads and parses the whole body first and checks the key afterwards, so without
this anyone who can reach the port could make the server hold their upload.

An endpoint needs a sign-in unless its path is listed here, so a new one starts closed.
"""

from __future__ import annotations

import logging

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from src.api import accounts
from src.api.auth import require_api_key, session_token, site_url

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
_UPLOAD_PATH = "/api/v1/ocr"
_UPLOAD_LIMIT = MAX_UPLOAD_BYTES + 100_000  # the form around the file
_JSON_LIMIT = 2 * 1024 * 1024
_OPEN_PATHS = {"/api/v1/healthz"}
_BEFORE_SIGN_IN = {
    "/api/v1/consent",
    "/api/v1/account/new/options",
    "/api/v1/account/new",
    "/api/v1/account/sign-in/options",
    "/api/v1/account/sign-in",
    "/api/v1/account/sign-out",
}


async def _find_account(scope, headers: Headers) -> None:
    """Note who is signed in, or refuse."""
    # The cookie is SameSite=Strict, which still lets other hosts of our own domain in.
    origin = headers.get("origin")
    if scope["method"] != "GET" and origin and origin != site_url():
        raise HTTPException(403, "This request came from another website.")
    account = await run_in_threadpool(accounts.signed_in, session_token(headers))
    if account:
        scope.setdefault("state", {})["account"] = account
    elif scope["path"] not in _BEFORE_SIGN_IN:
        raise HTTPException(401, {"error": "signed_out"})


class RequestGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in _OPEN_PATHS:
            return await self.app(scope, receive, send)

        headers = Headers(scope=scope)
        is_upload = scope["path"] == _UPLOAD_PATH
        limit = _UPLOAD_LIMIT if is_upload else _JSON_LIMIT
        too_large = HTTPException(
            413, "Files can be up to 15 MB." if is_upload else "This request is too large."
        )
        try:
            require_api_key(headers.get("authorization"))
            if int(headers.get("content-length") or 0) > limit:
                raise too_large
            await _find_account(scope, headers)
        except HTTPException as exc:
            if exc.status_code == 401 and exc.detail == "Invalid API key.":
                # Only our website calls here: its key is outdated, or someone is trying keys.
                logger.error("A request came with a wrong API key")
            refusal = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
            return await refusal(scope, receive, send)

        received = 0

        async def counted():
            """A streamed body does not say its size in advance."""
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise too_large
            return message

        await self.app(scope, counted, send)
