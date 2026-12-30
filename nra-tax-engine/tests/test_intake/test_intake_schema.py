"""What a person may type into the answers."""

import pytest
from pydantic import ValidationError

from src.functions.letters import lost_letters, printable
from src.intake.intake_schema import (
    IntakeExtras,
    IntakeIdentity,
    IntakeResidency,
    IntakeStay,
)


@pytest.mark.parametrize(
    "answers,message",
    [
        ({"date_of_birth": "2001-02-30"}, "not a date"),
        ({"date_of_birth": "2099-01-01"}, "in the future"),
        ({"date_of_birth": "0201-01-01"}, "Check the year"),
        ({"visa_expiration": "soon"}, "not a date"),
        ({"last_name": "\u5f20\u4f1f"}, "Use Latin letters, as in your passport"),
        ({"last_name": "A" * 301}, "at most 300"),
        ({"ssn": "12345"}, "9 digits"),
        ({"nickname": "Pri"}, "not permitted"),
    ],
)
def test_refused(answers, message):
    with pytest.raises(ValidationError, match=message):
        IntakeIdentity(**answers)


def test_every_answer_is_one_line():
    identity = IntakeIdentity(first_name="  Priya\x00\n R ", us_city="New\u00a0York", ssn="234-56-7891")
    assert (identity.first_name, identity.us_city, identity.ssn) == ("Priya R", "New York", "234567891")


@pytest.mark.parametrize("amount", [float("nan"), float("inf"), -1, 1e9])
def test_amounts_are_real(amount):
    with pytest.raises(ValidationError):
        IntakeExtras(charitable_cash_gifts=amount)


def test_trips_run_forwards():
    with pytest.raises(ValidationError, match="before you entered"):
        IntakeStay(entry_date="2025-08-01", exit_date="2025-07-01")
    with pytest.raises(ValidationError, match="no entry date"):
        IntakeStay(entry_date="", exit_date="2025-07-01")
    assert IntakeStay(entry_date="2025-08-01", exit_date="2025-08-01").exit_date == "2025-08-01"
    with pytest.raises(ValidationError):
        IntakeResidency(first_us_arrival_year=20255)


@pytest.mark.parametrize(
    "typed,printed",
    [
        ("\u015ar\u012bniv\u0101san", "Srinivasan"),
        ("Wa\u0142\u0119sa-M\u00fcller", "Walesa-M\u00fcller"),
        ("Jos\u00e9 O\u2019Connor", "Jos\u00e9 O\u2019Connor"),
        ("Nguy\u1ec5n \u0110\u1ee9c", "Nguyen Duc"),
        ("e\u0301", "\u00e9"),
    ],
)
def test_letters_the_forms_lack_lose_their_accent(typed, printed):
    assert printable(typed) == printed
    assert lost_letters(typed) == ""


def test_other_scripts_are_noticed():
    assert lost_letters("Zhang \u4f1f") == "\u4f1f"
    assert lost_letters("\u0410\u043d\u043d\u0430") == "\u0410\u043d\u043d\u0430"
