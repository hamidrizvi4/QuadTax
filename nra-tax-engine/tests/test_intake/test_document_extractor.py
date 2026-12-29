"""Reading one file: type detection, clean-up, checks, and never raising."""

from unittest.mock import MagicMock

import pytest

from src.intake import document_extractor as module
from src.intake.document_extractor import (
    DocumentExtractor,
    Form1042SExtracted,
    I94Extracted,
    PassportExtracted,
    TravelEvent,
    W2Extracted,
    check_1042s,
    check_w2,
)
from src.intake.mrz import parse_mrz
from src.intake.ocr_parser import ParsedDocument, UnreadableDocumentError

# ICAO Doc 9303 specimen passport.
MRZ = (
    "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<",
    "L898902C36UTO7408122F1204159ZE184226B<<<<<10",
)


def extractor(answer, text="", error=None):
    """A reader whose file has ``text`` as its text layer and whose model says ``answer``."""
    client = MagicMock()
    client.beta.chat.completions.parse.return_value.choices = [
        MagicMock(message=MagicMock(parsed=answer, refusal=None))
    ]
    result = DocumentExtractor(llm_client=client)
    result.parser = MagicMock()
    result.parser.load.side_effect = error
    result.parser.load.return_value = MagicMock(
        spec=ParsedDocument, text=text, image_parts=lambda **_: []
    )
    return result, client.beta.chat.completions.parse


GOOD_W2 = dict(
    box_1_wages=18000, box_3_ss_wages=18000, box_4_ss_withheld=1116,
    box_5_medicare_wages=18000, box_6_medicare_withheld=261, tax_year=2025,
)


def test_printed_title_decides_the_type_without_a_second_model_call():
    reader, parse = extractor(W2Extracted(**GOOD_W2), text="Form W-2 Wage and Tax Statement 2025")
    result = reader.read_file(b"x", "scan.pdf")
    assert result.files[0].status == "ok"
    assert result.files[0].doc_type == "w2"
    assert len(result.w2s) == 1
    assert parse.call_count == 1


@pytest.mark.parametrize(
    "text,doc_type",
    [
        ("Form 1042-S Foreign Person's U.S. Source Income", "1042s"),
        ("Form 1098-T Tuition Statement", "other"),
        ("Form 1099-INT Interest Income", "1099"),
        ("Certificate of Eligibility for Exchange Visitor DS-2019", "school"),
        ("Travel History Results", "i94"),
    ],
)
def test_types_by_title(text, doc_type):
    reader, parse = extractor(None)
    assert reader.classify(MagicMock(text=text)) == doc_type
    parse.assert_not_called()


def test_unneeded_document_is_ignored_not_failed():
    reader, _ = extractor(None, text="Form 1098-T Tuition Statement")
    assert reader.read_file(b"x", "1098t.pdf").files[0].status == "ignored"


@pytest.mark.parametrize(
    "error", [UnreadableDocumentError("This PDF has a password."), RuntimeError("boom 234567891")]
)
def test_a_bad_file_reports_itself(error):
    reader, _ = extractor(None, error=error)
    report = reader.read_file(b"x", "bad.pdf").files[0]
    assert report.status == "failed"
    assert report.messages and "234567891" not in report.messages[0]


def test_w2_arithmetic_catches_a_misread_box():
    assert check_w2(W2Extracted(**GOOD_W2), 2025) == []
    misread = W2Extracted(**{**GOOD_W2, "box_4_ss_withheld": 116})
    assert "Social Security" in check_w2(misread, 2025)[0]
    assert "2024" in check_w2(W2Extracted(**{**GOOD_W2, "tax_year": 2024}), 2025)[0]


def test_1042s_checks():
    good = Form1042SExtracted(income_code=16, gross_income=6000, fed_withheld=840, tax_year=2025)
    assert check_1042s(good, 2025) == []
    assert check_1042s(good.model_copy(update={"gross_income": 0}), 2025)


def test_masked_ssn_is_dropped_instead_of_printed():
    assert module.nine_digits("XXX-XX-7891") == ""
    assert module.nine_digits("234-56-7891") == "234567891"


def test_days_are_counted_in_python_not_by_the_model():
    travel = I94Extracted(
        travel_events=[
            TravelEvent(date="2025-01-10", kind="arrival"),
            TravelEvent(date="2025-01-19", kind="departure"),
        ],
        days_current_year=999,
    )
    reader, _ = extractor(travel, text="Travel History")
    assert reader.read_file(b"x", "i94.pdf").i94.days_current_year == 10


def test_passport_check_digits():
    parsed = parse_mrz(*MRZ)
    assert parsed["last_name"] == "Eriksson"
    assert parsed["passport_number"] == "L898902C3"
    assert parsed["date_of_birth"] == "1974-08-12"
    assert (parsed["sex"], parsed["expiration_date"]) == ("F", "2012-04-15")
    assert parse_mrz(MRZ[0], MRZ[1].replace("L898902C3", "L898902C8", 1)) is None


def test_unverified_passport_asks_for_a_check():
    reader, _ = extractor(PassportExtracted(passport_number="X1"), text="P<UTOERIKSSON<<ANNA")
    assert reader.read_file(b"x", "p.pdf").files[0].status == "check"
