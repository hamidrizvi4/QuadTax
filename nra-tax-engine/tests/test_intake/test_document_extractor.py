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


class Page:
    """A page image that reads as ``text`` when it is the right way up."""

    def __init__(self, text, angle=0):
        self.text, self.angle = text, angle

    def rotate(self, angle, expand):
        return Page(self.text, (self.angle + angle) % 360)


@pytest.fixture(autouse=True)
def fake_reading(monkeypatch):
    monkeypatch.setattr(
        module.local_ocr, "read_pages",
        lambda pages: "\n".join("" if p.angle else p.text for p in pages),
    )


def extractor(answer, text="", error=None, angle=0):
    """A reader whose file shows ``text`` and whose model says ``answer``."""
    client = MagicMock()
    client.beta.chat.completions.parse.return_value.choices = [
        MagicMock(message=MagicMock(parsed=answer, refusal=None))
    ]
    result = DocumentExtractor(llm_client=client)
    result.parser = MagicMock()
    result.parser.load.side_effect = error
    result.parser.load.return_value = ParsedDocument(pages=[Page(text, angle)])
    return result, client.beta.chat.completions.parse


GOOD_W2 = dict(
    box_1_wages=18000, box_3_ss_wages=18000, box_4_ss_withheld=1116,
    box_5_medicare_wages=18000, box_6_medicare_withheld=261, tax_year=2025,
)


W2_TEXT = "[40,300] Form W-2 Wage and Tax Statement 2025\n[450,40] 18,000.00\n[700,60] 1116.00 261.00"


def test_printed_title_decides_the_type_without_a_second_model_call():
    reader, parse = extractor(W2Extracted(**GOOD_W2), text=W2_TEXT)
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


def test_a_most_recent_i94_page_is_not_taken_for_a_travel_history():
    page = I94Extracted(travel_events=[TravelEvent(date="2025-08-24", kind="arrival")])
    reader, _ = extractor(page, text="Most Recent I-94")
    result = reader.read_file(b"x", "recent.pdf")
    assert result.i94.latest_entry_date == "2025-08-24" and not result.i94.travel_events
    assert result.files[0].status == "check" and "travel history" in result.files[0].messages[0]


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


def test_only_text_goes_to_the_model():
    reader, parse = extractor(W2Extracted(**GOOD_W2), text=W2_TEXT)
    reader.read_file(b"x", "w2.jpg")
    assert parse.call_args.kwargs["messages"][1]["content"] == W2_TEXT


def test_a_sideways_photo_is_turned_until_its_title_can_be_read():
    reader, _ = extractor(W2Extracted(**GOOD_W2), text=W2_TEXT, angle=90)
    assert reader.read_file(b"x", "IMG_1.jpg").files[0].doc_type == "w2"


def test_an_amount_that_is_not_on_the_paper_is_flagged():
    invented = W2Extracted(**{**GOOD_W2, "box_2_fed_withholding": 1500})
    reader, _ = extractor(invented, text=W2_TEXT)
    report = reader.read_file(b"x", "w2.pdf").files[0]
    assert report.status == "check"
    assert "$1,500.00" in report.messages[0] and "$18,000.00" not in report.messages[0]


def test_a_printed_amount_the_model_left_out_is_asked_for_again():
    paper = W2_TEXT + "\n[400,500] 640.00\n[10,520] 0042\n[10,540] 2025\n[10,560] 19990314"
    first, second = W2Extracted(**GOOD_W2), W2Extracted(**GOOD_W2, box_17_state_income_tax=640)
    reader, parse = extractor(None, text=paper)
    replies = [MagicMock(choices=[MagicMock(message=MagicMock(parsed=w))]) for w in (first, second)]
    parse.side_effect = replies
    result = reader.read_file(b"x", "w2.pdf")
    assert result.w2s[0].box_17_state_income_tax == 640
    assert result.files[0].status == "ok"
    assert "640.00" in parse.call_args.kwargs["messages"][0]["content"]


def test_an_amount_left_out_twice_is_shown_to_the_filer():
    reader, parse = extractor(W2Extracted(**GOOD_W2), text=W2_TEXT + "\n[400,500] 640.00")
    report = reader.read_file(b"x", "w2.pdf").files[0]
    assert parse.call_count == 2
    assert report.status == "check" and "$640.00" in report.messages[0]


@pytest.mark.parametrize(
    "address,apt,city,expected",
    [
        ("88 MONTGOMERY ST APT 5B, JERSEY CITY NJ", "APT 5B", "JERSEY CITY", ("88 MONTGOMERY ST", "APT 5B")),
        ("88 MONTGOMERY ST APT 5B", "5B", "JERSEY CITY", ("88 MONTGOMERY ST", "5B")),
        ("33 WASHINGTON SQ W RM 1204", "", "NEW YORK", ("33 WASHINGTON SQ W", "RM 1204")),
        ("12 ELM ST #4", "", "", ("12 ELM ST", "#4")),
        ("5B ROOMFIELD RD", "", "", ("5B ROOMFIELD RD", "")),
        ("100 UNITY AVE", "", "", ("100 UNITY AVE", "")),
    ],
)
def test_street_and_unit_are_kept_apart(address, apt, city, expected):
    assert module.split_unit(address, apt, city) == expected


def test_state_code_from_an_address_line():
    assert module._state_code("NEW YORK NY 10003") == "NY"
