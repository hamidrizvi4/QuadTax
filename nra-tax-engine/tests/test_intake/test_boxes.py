"""The second reading: which printed number stands in which box, without a model."""

import numpy as np
import pytest

from src.intake import boxes, local_ocr
from src.intake.document_extractor import (
    Form1042SExtracted,
    I94Extracted,
    SchoolExtracted,
    StateLine,
    TravelEvent,
    W2Extracted,
    check_trips,
    put_new_york_first,
    unprinted_names,
    use_printed_period,
)
from tests.test_intake.test_document_extractor import W2_TEXT

W2 = dict(
    box_1_wages=18000, box_3_ss_wages=18000, box_4_ss_withheld=1116,
    box_5_medicare_wages=18000, box_6_medicare_withheld=261,
)
STATE_LINE = "\n[46,341] NJ\n[240,341] 18,000.00\n[400,341] 300.00"
SECOND_STATE_LINE = "\n[46,351] NY\n[240,351] 18,000.00\n[400,351] 640.00"

PAGE_1042S = """[23,57] 1 Income code
[138,57] 2 Gross income
[368,57] 3 Chapter indicator. Enter "3" or "4"
[781,57] 13f Ch. 3 status code
[23,64] 18
[139,64] 5,000
[368,64] 3
[781,64] 16
[25,89] 3a Exemption code
[139,89] 3b Tax rate
[368,86] 4a Exemption code
[24,98] 04
[139,96] 00.00
[368,93] 15
[24,150] 7a Federal tax withheld
[24,158] 0
[24,270] 10 Total withholding credit (combine boxes 7a, 8, and 9)
[24,278] 0
[28,314] 12f Country code
[28,321] US
[28,347] 12i City or town, state or province, country, ZIP or foreign postal code
[28,354] NEWARK NJ US 07102
[28,380] 13a Recipient's name
[480,380] 13b Recipient's country code
[28,387] MING CHEN
[480,387] CH
[600,314] 17a State income tax withheld"""


def test_an_answer_that_matches_the_page_stays_as_it_is():
    data = W2Extracted(**W2)
    assert boxes.settle(data, W2_TEXT, "w2") == []
    assert data == W2Extracted(**W2)


def test_a_printed_number_in_the_wrong_box_is_moved_and_the_filer_told():
    """18,000.00 is on the paper, so looking for the number alone finds nothing wrong."""
    data = W2Extracted(**{**W2, "box_2_fed_withholding": 1116, "box_4_ss_withheld": 0})
    notes = boxes.settle(data, W2_TEXT, "w2")
    assert (data.box_2_fed_withholding, data.box_4_ss_withheld) == (0, 1116)
    assert notes == ["We were not sure about box 2 and 4. Please compare with your paper."]


def test_codes_next_to_similar_codes():
    """What a real model answered for a blurred page: the status code and the agent's country."""
    data = Form1042SExtracted(
        income_code=16, gross_income=5000, exemption_code="15", exemption_rate=0,
        withholding_agent_state="US", recipient_country_code="US",
    )
    notes = boxes.settle(data, PAGE_1042S, "1042s")
    assert (data.income_code, data.exemption_code) == (18, "04")
    assert (data.withholding_agent_state, data.recipient_country_code) == ("NJ", "CH")
    assert "box 1, 3a, 12i and 13b" in notes[0]


def test_a_box_whose_title_is_unreadable_is_named():
    page = W2_TEXT.replace("4 Social security tax withheld", "4 S")
    notes = boxes.settle(W2Extracted(**W2), page, "w2")
    assert "could not check box 4" in notes[0]


@pytest.mark.parametrize("title, refused", [("1 Wages, tips, other compensation", True), ("17 State income tax", False)])
def test_only_a_missing_main_title_makes_a_paper_useless(title, refused):
    assert boxes.unreadable(W2_TEXT.replace(title, "~~"), "w2") is refused


def test_copies_on_one_page_outvote_a_misread_one():
    copies = "\n".join(f"--- page {n} ---\n{W2_TEXT}" for n in (1, 2, 3))
    copies = copies.replace("[746,130] 261.00", "[746,130] 281.00", 1)
    assert boxes.settle(W2Extracted(**W2), copies, "w2") == []


def test_a_title_over_two_lines():
    page = W2_TEXT.replace("[240,334] 16 State wages, tips, etc.", "[240,320] 16 State\n[240,334] wages")
    data = W2Extracted(**W2, box_15_state="NY", box_16_state_wages=18000)
    assert boxes.settle(data, page + "\n[46,341] NY\n[240,366] 18,000.00", "w2") == []


def test_the_title_state_id_is_not_idaho():
    page = W2_TEXT + "\n[120,330] State\n[120,338] ID"
    data = W2Extracted(**W2, box_15_state="ID")
    boxes.settle(data, page, "w2")
    assert data.box_15_state == ""


@pytest.mark.parametrize("text, amount", [("1,234.56", 1234.56), ("1.234.56", 1234.56), ("5000", 5000), ("43,097", 43097)])
def test_amounts_as_a_reader_may_spell_them(text, amount):
    assert boxes.as_number(text) == amount


def test_two_state_lines_and_new_york_becomes_the_main_one():
    second = StateLine(state="NY", wages=18000, tax=640)
    data = W2Extracted(
        **W2, box_15_state="NJ", box_16_state_wages=18000, box_17_state_income_tax=300, more_states=[second]
    )
    page = W2_TEXT + STATE_LINE + SECOND_STATE_LINE
    assert boxes.settle(data, page, "w2") == []
    put_new_york_first(data)
    assert (data.box_15_state, data.box_17_state_income_tax) == ("NY", 640)
    assert data.more_states == [StateLine(state="NJ", wages=18000, tax=300)]

    forgotten = W2Extracted(**W2, box_15_state="NJ", box_16_state_wages=18000, box_17_state_income_tax=300)
    assert "box 15, 16 and 17" in boxes.settle(forgotten, page, "w2")[0]


def test_an_invented_second_state_line_is_dropped():
    data = W2Extracted(
        **W2, box_15_state="NJ", box_16_state_wages=18000, box_17_state_income_tax=300,
        more_states=[StateLine(state="NJ", wages=18000, tax=300)],
    )
    boxes.settle(data, W2_TEXT + STATE_LINE, "w2")
    assert data.more_states == []


def test_trips_are_compared_with_the_table():
    page = "--- page 1 ---\n[100,200] 2025-08-16\n[400,203] Arrival\n[100,230] 2025-05-01\n[400,233] Departure"
    right = [TravelEvent(date="2025-08-16", kind="arrival"), TravelEvent(date="2025-05-01", kind="departure")]
    data = I94Extracted(travel_events=right)
    assert check_trips(data, page) == []
    data = I94Extracted(travel_events=right[:1])
    assert check_trips(data, page) and data.travel_events == right


def test_the_program_start_is_not_the_start_of_classes():
    page = "[60,1] START OF CLASSES\n[60,2] 20 JANUARY 2021\n[300,2] 16 JANUARY 2021 - 16 MAY 2025"
    data = SchoolExtracted(program_start_date="2021-01-20", program_end_date="2025-05-16")
    use_printed_period(data, page)
    assert data.program_start_date == "2021-01-16"


def test_a_name_that_is_not_on_the_page_is_flagged():
    page = "[1,1] XIN YI SCHNEIDER"
    assert unprinted_names(Form1042SExtracted(recipient_name="Xin Yi Schneider"), page) == []
    assert unprinted_names(Form1042SExtracted(recipient_name="XIN YI SCHNEER"), page)


def test_rows_of_a_tilted_page_are_level_again():
    """Two degrees: the right end of a row is as high as the left end of the row below."""
    slope = 0.035
    rows = [(x, 100 * row) for row in range(1, 9) for x in (50, 700)]
    found = np.array([
        [[x, y + slope * x], [x + 300, y + slope * (x + 300)], [x + 300, y + 20 + slope * (x + 300)], [x, y + 20 + slope * x]]
        for x, y in rows
    ])
    assert np.allclose(local_ocr._straightened(found), [y for _, y in rows], atol=1)


TIN_AND_ACCOUNT = PAGE_1042S + """
[480,60] 13e Recipient's U.S. TIN, if any
[480,400] 13k Recipient's account number
[480,407] 935378846"""


def test_an_account_number_is_not_a_tax_number():
    data = Form1042SExtracted(recipient_us_tin="935378846")
    boxes.settle(data, TIN_AND_ACCOUNT, "1042s")
    assert data.recipient_us_tin == ""


def test_a_printed_tax_number_the_model_left_out_is_filled_in():
    data = Form1042SExtracted()
    notes = boxes.settle(data, TIN_AND_ACCOUNT + "\n[480,67] 973-22-2356", "1042s")
    assert data.recipient_us_tin == "973222356" and "13e" in notes[0]


def test_the_state_number_of_an_employer_is_not_the_federal_one():
    page = W2_TEXT + "\n[46,90] b Employer identification number (EIN)\n[46,96] 36-5077080"
    page += "\n[90,334] Employer's state ID number\n[90,341] 86-7185343"
    data = W2Extracted(**W2, employer_ein="365077080")
    assert boxes.settle(data, page, "w2") == []
    assert data.employer_ein == "365077080"


# A plain table, as some payroll programs print it: the second row is far below the titles.
PLAIN_TABLE = """
[82,399] 15 State
[165,399] State ID
[288,399] 16 State wages
[417,399] 17 State income tax
[684,399] 19 Local income tax
[82,433] NY
[165,433] 808271796
[288,433] 18,000.00
[417,433] 640.00
[82,467] NJ
[165,467] 771234567
[288,467] 18,000.00
[417,467] 300.00
[684,467] 25.00"""


@pytest.mark.parametrize(
    "answered, unsure",
    [
        ([StateLine(state="NJ", wages=18000, tax=300, local_tax=25)], ""),
        ([StateLine(state="NJ", wages=18000, tax=640)], "box 17 and 19."),
        ([], "box 15, 16, 17 and 19."),
    ],
)
def test_the_state_boxes_are_read_as_a_table(answered, unsure):
    page = W2_TEXT.split("[46,334]")[0] + PLAIN_TABLE.strip()
    data = W2Extracted(
        **W2, box_15_state="NY", box_16_state_wages=18000, box_17_state_income_tax=640, more_states=answered
    )
    notes = boxes.settle(data, page, "w2")
    assert unsure in notes[0] if unsure else notes == []
    assert (data.box_15_state, data.box_17_state_income_tax) == ("NY", 640)
    assert data.more_states == [StateLine(state="NJ", wages=18000, tax=300, local_tax=25)]


def test_the_copy_with_more_numbers_counts_when_two_copies_differ():
    first = W2_TEXT + STATE_LINE + SECOND_STATE_LINE
    second = first.replace("[400,351] 640.00", "")
    data = W2Extracted(**W2, box_15_state="NJ", box_16_state_wages=18000, box_17_state_income_tax=640)
    boxes.settle(data, f"--- page 1 ---\n{first}\n--- page 2 ---\n{second}", "w2")
    assert data.box_17_state_income_tax == 300
    assert data.more_states == [StateLine(state="NY", wages=18000, tax=640)]
