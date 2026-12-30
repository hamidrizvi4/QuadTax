"""No paper goes to the AI service before the filer has signed for exactly that."""

import pytest

from src import vault
from src.api import accounts, consent
from tests import signed_in

CONSENT = "/api/v1/consent"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
    return signed_in.filer(agreed=False)


def sign(client, name="Priya Sharma", version=None):
    version = version or client.get(CONSENT).json()["version"]
    return client.post(CONSENT, json={"version": version, "name": name})


def test_the_text_names_who_receives_what(client):
    text = "\n".join(client.get(CONSENT).json()["paragraphs"])
    for part in (
        "QuadTax sends OpenRouter, CoreWeave and ModelRun the text of the papers",
        "except a text that their check for illegal content flags",
        "located outside the United States",
        "You are not required to complete this form",
        "valid for one year",
        "1-800-366-4484",
        "complaints@tigta.treas.gov",
    ):
        assert part in text


def test_signing_gives_a_copy_to_keep(client):
    assert client.get(f"{CONSENT}/copy").status_code == 404
    assert sign(client, "  Priya   Sharma ").status_code == 204
    copy = client.get(f"{CONSENT}/copy")
    assert "attachment" in copy.headers["content-disposition"]
    assert "Signed by typing the name: Priya Sharma" in copy.text
    assert client.get("/api/v1/account").json()["consent_signed_at"] in copy.text


@pytest.mark.parametrize("name", ["", "  ", "X", "1234", "." * 5])
def test_a_signature_is_a_name(client, name):
    assert sign(client, name).status_code == 422
    assert client.get("/api/v1/account").json()["consent_signed_at"] is None


def test_a_new_recipient_or_wording_asks_again(client, monkeypatch):
    old = client.get(CONSENT).json()["version"]
    sign(client)
    monkeypatch.setenv("QUADTAX_MODEL_HOSTS", "coreweave, another")
    assert "OpenRouter, CoreWeave and another" in "".join(client.get(CONSENT).json()["paragraphs"])
    assert client.get("/api/v1/account").json()["consent_signed_at"] is None
    assert client.post("/api/v1/ocr", files={"file": b"x"}).status_code == 403
    assert sign(client, version=old).status_code == 409


def test_a_consent_ends_after_a_year(client, monkeypatch):
    sign(client)
    monkeypatch.setattr(consent, "VALID_SECONDS", -1)
    assert client.get("/api/v1/account").json()["consent_signed_at"] is None


def test_names_are_encrypted_and_survive_a_change_of_the_key(client, monkeypatch):
    sign(client)
    for file in accounts.path().parent.iterdir():
        assert b"Priya" not in file.read_bytes()
    old, new = "dGVzdC1rZXktMC0xLTItMy00LTUtNi03LTgtOS1hYmM=", vault.new_key()
    monkeypatch.setenv(vault.KEY_ENV, f"{new},{old}")
    assert "Priya" in client.get(f"{CONSENT}/copy").text
    accounts.purge()  # hourly
    monkeypatch.setenv(vault.KEY_ENV, new)
    assert "Priya" in client.get(f"{CONSENT}/copy").text
