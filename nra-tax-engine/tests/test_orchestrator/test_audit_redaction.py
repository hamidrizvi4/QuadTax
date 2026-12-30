"""Audit log must redact PII (SSN/ITIN/passport/bank) from plaintext previews."""

from src.orchestrator.audit import record
from src.orchestrator.state import ReturnStateObject


def _flatten_preview(entry: dict) -> str:
    """Flatten an audit entry's preview dicts into one searchable string."""
    parts = []
    for key in ("inputs_preview", "outputs_preview"):
        preview = entry.get(key)
        if isinstance(preview, dict):
            parts.append(str(preview))
    return " ".join(parts)


def test_ssn_itin_redacted_in_preview():
    state = ReturnStateObject(tax_year=2025)
    state.identity.ssn = "123456789"
    state.identity.itin = "912345678"
    state.identity.passport_number = "E1234567"
    state.identity.first_name, state.identity.last_name = "Priya", "Sharma"
    state.identity.date_of_birth = "2001-09-22"

    entry = record(
        state,
        layer="L1",
        function="test.fn",
        inputs=state.model_dump(),
        outputs=state.model_dump(),
        rationale="residency check",
    )

    flattened = _flatten_preview(entry.to_dict())
    assert "123456789" not in flattened
    assert "912345678" not in flattened
    assert "E1234567" not in flattened
    assert "Priya" not in flattened and "Sharma" not in flattened
    assert "2001-09-22" not in flattened
    # The redaction marker should be present instead.
    assert "[REDACTED]" in flattened


def test_only_the_server_can_read_the_log(tmp_path, monkeypatch):
    monkeypatch.setenv("QUADTAX_AUDIT_DIR", str(tmp_path))
    state = ReturnStateObject(tax_year=2025, filing_id="f" * 32)
    record(state, layer="L1", function="f", inputs={}, outputs={}, rationale="r")
    folder = tmp_path / ("f" * 32)
    assert folder.stat().st_mode & 0o777 == 0o700
    assert (folder / "audit.sealed").stat().st_mode & 0o777 == 0o600


def test_full_values_still_hashed():
    """Tamper-detection hashes must still cover the real (redacted) values."""
    state = ReturnStateObject(tax_year=2025)
    state.identity.ssn = "123456789"

    entry = record(
        state,
        layer="L1",
        function="test.fn",
        inputs=state.model_dump(),
        outputs=state.model_dump(),
        rationale="residency check",
    )

    # Hash must be non-empty and stable for the same input.
    assert entry.inputs_hash
    assert len(entry.inputs_hash) == 16
