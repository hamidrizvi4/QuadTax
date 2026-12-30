"""Turns away requests without the key, or too large, before their body is read.

FastAPI reads and parses the whole body first and checks the key afterwards, so without
this anyone who can reach the port could make the server hold their upload.
"""

from __future__ import annotations

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from src.api.auth import require_api_key

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
_UPLOAD_PATH = "/api/v1/ocr"
_UPLOAD_LIMIT = MAX_UPLOAD_BYTES + 100_000  # the form around the file
_JSON_LIMIT = 2 * 1024 * 1024
_OPEN_PATHS = {"/api/v1/healthz"}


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
        except HTTPException as exc:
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
