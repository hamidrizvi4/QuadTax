"""One filer can never see, overwrite or outlive another filer's return."""

import copy
import os
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from io import BytesIO

from src.agents.l4_treaty import TreatyAgent
from src.api import filings
from src.api.main import app
from src.intake.document_extractor import OcrResult
from src.intake.prefill import build_draft
from src.orchestrator.state import ReturnStateObject
from tests.test_returns.filers import ANSWERS, DOCUMENTS

AUTH = {"Authorization": "Bearer test-key-not-a-secret"}
client = TestClient(app)


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("QUADTAX_FILINGS_DIR", str(tmp_path))
    monkeypatch.setenv("QUADTAX_AUDIT_DIR", str(tmp_path / "audit"))
    return tmp_path


def payload(filer="india_fica", **identity):
    draft = build_draft(OcrResult(**copy.deepcopy(DOCUMENTS[filer]))).model_dump(mode="json")
    for section, values in ANSWERS[filer].items():
        draft["intake"][section].update(values)
    draft["intake"]["identity"].update(identity)
    return {"intake": draft["intake"], "documents": draft["documents"]}


def submit(body):
    return client.post("/api/v1/submit", json=body, headers=AUTH)


def packet(filing_id, name="federal"):
    return client.get(f"/api/v1/filings/{filing_id}/packets/{name}", headers=AUTH)


def text(response):
    return "".join(p.extract_text() for p in PdfReader(BytesIO(response.content)).pages)


def test_two_filers_get_separate_packets():
    first = submit(payload("india_fica")).json()["filing_id"]
    second = submit(payload("china_phd")).json()["filing_id"]

    assert first != second
    assert "Sharma" in text(packet(first)) and "Chen" not in text(packet(first))
    assert "Chen" in text(packet(second)) and "Sharma" not in text(packet(second))


def test_same_filer_twice_does_not_mix_forms():
    ids = {submit(payload()).json()["filing_id"] for _ in range(2)}
    assert len(ids) == 2
    assert len({len(PdfReader(BytesIO(packet(i).content)).pages) for i in ids}) == 1


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/filings/..%2F..%2Fetc/packets/federal",
        "/api/v1/filings/" + "0" * 32 + "/packets/federal",
        "/api/v1/filings/not-an-id/packets/federal",
    ],
)
def test_unknown_ids_are_not_found(path):
    assert client.get(path, headers=AUTH).status_code == 404


def test_only_known_packets_can_be_downloaded():
    filing_id = submit(payload()).json()["filing_id"]
    for name in ("forms", "..%2Fpacket_federal.pdf", "packet_federal.pdf"):
        assert packet(filing_id, name).status_code == 404


def test_download_needs_the_api_key():
    filing_id = submit(payload()).json()["filing_id"]
    assert client.get(f"/api/v1/filings/{filing_id}/packets/federal").status_code == 401


def test_a_name_cannot_escape_the_filing_directory(root):
    filing_id = submit(payload(first_name="../../../x", last_name="/etc/y")).json()["filing_id"]
    assert packet(filing_id).status_code == 200
    assert {p.name for p in root.iterdir()} <= {filing_id, "audit"}


def test_erase_removes_everything_and_is_idempotent(root):
    filing_id = submit(payload()).json()["filing_id"]
    for _ in range(2):
        assert client.delete(f"/api/v1/filings/{filing_id}", headers=AUTH).status_code == 204
    assert not list(root.rglob(filing_id))
    assert packet(filing_id).status_code == 404


def test_expired_filings_are_unreachable_then_purged(root):
    filing_id = submit(payload()).json()["filing_id"]
    old = time.time() - filings.retention_seconds() - 60
    os.utime(root / filing_id, (old, old))

    assert packet(filing_id).status_code == 404
    assert filings.purge_expired() == 1
    assert not (root / filing_id).exists()


def test_the_log_of_a_filing_without_packets_expires_too(root):
    old = time.time() - filings.retention_seconds() - 60
    stopped, recent, foreign = (root / "audit" / name for name in ("a" * 32, "b" * 32, "keep-me"))
    for folder in (stopped, recent, foreign):
        folder.mkdir(parents=True)
        (folder / "audit.jsonl").write_text("{}")
    for folder in (stopped, foreign):
        os.utime(folder, (old, old))

    assert filings.purge_expired() == 1
    assert not stopped.exists()
    assert recent.exists() and foreign.exists()


def test_a_crash_leaks_nothing_and_leaves_nothing(root):
    with patch(
        "src.api.main.TaxEngine.run_full_pipeline",
        side_effect=RuntimeError("SECRET_PATH=/home/x 234567891"),
    ):
        response = submit(payload())
    assert response.status_code == 500
    assert "Reference:" in response.json()["detail"]
    assert "SECRET_PATH" not in response.text and "234567891" not in response.text
    assert not [p for p in root.iterdir() if p.name != "audit"]


def test_missing_answers_are_listed_with_their_labels():
    body = payload()
    body["intake"]["identity"]["foreign_city"] = ""
    response = submit(body)
    assert response.status_code == 422
    assert response.json()["detail"] == {
        "error": "missing_information",
        "fields": [{"path": "identity.foreign_city", "label": "City"}],
    }


def test_resident_alien_is_stopped_with_the_reason():
    body = payload()
    body["intake"]["residency"]["first_us_arrival_year"] = 2018
    response = submit(body)
    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "human_review_required"
    assert response.json()["detail"]["reasons"]


def test_unsupported_tax_year_is_a_clear_400():
    body = payload()
    body["intake"]["residency"]["tax_year"] = 2026
    response = submit(body)
    assert response.status_code == 400
    assert response.json()["detail"]["supported_tax_years"] == [2025]


def test_submit_never_calls_a_language_model():
    with patch("src.llm_config.ModelClient.parse") as ask:
        assert submit(payload()).status_code == 200
        # This text used to be sorted by the model, while other filers waited.
        body = payload()
        body["intake"]["income"]["income_description"] = "I help in a lab"
        assert submit(body).status_code == 422
    ask.assert_not_called()


def test_the_calculation_has_no_way_to_reach_a_model():
    with patch("src.llm_config.ModelClient.parse") as ask, pytest.raises(RuntimeError, match="no model"):
        TreatyAgent().process_treaties("CN", "I help in a lab", ReturnStateObject())
    ask.assert_not_called()


def test_a_mistyped_routing_number_is_refused():
    body = payload()
    body["intake"]["banking"] = {"routing_number": "021000022", "account_number": "1"}
    assert submit(body).status_code == 422
