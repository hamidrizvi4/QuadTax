"""Identity numbers stay here: the model sees made-up ones, the filer's return the real ones."""

import re

import pytest

from src.intake.document_extractor import PassportExtracted, W2Extracted
from src.intake.masking import MaskedText

MRZ = ("P<INDSHARMA<<PRIYA<R<<<<<<<<<<<<<<<<<<<<<<<<", "T8203914<6IND0109224F3208117<<<<<<<<<<<<<<<6")


def sent(text):
    return re.sub(r"^\[\d+,\d+\] ", "", MaskedText(f"[36,32] {text}").text)


@pytest.mark.parametrize(
    "number",
    [
        "234-56-7891", "234 56 7891", "234567891", "T8203914", "EJ4829017", "C01X00T47",
        "N0034827165", "483920174A6", "0012345678901",
    ],
)
def test_identity_numbers_do_not_leave(number):
    masked = sent(number)
    assert masked != number and len(masked) == len(number)
    assert re.sub(r"\d", "0", masked) == re.sub(r"\d", "0", number)


@pytest.mark.parametrize(
    "text",
    [
        "18000.00", "$1,234,567.00", "1234567.89", "450000", "13-5562308", "2025-01-18", "20010922",
        "22SEP2001", "11/08/2032", "NEW YORK NY 10003", "NY10003", "105EAST17TH STREET", "F-1",
        "OMB NO. 1545-0008", "Form 1042-S", "(212) 555-0100",
    ],
)
def test_amounts_dates_and_places_are_left_alone(text):
    assert sent(text) == text


def answer(schema, masked, **fields):
    """A model that copies what it was sent."""
    return masked.restore(schema(**{k: v(masked.text) for k, v in fields.items()}))


def test_the_real_number_comes_back_however_it_is_written():
    masked = MaskedText("[1,1] SSN 234-56-7891\n[1,2] JERSEY CITY NJ 07302-1234\n[1,9] 234567891")
    assert "7891" not in masked.text and masked.text.count(sent_ssn(masked)) == 1
    for write in (str, lambda n: n.replace("-", ""), lambda n: n.replace("-", " ")):
        w2 = answer(W2Extracted, masked, employee_ssn_or_itin=lambda t: write(sent_ssn(masked)))
        assert re.sub(r"\D", "", w2.employee_ssn_or_itin) == "234567891"
    zip_code = re.search(r"NJ (\d{5}-\d{4})", masked.text)[1]
    w2 = answer(W2Extracted, masked, employee_zip=lambda t: zip_code, employee_city=lambda t: zip_code[:5])
    assert (w2.employee_zip, w2.employee_city) == ("07302-1234", "07302")


def sent_ssn(masked):
    return re.search(r"SSN (\S+)", masked.text)[1]


def test_a_number_that_is_not_on_the_paper_is_left_blank():
    masked = MaskedText("[1,1] SSN 234-56-7891\n[1,2] 13-5562308")
    slipped = sent_ssn(masked)[:-1] + ("1" if sent_ssn(masked)[-1] != "1" else "2")
    w2 = masked.restore(W2Extracted(employee_ssn_or_itin=slipped, employer_ein="13-5562308"))
    assert (w2.employee_ssn_or_itin, w2.employer_ein) == ("", "13-5562308")


def test_the_machine_readable_lines_are_read_here_and_not_sent():
    masked = MaskedText(f"[1,1] Passport No.\n[1,2] T8203914\n[1,8] {MRZ[0]}\n[1,9] {MRZ[1]}")
    assert "<" not in masked.text and "8203914" not in masked.text
    passport = answer(PassportExtracted, masked, passport_number=lambda t: t.splitlines()[1][6:])
    assert (passport.mrz_line_1, passport.mrz_line_2) == MRZ
    assert passport.passport_number == "T8203914"


def test_a_number_in_three_boxes_is_hidden_but_a_row_of_amounts_is_not():
    boxes = MaskedText("[36,32] 234\n[60,32] 56\n[84,33] 7891")
    assert not {"234", "7891"} & {line.split()[1] for line in boxes.text.splitlines()}
    whole = "-".join(line.split()[1] for line in boxes.text.splitlines())
    assert boxes.restore(W2Extracted(employee_ssn_or_itin=whole)).employee_ssn_or_itin == "234-56-7891"
    row = "[36,32] 234\n[260,32] 56\n[484,32] 2025"
    assert MaskedText(row).text == row
