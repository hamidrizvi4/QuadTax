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
from src.llm_config import ModelUnavailableError

# ICAO Doc 9303 specimen passport.
MRZ = (
    "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<",
    "L898902C36UTO7408122F1204159ZE184226B<<<<<10",
)


@pytest.fixture(autouse=True)
def fake_reading(monkeypatch):
    """Pages in these tests are their text."""
    monkeypatch.setattr(module.local_ocr, "read_page", lambda page: page)


def extractor(answer, text="", error=None):
    """A reader whose file shows ``text`` and whose model says ``answer``."""
    client = MagicMock()
    client.beta.chat.completions.parse.return_value.choices = [
        MagicMock(message=MagicMock(parsed=answer, refusal=None))
    ]
    result = DocumentExtractor(llm_client=client)
    result.parser = MagicMock()
    result.parser.load.side_effect = error
    result.parser.load.return_value = ParsedDocument(pages=[text])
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


PAGE_1042S = """[781,56] 16
[368,86] 4a Exemption code
[25,89] 3a Exemption code
[368,93] 15
[139,96] 00.00
[24,98] 04
[28,347] 12i City or town, state or province, country, ZIP or foreign postal code
[603,350] JERSEY CITY NJ 07302
[28,354] NEW YORK NY 10003"""


# The second pair is what a real model once answered.
@pytest.mark.parametrize("code, state", [("", ""), ("،", "NEW YORK")])
def test_boxes_the_model_did_not_read_are_read_from_the_page(code, state):
    form = Form1042SExtracted(
        income_code=16, gross_income=6000, exemption_code=code, withholding_agent_state=state
    )
    assert "Box 3a" in check_1042s(Form1042SExtracted(income_code=16, gross_income=6000), 2025)[0]
    module.fill_blank_boxes(form, PAGE_1042S)
    assert (form.exemption_code, form.withholding_agent_state) == ("04", "NY")
    assert check_1042s(form, 2025) == []

    # What the model did read stays, and nothing is made up from an empty box.
    read = Form1042SExtracted(exemption_code="02", withholding_agent_state="CA")
    module.fill_blank_boxes(read, PAGE_1042S)
    assert (read.exemption_code, read.withholding_agent_state) == ("02", "CA")
    blank = Form1042SExtracted()
    module.fill_blank_boxes(blank, PAGE_1042S.replace("[24,98] 04\n", ""))
    assert blank.exemption_code == ""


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
    assert parse.call_args.kwargs["messages"][1]["content"] == f"--- page 1 ---\n{W2_TEXT}"


@pytest.mark.parametrize(
    "pages,read",
    [
        (["Form I-20", "", ""], 1),  # its data is on page 1
        (["", "Form W-2", "", ""], 3),  # the page with the title and the next one
        (["", "", ""], 3),  # no title: all of them
    ],
)
def test_only_pages_with_data_are_read(pages, read):
    doc = ParsedDocument(pages=list(pages))
    module._read_locally(doc)
    assert doc.text.count("--- page") == read


def test_reading_stops_after_a_while(monkeypatch):
    monkeypatch.setattr(module, "_READING_SECONDS", -1)
    doc = ParsedDocument(pages=["", "", ""])
    module._read_locally(doc)
    assert doc.text.count("--- page") == 1


@pytest.mark.parametrize("wages", [float("nan"), float("inf"), -5, 1e300])
def test_an_impossible_answer_of_the_model_is_not_used(wages):
    reader, _ = extractor(W2Extracted(**{**GOOD_W2, "box_1_wages": wages}), text=W2_TEXT)
    result = reader.read_file(b"x", "w2.pdf")
    assert not result.w2s and result.files[0].status == "failed"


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


def test_the_first_reading_counts_when_the_second_look_fails():
    reader, parse = extractor(None, text=W2_TEXT + "\n[400,500] 640.00")
    reply = MagicMock(choices=[MagicMock(message=MagicMock(parsed=W2Extracted(**GOOD_W2)))])
    parse.side_effect = [reply, ModelUnavailableError()]
    result = reader.read_file(b"x", "w2.pdf")
    assert result.w2s[0].box_1_wages == 18000
    assert result.files[0].status == "check" and "$640.00" in result.files[0].messages[0]


def test_a_busy_provider_is_not_blamed_on_the_paper():
    reader, parse = extractor(None, text=W2_TEXT)
    parse.side_effect = ModelUnavailableError()
    with pytest.raises(ModelUnavailableError):
        reader.read_file(b"x", "w2.pdf")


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
