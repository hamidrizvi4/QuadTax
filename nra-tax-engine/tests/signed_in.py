"""A filer who has signed in and agreed, without a browser."""

import os

from fastapi.testclient import TestClient

from src.api import accounts, consent
from src.api.auth import session_cookie
from src.api.main import app

AUTH = {"Authorization": "Bearer test-key-not-a-secret"}


def filer(agreed: bool = True) -> TestClient:
    """A browser of its own, through our website: the key is on every request."""
    account = accounts.create(os.urandom(16), b"no real key", 0)
    if agreed:
        accounts.save_consent(account, consent.current_text().version, {"signed_at": "now"})
    client = TestClient(app, headers=AUTH)
    client.cookies.set(session_cookie(), accounts.start_session(account))
    client.account = account
    return client


def cookie() -> str:
    """The Cookie header of such a browser."""
    return f"{session_cookie()}={filer().cookies[session_cookie()]}"
