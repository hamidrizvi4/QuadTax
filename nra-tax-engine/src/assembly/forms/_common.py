"""Formatting shared by the per-form populators."""

from __future__ import annotations

import re
from typing import Optional, Tuple

from src.database.countries import country_name
from src.functions.tax_math import round_dollar


def money(value) -> str:
    """Whole dollars, no commas; blank for zero or missing."""
    if value in (None, ""):
        return ""
    try:
        rounded = int(round_dollar(value))
    except (TypeError, ValueError, ArithmeticError):
        return ""
    return "" if rounded == 0 else str(rounded)


def full_name(ident) -> str:
    parts = [ident.first_name, ident.middle_initial, ident.last_name, ident.suffix]
    return " ".join(p for p in parts if p)


def mailing_address(ident) -> dict:
    """The one address the IRS writes to: the US one, else the foreign one.

    The forms' foreign country/province/postal-code boxes belong to a foreign
    mailing address only; next to a US address they stay empty.
    """
    if ident.us_address_line1:
        return {
            "line1": ident.us_address_line1,
            "line2": ident.us_address_line2,
            "city": ident.us_city,
            "state": ident.us_state,
            "zip": ident.us_zip,
            "country": "",
            "province": "",
            "postal_code": "",
        }
    return foreign_address(ident)


def foreign_address(ident) -> dict:
    """The home address abroad, in the shape :func:`mailing_address` returns."""
    return {
        "line1": ident.foreign_address_line1,
        "line2": ident.foreign_address_line2,
        "city": ident.foreign_city,
        "state": "",
        "zip": "",
        "country": country_name(ident.foreign_country),
        "province": ident.foreign_state_province,
        "postal_code": ident.foreign_postal_code,
    }


def apartment(line2: str) -> str:
    """What goes in a box already labelled "Apt. no.": "5B" from "Apt 5B" or "#5B"."""
    number = re.sub(r"^\s*(?:apartment\b|apt\b|#)[.\s]*(?:no\b\.?|#)?\s*", "", line2 or "", flags=re.I)
    return number or line2


def yes_no(answer: Optional[bool]) -> Tuple[bool, bool]:
    """(yes_box, no_box). IRS Yes/No lines are two independent checkboxes; both
    stay empty when the filer was never asked."""
    return answer is True, answer is False


def date_mdy(iso_date: Optional[str], year_digits: int = 4) -> str:
    """ISO date → MM/DD/YYYY (or MM/DD/YY)."""
    try:
        year, month, day = str(iso_date or "").split("-")
    except ValueError:
        return ""
    return f"{month}/{day}/{year[-year_digits:]}"


def join_nonempty(*parts: str) -> str:
    return ", ".join(p.strip() for p in parts if p and p.strip())
