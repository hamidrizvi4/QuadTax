"""POST /ocr and /draft: limits, busy times, and papers that make no sense."""

import threading
from tempfile import SpooledTemporaryFile
from unittest.mock import patch

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from src.api import ocr_endpoint
from src.api.main import app
from src.api.rate_limit import client_key
from src.intake.document_extractor import FileReport, OcrResult
from src.llm_config import ModelUnavailableError
from tests import signed_in
from tests.test_returns.filers import DOCUMENTS



@pytest.fixture(autouse=True)
def client():
    global browser
    browser = signed_in.filer()


@pytest.fixture
def reader():
    with patch.object(ocr_endpoint, "DocumentExtractor") as extractor:
        extractor.return_value.read_file.side_effect = lambda data, name, year: OcrResult(
            files=[FileReport(filename=name, doc_type="w2", label="Form W-2", status="ok")]
        )
        yield extractor.return_value.read_file


def upload(data=b"%PDF-1.4", name="w2.pdf", **headers):
    return browser.post("/api/v1/ocr", files={"file": (name, data)}, headers=headers)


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


def test_an_upload_needs_the_key_a_sign_in_and_a_consent(reader):
    files = {"file": b"x"}
    assert TestClient(app).post("/api/v1/ocr", files=files).status_code == 401
    response = TestClient(app, headers=signed_in.AUTH).post("/api/v1/ocr", files=files)
    assert (response.status_code, response.json()["detail"]) == (401, {"error": "signed_out"})
    response = signed_in.filer(agreed=False).post("/api/v1/ocr", files=files)
    assert (response.status_code, response.json()["detail"]) == (403, {"error": "consent_required"})
    reader.assert_not_called()


def test_limit_counts_each_browser_not_our_own_web_server(reader):
    for n in range(60):
        # A visitor can write anything in front of the address our proxy adds.
        assert upload(**{"X-Forwarded-For": f"10.0.0.{n}, 203.0.113.1"}).status_code == 200
    assert upload(**{"X-Forwarded-For": "203.0.113.1"}).status_code == 429
    assert upload(**{"X-Forwarded-For": "203.0.113.2"}).status_code == 200


@pytest.mark.parametrize(
    "header,proxies,visitor",
    [
        ("1.1.1.1", "1", "1.1.1.1"),
        ("9.9.9.9, 1.1.1.1", "1", "1.1.1.1"),
        ("9.9.9.9, 1.1.1.1, 2.2.2.2", "2", "1.1.1.1"),
        ("1.1.1.1", "2", "1.1.1.1"),
        ("::ffff:1.1.1.1", "1", "1.1.1.1"),
        ("2001:db8:1:2:aaaa::1", "1", "2001:db8:1:2::/64"),
        ("", "1", "testclient"),
    ],
)
def test_address_of_the_visitor(monkeypatch, header, proxies, visitor):
    monkeypatch.setenv("QUADTAX_TRUSTED_PROXIES", proxies)
    scope = {
        "type": "http", "client": ("testclient", 1),
        "headers": [(b"x-forwarded-for", header.encode())],
    }
    assert client_key(Request(scope)) == visitor


def test_all_visitors_together_are_limited_too(reader):
    codes = [upload(**{"X-Forwarded-For": f"10.1.{n // 50}.1"}).status_code for n in range(601)]
    assert codes == [200] * 600 + [429]


def test_a_busy_server_says_so_and_leaves_room_for_the_others(reader, monkeypatch):
    monkeypatch.setattr(ocr_endpoint, "_places", threading.BoundedSemaphore(1))
    with ocr_endpoint._places:
        response = upload()
    assert (response.status_code, response.headers["Retry-After"]) == (503, "3")
    assert upload().status_code == 200


def test_a_busy_model_provider_is_no_fault_of_the_file(reader):
    reader.side_effect = ModelUnavailableError()
    response = upload()
    assert response.status_code == 503 and "Retry-After" not in response.headers
    assert "Try again in a minute" in response.json()["detail"]


def test_uploads_stay_in_memory(reader):
    with patch.object(SpooledTemporaryFile, "rollover") as write_to_disk:
        assert upload(b"%PDF" + bytes(14_000_000)).status_code == 200
    write_to_disk.assert_not_called()


@pytest.mark.parametrize(
    "paper,problem",
    [
        ({"w2s": [{"box_1_wages": 1e300}]}, "a number that cannot be right"),
        ({"w2s": [{"box_1_wages": -1}]}, "a number that cannot be right"),
        ({"w2s": [{"employer_name": "A" * 1001}]}, "a text that is too long"),
        ({"w2s": [{}] * 41}, "too many papers"),
        ({"i94": {"travel_events": [{}] * 501}}, "too many rows"),
    ],
)
def test_impossible_papers_are_refused(paper, problem):
    response = browser.post("/api/v1/draft", json={"documents": [paper]})
    assert response.status_code == 422
    assert problem in response.json()["detail"][0]["msg"]


def test_an_error_does_not_send_the_input_back():
    body = b'{"documents": [{"w2s": [{"employee_name": "PRIYA SHARMA", "box_1_wages": Infinity}]}]}'
    response = browser.post(
        "/api/v1/draft", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert "SHARMA" not in response.text


def test_misread_values_are_asked_for_instead_of_breaking_the_draft():
    papers = {
        "passport": {
            "first_name": "\u4f1f", "last_name": "ZHANG", "date_of_birth": "1999-02-31",
            "expiration_date": "never",
        },
        "w2s": [{"employee_name": "WEI ZHANG", "box_1_wages": 5000}],
        "i94": {"latest_entry_date": "last fall", "travel_events": [{"date": "0204-08-01", "kind": "arrival"}]},
    }
    draft = browser.post("/api/v1/draft", json={"documents": [papers]}).json()
    identity, fields = draft["intake"]["identity"], {f["path"]: f for f in draft["fields"]}
    assert (identity["first_name"], identity["last_name"]) == ("Wei", "ZHANG")
    assert identity["date_of_birth"] is None and fields["identity.date_of_birth"]["needs_answer"]
    assert draft["intake"]["residency"]["travel"] == []


def test_draft_merges_documents_in_any_order():
    parts = DOCUMENTS["india_fica"]
    split = [{key: value} for key, value in parts.items()]
    bodies = [
        browser.post("/api/v1/draft", json={"documents": docs}).json()["intake"]
        for docs in (split, split[::-1])
    ]
    assert bodies[0] == bodies[1]
    assert bodies[0]["identity"]["last_name"] == "Sharma"
    assert bodies[0]["identity"]["ssn"] == "234567891"


def test_no_income_asks_nothing_about_income():
    papers = [DOCUMENTS["no_income"]]
    fields = browser.post("/api/v1/draft", json={"documents": papers}).json()["fields"]
    paths = {f["path"] for f in fields}
    assert not {p for p in paths if p.startswith(("ny.", "banking.", "income.", "extras."))}
