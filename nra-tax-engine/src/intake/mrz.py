"""Passport machine-readable zone (ICAO 9303, TD3) parser with check digits.

The LLM transcribes the two MRZ lines; this module decides whether they were
transcribed correctly. If the check digits do not add up the value is rejected
and the filer is asked, so a misread passport number never reaches a tax form.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Optional

from src.database.countries import from_iso3

_WEIGHTS = (7, 3, 1)


def _value(ch: str) -> int:
    if ch.isdigit():
        return int(ch)
    if ch == "<":
        return 0
    return ord(ch) - 55  # A=10 … Z=35


def check_digit(field: str) -> int:
    return sum(_value(c) * _WEIGHTS[i % 3] for i, c in enumerate(field)) % 10


def _valid(field: str, digit: str) -> bool:
    if digit == "<":
        return set(field) <= {"<"}
    return digit.isdigit() and check_digit(field) == int(digit)


def parse_mrz(line1: str, line2: str, today: Optional[date] = None) -> Optional[dict]:
    """Return verified passport fields, or ``None`` when any check digit fails."""
    l1 = re.sub(r"[^A-Z0-9<]", "", (line1 or "").upper()).ljust(44, "<")[:44]
    l2 = re.sub(r"[^A-Z0-9<]", "", (line2 or "").upper())
    if len(l2) < 28 or not l1.startswith("P"):
        return None
    l2 = l2.ljust(44, "<")
    number, number_cd = l2[0:9], l2[9]
    nationality, dob, dob_cd = l2[10:13], l2[13:19], l2[19]
    expiry, expiry_cd = l2[21:27], l2[27]
    if not (_valid(number, number_cd) and _valid(dob, dob_cd) and _valid(expiry, expiry_cd)):
        return None
    if not dob.isdigit():
        return None

    this_year = (today or date.today()).year
    yy = int(dob[:2])
    year = 2000 + yy if 2000 + yy <= this_year else 1900 + yy
    try:
        born = date(year, int(dob[2:4]), int(dob[4:6]))
    except ValueError:
        return None

    # Names hold no digits; a reader may take an O for a 0.
    surname, _, given = l1[5:44].translate(str.maketrans("01258", "OIZSB")).partition("<<")

    def words(s: str) -> str:
        return " ".join(w.capitalize() for w in s.replace("<", " ").split())

    return {
        "last_name": words(surname),
        "first_name": words(given),
        "passport_number": number.replace("<", ""),
        "issuing_country": from_iso3(l1[2:5]),
        "nationality": from_iso3(nationality),
        "date_of_birth": born.isoformat(),
        "sex": l2[20] if l2[20] in "MF" else "",
        "expiration_date": f"20{expiry[:2]}-{expiry[2:4]}-{expiry[4:6]}" if expiry.isdigit() else "",
    }
