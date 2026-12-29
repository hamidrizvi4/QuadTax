"""POST /ocr and /draft, and the per-user rate limit."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.api import ocr_endpoint
from src.api.main import app
from src.api.rate_limit import limiter
from src.intake.document_extractor import FileReport, OcrResult
from tests.test_returns.filers import DOCUMENTS

AUTH = {"Authorization": "Bearer test-key-not-a-secret"}
client = TestClient(app)


@pytest.fixture(autouse=True)
def _fresh_limits():
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture
def reader():
    with patch.object(ocr_endpoint, "DocumentExtractor") as extractor:
        extractor.return_value.read_file.side_effect = lambda data, name, year: OcrResult(
            files=[FileReport(filename=name, doc_type="w2", label="Form W-2", status="ok")]
        )
        yield extractor.return_value.read_file


def upload(data=b"%PDF-1.4", name="w2.pdf", **headers):
    return client.post("/api/v1/ocr", files={"file": (name, data)}, headers={**AUTH, **headers})


def test_one_file_per_request(reader):
    response = upload()
    assert response.status_code == 200
    assert response.json()["files"][0]["filename"] == "w2.pdf"
    reader.assert_called_once_with(b"%PDF-1.4", "w2.pdf", 2025)


def test_empty_and_oversized_files_never_reach_the_model(reader, monkeypatch):
    monkeypatch.setattr(ocr_endpoint, "MAX_UPLOAD_BYTES", 10)
    assert upload(b"").status_code == 422
    assert upload(b"x" * 11).status_code == 413
    reader.assert_not_called()


def test_upload_needs_the_api_key(reader):
    assert client.post("/api/v1/ocr", files={"file": b"x"}).status_code == 401


def test_limit_counts_each_browser_not_our_own_web_server(reader):
    for _ in range(60):
        assert upload(**{"X-Forwarded-For": "203.0.113.1"}).status_code == 200
    assert upload(**{"X-Forwarded-For": "203.0.113.1"}).status_code == 429
    assert upload(**{"X-Forwarded-For": "203.0.113.2"}).status_code == 200


def test_draft_merges_documents_in_any_order():
    parts = DOCUMENTS["india_fica"]
    split = [{key: value} for key, value in parts.items()]
    bodies = [
        client.post("/api/v1/draft", json={"documents": docs}, headers=AUTH).json()["intake"]
        for docs in (split, split[::-1])
    ]
    assert bodies[0] == bodies[1]
    assert bodies[0]["identity"]["last_name"] == "Sharma"
    assert bodies[0]["identity"]["ssn"] == "234567891"


def test_no_income_asks_nothing_about_income():
    fields = client.post(
        "/api/v1/draft", json={"documents": [DOCUMENTS["no_income"]]}, headers=AUTH
    ).json()["fields"]
    paths = {f["path"] for f in fields}
    assert not {p for p in paths if p.startswith(("ny.", "banking.", "income.", "extras."))}
