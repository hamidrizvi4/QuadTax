"""Test API key authentication on protected endpoints."""

import os
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.main import app
from tests import signed_in

client = TestClient(app)


def test_healthz_just_works_no_key():
    """Known public endpoint remains open."""
    r = client.get("/api/v1/healthz")
    assert r.status_code == 200


def test_auth_fails_closed_if_key_unset():
    """Server fails closed (503) if QUADTAX_API_KEY is not configured."""
    with patch.dict(os.environ, {"QUADTAX_API_KEY": ""}):
        r = client.post(
            "/api/v1/submit",
            json={"intake": {"identity": {"filing_status": "single"}}},
        )
        assert r.status_code == 503
        assert "authentication not configured" in r.json()["detail"]


def test_auth_fails_closed_if_key_is_placeholder():
    """Server fails closed (503) if QUADTAX_API_KEY is still the literal
    .env.example placeholder — a deployer forgetting to change it must not
    silently authenticate everyone who knows the public example value."""
    with patch.dict(os.environ, {"QUADTAX_API_KEY": "change-me-to-a-long-random-secret"}):
        r = client.post(
            "/api/v1/submit",
            json={"intake": {"identity": {"filing_status": "single"}}},
            headers={"Authorization": "Bearer change-me-to-a-long-random-secret"},
        )
        assert r.status_code == 503
        assert "authentication not configured" in r.json()["detail"]


def test_auth_401_if_header_missing():
    """Missing Authorization header → 401."""
    with patch.dict(os.environ, {"QUADTAX_API_KEY": "secret123"}):
        r = client.post(
            "/api/v1/submit",
            json={"intake": {"identity": {"filing_status": "single"}}},
        )
        assert r.status_code == 401
        assert "Missing API key" in r.json()["detail"]


def test_auth_401_if_invalid():
    """Invalid token → 401."""
    with patch.dict(os.environ, {"QUADTAX_API_KEY": "secret123"}):
        r = client.post(
            "/api/v1/submit",
            json={"intake": {"identity": {"filing_status": "single"}}},
            headers={"Authorization": "Bearer wrong"},
        )
        assert r.status_code == 401
        assert "Invalid API key" in r.json()["detail"]


def test_the_key_alone_is_not_enough():
    """Our website holds the key for everyone, so each filer must be signed in too."""
    with patch.dict(os.environ, {"QUADTAX_API_KEY": "secret123"}):
        for method, path in (("POST", "ocr"), ("POST", "submit"), ("GET", "no-such-path")):
            r = client.request(method, f"/api/v1/{path}", headers={"Authorization": "Bearer secret123"})
            assert (r.status_code, r.json()["detail"]) == (401, {"error": "signed_out"})


def test_key_and_sign_in_reach_the_endpoint():
    browser = signed_in.filer()
    assert browser.post("/api/v1/submit", json={"intake": {}}).status_code == 422
    assert browser.get("/api/v1/no-such-path").status_code == 404
