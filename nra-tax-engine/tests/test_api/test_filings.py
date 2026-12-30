"""One filer can never see, overwrite or outlive another filer's return."""

import copy
import os
import shutil
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from io import BytesIO

from src import vault
from src.agents.l4_treaty import TreatyAgent
from src.api import filings
from src.api.main import app
from src.intake.document_extractor import OcrResult
from src.intake.prefill import build_draft
from src.orchestrator.state import ReturnStateObject
from tests import signed_in
from tests.test_returns.filers import ANSWERS, DOCUMENTS



@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    global client
    monkeypatch.setenv("QUADTAX_FILINGS_DIR", str(tmp_path))
    monkeypatch.setenv("QUADTAX_AUDIT_DIR", str(tmp_path / "audit"))
    client = signed_in.filer()
    return tmp_path


def payload(filer="india_fica", **identity):
    draft = build_draft(OcrResult(**copy.deepcopy(DOCUMENTS[filer]))).model_dump(mode="json")
    for section, values in ANSWERS[filer].items():
        draft["intake"][section].update(values)
    draft["intake"]["identity"].update(identity)
    return {"intake": draft["intake"], "documents": draft["documents"]}


def submit(body):
    return client.post("/api/v1/submit", json=body)


def packet(filing_id, name="federal", by=None):
    return (by or client).get(f"/api/v1/filings/{filing_id}/packets/{name}")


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
    assert client.get(path).status_code == 404


def test_only_known_packets_can_be_downloaded():
    filing_id = submit(payload()).json()["filing_id"]
    for name in ("forms", "..%2Fpacket_federal.pdf", "packet_federal.pdf"):
        assert packet(filing_id, name).status_code == 404


def test_only_its_owner_can_reach_a_filing():
    filing_id = submit(payload()).json()["filing_id"]
    stranger = signed_in.filer()
    assert packet(filing_id, by=TestClient(app)).status_code == 401  # not even our website
    assert packet(filing_id, by=TestClient(app, headers=signed_in.AUTH)).status_code == 401
    assert packet(filing_id, by=stranger).status_code == 404
    assert stranger.get("/api/v1/account").json()["filings"] == []
    stranger.delete(f"/api/v1/filings/{filing_id}")
    assert packet(filing_id).status_code == 200


def test_nothing_readable_is_on_the_disk(root):
    filing_id = submit(payload()).json()["filing_id"]
    files = [p for p in root.rglob("*") if p.is_file()]
    names = {p.name for p in files if p.parent.name == filing_id}
    assert names == {"federal.sealed", "fica_843.sealed", "ny.sealed", "summary.sealed", "audit.sealed"}
    for path in files:
        data = path.read_bytes().lower()
        # "%pdf" alone is in a megabyte of random bytes once in 500 runs.
        for readable in (b"%pdf-1.", b"sharma", b"priya", b"234567891", b"234-56-7891", b"refund"):
            assert readable not in data, path
    folder = root / client.account / filing_id
    assert folder.stat().st_mode & 0o777 == 0o700
    assert (folder / "federal.sealed").stat().st_mode & 0o777 == 0o600


def test_a_filing_put_in_a_strangers_folder_does_not_open(root):
    filing_id, stranger = submit(payload()).json()["filing_id"], signed_in.filer()
    shutil.copytree(root / client.account, root / stranger.account)
    with pytest.raises(vault.VaultError):
        packet(filing_id, by=stranger)


def test_a_filer_who_comes_back_finds_the_forms():
    first = submit(payload()).json()
    second = submit(payload("china_phd")).json()
    shown = client.get("/api/v1/account").json()["filings"]
    assert {f["filing_id"] for f in shown} == {first["filing_id"], second["filing_id"]}
    assert first["packets"] == next(
        f["packets"] for f in shown if f["filing_id"] == first["filing_id"]
    )
    assert shown[0]["expires_in_hours"] == 23


def test_only_the_three_newest_filings_are_kept(root):
    ids = []
    for age in (400, 300, 200, 100):
        ids.append(submit(payload()).json()["filing_id"])
        then = time.time() - age
        os.utime(root / client.account / ids[-1], (then, then))
    assert [packet(i).status_code for i in ids] == [404, 200, 200, 200]
    assert not (root / "audit" / ids[0]).exists()


def test_a_name_cannot_escape_the_filing_directory(root):
    filing_id = submit(payload(first_name="../../../x", last_name="/etc/y")).json()["filing_id"]
    assert packet(filing_id).status_code == 200
    assert {p.name for p in root.iterdir()} == {client.account, "audit"}


def test_erase_removes_everything_and_is_idempotent(root):
    filing_id = submit(payload()).json()["filing_id"]
    for _ in range(2):
        assert client.delete(f"/api/v1/filings/{filing_id}").status_code == 204
    assert not list(root.rglob(filing_id))
    assert packet(filing_id).status_code == 404


def test_expired_filings_are_unreachable_then_purged(root):
    filing_id = submit(payload()).json()["filing_id"]
    old = time.time() - filings.retention_seconds() - 60
    os.utime(root / client.account / filing_id, (old, old))

    assert packet(filing_id).status_code == 404
    assert client.get("/api/v1/account").json()["filings"] == []
    assert filings.purge_expired() == 1
    assert not (root / client.account / filing_id).exists()


def test_forms_of_a_killed_server_are_removed_from_memory(root, tmp_path_factory, monkeypatch):
    memory = tmp_path_factory.mktemp("memory")
    monkeypatch.setattr(filings, "_MEMORY_DISK", memory)
    left, in_use, foreign = memory / "quadtax-a", memory / "quadtax-b", memory / "other"
    for folder in (left, in_use, foreign):
        folder.mkdir()
    for folder in (left, foreign):
        os.utime(folder, (0, 0))
    filings.purge_expired()
    assert [f.exists() for f in (left, in_use, foreign)] == [False, True, True]


def test_readable_packets_from_before_encryption_are_purged(root):
    old = time.time() - filings.retention_seconds() - 60
    (root / ("c" * 32)).mkdir()
    (root / ("c" * 32) / "packet_federal.pdf").write_bytes(b"%PDF")
    os.utime(root / ("c" * 32), (old, old))
    filings.purge_expired()
    assert not (root / ("c" * 32)).exists()


def test_the_log_of_a_filing_without_packets_expires_too(root):
    old = time.time() - filings.retention_seconds() - 60
    stopped, recent, foreign = (root / "audit" / name for name in ("a" * 32, "b" * 32, "keep-me"))
    for folder in (stopped, recent, foreign):
        folder.mkdir(parents=True)
        (folder / "audit.sealed").write_text("{}")
    for folder in (stopped, foreign):
        os.utime(folder, (old, old))

    assert filings.purge_expired() == 1
    assert not stopped.exists()
    assert recent.exists() and foreign.exists()


def test_a_crash_leaks_nothing_and_leaves_nothing(root, tmp_path_factory, monkeypatch):
    memory = tmp_path_factory.mktemp("memory")
    monkeypatch.setattr(filings, "_MEMORY_DISK", memory)
    with patch(
        "src.api.main.TaxEngine.run_full_pipeline",
        side_effect=RuntimeError("SECRET_PATH=/home/x 234567891"),
    ):
        response = submit(payload())
    assert response.status_code == 500
    assert "Reference:" in response.json()["detail"]
    assert "SECRET_PATH" not in response.text and "234567891" not in response.text
    assert not [p for p in root.rglob("*") if p.is_file()]
    assert not list(memory.iterdir())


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


@pytest.mark.parametrize("code", [0, 99])
def test_an_income_code_we_do_not_know_stops_the_return(code):
    """It used to end in an internal error."""
    body = payload("china_phd")
    body["documents"]["form_1042s"][0]["income_code"] = code
    response = submit(body)
    assert response.status_code == 422
    assert "income code (box 1)" in " ".join(response.json()["detail"]["reasons"])
    assert submit({**body, "force_assembly": True}).status_code == 200
