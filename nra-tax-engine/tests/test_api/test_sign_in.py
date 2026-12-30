"""Signing in with a passkey, against a small software authenticator."""

import hashlib
import json
import os
import time

import cbor2
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from fastapi.testclient import TestClient
from webauthn.helpers import bytes_to_base64url as b64

from src.api import accounts, filings
from src.api.main import app
from tests import signed_in

ACCOUNT = "/api/v1/account"
PRESENT, VERIFIED, HAS_KEY = 0x01, 0x04, 0x40


class Device:
    """A phone with one passkey."""

    def __init__(self):
        self.id, self.key, self.uses = os.urandom(16), ec.generate_private_key(ec.SECP256R1()), 0

    def _answer(self, response):
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "response": response}

    def _client_data(self, kind, challenge, origin):
        data = {"type": f"webauthn.{kind}", "challenge": challenge, "origin": origin, "crossOrigin": False}
        return json.dumps(data).encode()

    def make(self, options, origin="http://localhost:3000", flags=PRESENT | VERIFIED):
        point = self.key.public_key().public_numbers()
        public = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32), -3: point.y.to_bytes(32)})
        data = hashlib.sha256(options["rp"]["id"].encode()).digest() + bytes([flags | HAS_KEY])
        data += bytes(4) + bytes(16) + len(self.id).to_bytes(2) + self.id + public
        return self._answer({
            "clientDataJSON": b64(self._client_data("create", options["challenge"], origin)),
            "attestationObject": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})),
        })

    def sign(self, options, origin="http://localhost:3000", flags=PRESENT | VERIFIED, key=None):
        self.uses += 1
        client_data = self._client_data("get", options["challenge"], origin)
        data = hashlib.sha256(options["rpId"].encode()).digest() + bytes([flags])
        data += self.uses.to_bytes(4)
        signature = (key or self.key).sign(data + hashlib.sha256(client_data).digest(), ec.ECDSA(SHA256()))
        return self._answer({
            "clientDataJSON": b64(client_data), "authenticatorData": b64(data), "signature": b64(signature),
        })


def browser():
    return TestClient(app, headers=signed_in.AUTH)


def options(client, step):
    return client.post(f"{ACCOUNT}/{step}/options").json()


@pytest.fixture
def phone():
    """A device whose passkey has an account."""
    device, client = Device(), browser()
    assert client.post(f"{ACCOUNT}/new", json=device.make(options(client, "new"))).status_code == 204
    device.account = client
    return device


def sign_in(client, answer):
    return client.post(f"{ACCOUNT}/sign-in", json=answer)


def test_a_new_passkey_signs_in_and_works_again_later(phone):
    me = phone.account.get(ACCOUNT).json()
    assert me == {"account": me["account"], "consent_signed_at": None, "filings": []}
    laptop = browser()
    assert laptop.get(ACCOUNT).status_code == 401
    assert sign_in(laptop, phone.sign(options(laptop, "sign-in"))).status_code == 204
    assert laptop.get(ACCOUNT).json() == me


def test_the_browser_is_told_to_ask_for_a_finger_face_or_pin():
    client = browser()
    new, known = options(client, "new"), options(client, "sign-in")
    assert new["authenticatorSelection"]["userVerification"] == "required"
    assert new["authenticatorSelection"]["residentKey"] == "required"
    assert known["userVerification"] == "required" and not known.get("allowCredentials")


def test_the_cookie_is_out_of_reach_of_scripts_and_other_sites(monkeypatch):
    client = browser()
    cookie = client.post(f"{ACCOUNT}/new", json=Device().make(options(client, "new"))).headers["set-cookie"]
    assert {"HttpOnly", "SameSite=strict", "Path=/"} <= set(cookie.split("; "))

    monkeypatch.setenv("QUADTAX_SITE_URL", "https://tax.example")
    answer = Device().make(options(client, "new"), "https://tax.example")
    cookie = client.post(f"{ACCOUNT}/new", json=answer).headers["set-cookie"]
    assert cookie.startswith("__Host-quadtax=") and "Secure" in cookie.split("; ")


@pytest.mark.parametrize(
    "trick",
    [
        {"origin": "https://localhost.evil.example"},  # a copy of our site
        {"flags": PRESENT},  # touched, but no finger, face or PIN
        {"key": ec.generate_private_key(ec.SECP256R1())},  # knows the id, not the key
    ],
)
def test_one_factor_or_a_copied_site_is_not_enough(phone, trick):
    client = browser()
    assert sign_in(client, phone.sign(options(client, "sign-in"), **trick)).status_code == 401
    assert client.get(ACCOUNT).status_code == 401
    if "key" not in trick:
        refused = client.post(f"{ACCOUNT}/new", json=Device().make(options(client, "new"), **trick))
        assert refused.status_code == 401


def test_an_answer_counts_once_and_not_for_long(phone, monkeypatch):
    client = browser()
    answer = phone.sign(options(client, "sign-in"))
    assert sign_in(client, answer).status_code == 204
    assert sign_in(browser(), answer).status_code == 401  # a recorded sign-in

    late = phone.sign(options(client, "sign-in"))
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + accounts.CHALLENGE_SECONDS + 1)
    assert sign_in(browser(), late).status_code == 401
    monkeypatch.setattr(time, "time", lambda: now)

    crossed = options(client, "new")
    assert sign_in(browser(), phone.sign({**crossed, "rpId": "localhost"})).status_code == 401


def test_a_passkey_belongs_to_one_account(phone):
    client = browser()
    assert client.post(f"{ACCOUNT}/new", json=phone.make(options(client, "new"))).status_code == 401


@pytest.mark.parametrize("answer", [{}, {"id": 1}, {"id": "x", "rawId": "x", "response": {}, "type": "y"}])
def test_nonsense_is_refused(answer):
    for step in ("new", "sign-in"):
        assert browser().post(f"{ACCOUNT}/{step}", json=answer).status_code == 401


def test_a_session_ends_when_idle_and_after_half_a_day(monkeypatch):
    now, client = time.time(), signed_in.filer()
    clock = lambda later: monkeypatch.setattr(time, "time", lambda: now + later)  # noqa: E731
    minutes = accounts.IDLE_SECONDS // 60 - 1
    for later in range(0, accounts.SESSION_SECONDS, minutes * 60):
        clock(later)
        assert client.get(ACCOUNT).status_code == 200, later
    clock(accounts.SESSION_SECONDS + 1)
    assert client.get(ACCOUNT).status_code == 401

    clock(0)
    client = signed_in.filer()
    clock(accounts.IDLE_SECONDS + 1)
    assert client.get(ACCOUNT).status_code == 401


def test_signing_out_ends_the_session_itself(phone):
    copied = dict(phone.account.cookies)
    assert phone.account.post(f"{ACCOUNT}/sign-out").status_code == 204
    assert not phone.account.cookies
    assert TestClient(app, headers=signed_in.AUTH, cookies=copied).get(ACCOUNT).status_code == 401
    assert browser().post(f"{ACCOUNT}/sign-out").status_code == 204


def test_the_database_holds_nothing_to_sign_in_with():
    client = signed_in.filer()
    (token,) = client.cookies.values()
    for file in accounts.path().parent.iterdir():
        assert token.encode() not in file.read_bytes()
    assert accounts.path().stat().st_mode & 0o777 == 0o600


def test_deleting_the_account_forgets_all_but_the_consent(phone):
    signed_in_as = phone.account
    text = signed_in_as.get("/api/v1/consent").json()
    signed_in_as.post("/api/v1/consent", json={"version": text["version"], "name": "Priya Sharma"})
    account = accounts.passkey(phone.id).account
    (filings.root() / account / ("a" * 32)).mkdir(parents=True)

    assert signed_in_as.delete(ACCOUNT).status_code == 204
    assert not (filings.root() / account).exists()
    client = browser()
    refused = sign_in(client, phone.sign(options(client, "sign-in")))
    assert refused.status_code == 401 and "do not know" in refused.json()["detail"]
    assert [c["signed_by"] for c in accounts.all_consents()] == ["Priya Sharma"]


def test_unused_accounts_and_old_consents_are_forgotten(monkeypatch):
    client, now = signed_in.filer(), time.time()
    accounts.purge()
    assert client.get(ACCOUNT).status_code == 200
    monkeypatch.setattr(time, "time", lambda: now + accounts.UNUSED_ACCOUNT_SECONDS + 1)
    accounts.purge()
    assert len(list(accounts.all_consents())) == 1
    monkeypatch.setattr(time, "time", lambda: now + accounts.CONSENT_KEPT_SECONDS + 1)
    accounts.purge()
    assert not list(accounts.all_consents())
