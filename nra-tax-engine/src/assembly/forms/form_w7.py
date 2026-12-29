"""Form W-7 — Application for IRS Individual Taxpayer Identification Number.

Attached to Form 1040-NR when the filer has no SSN and no existing ITIN
(or the ITIN has expired due to 3-year non-use).

Field positions/labels below were verified against the real vendored
``assets/templates/2025/fw7.pdf`` by walking its widget annotations
(fully-qualified field name, real ``/AP /N`` export states, and ``/Rect``
position) and cross-referencing against the printed text extracted with
per-word (x, y) coordinates — not the AcroForm's linear field order, which
does not track visual/line order on this multi-column IRS form.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.assembly.forms._common import (
    date_mdy,
    foreign_address,
    join_nonempty,
    mailing_address,
)
from src.database.countries import country_name

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


def _fmt_comb_date(iso_date: str | None) -> str:
    """Convert an ISO ``YYYY-MM-DD`` date to the 8-character ``MMDDYYYY``
    comb-field format this PDF's date fields expect (no separators — the
    fields are fixed 8-cell comb fields, so a 10-character ``MM/DD/YYYY``
    string gets silently truncated by pypdf). Used for line 4's date of
    birth, and line 6d's "date of entry into the United States"; both are
    real 8-cell ``/MaxLen 8`` comb fields per a raw widget-annotation dump
    of the vendored template."""
    if not iso_date:
        return ""
    parts = iso_date.split("-")
    if len(parts) != 3:
        return iso_date
    year, month, day = parts
    return f"{month}{day}{year}"


def _city_line(address: dict) -> str:
    """"City or town, state or province, and country. Include ZIP or postal code"."""
    region = f"{address['state'] or address['province']} {address['zip'] or address['postal_code']}"
    return join_nonempty(address["city"], region.strip(), address["country"])


_REASON_LETTERS = ["a", "b", "c", "d", "e", "f", "g", "h"]


def compute_field_map(state: "ReturnStateObject") -> dict:
    ident = state.identity

    mail = mailing_address(ident)
    home = foreign_address(ident)

    # Every applicant here files a Form 1040-NR with the W-7: reason "f" for a
    # student, professor or researcher, "b" for anyone else. (Reason "a" is for
    # an ITIN needed to claim a treaty benefit without filing a return.)
    visa = state.residency.visa_type or state.residency.exempt_visa_type or ""
    reason_code = "f" if visa.startswith(("F", "J", "M", "Q")) else "b"
    is_renewal = bool((state.itin_eligibility or {}).get("is_renewal", False))
    reason_map = {f"reason_{letter}": letter == reason_code for letter in _REASON_LETTERS}

    # "Additional information for a and f: Enter treaty country and article number"
    benefit = max(
        state.treaty.applied_benefits, key=lambda b: b.get("exempt_amount", 0.0), default=None
    )
    claims_treaty = reason_code == "f" and benefit is not None
    treaty_country = country_name(benefit["country_iso2"]) if claims_treaty else ""
    treaty_article = benefit["article_id"] if claims_treaty else ""

    # Line 6e "Have you previously received an ITIN or an IRSN?" — this
    # engine only ever attaches Form W-7 when itin_eligibility.needs_w7 is
    # True, which is either a first-time application (is_renewal False) or
    # a renewal of an existing-but-expired ITIN (is_renewal True), so the
    # Yes/No answer maps 1:1 to is_renewal. When renewing, line 6f wants
    # the previously-issued ITIN split into its printed XXX-XX-XXXX comb
    # groups (real /MaxLen 3/2/4 on the vendored PDF) and the name it was
    # issued under — we use the filer's current legal name since no
    # separate "name ITIN was issued under" field exists in state (unlike
    # line 1b "name at birth if different", this line has no "if
    # different" qualifier, so the current name is a reasonable value
    # rather than a fabrication).
    prior_itin_digits = "".join(ch for ch in (ident.itin or "") if ch.isdigit())
    has_prior_itin = is_renewal and bool(prior_itin_digits)

    return {
        "reason_code": reason_code,  # kept for any consumer reading the raw letter
        **reason_map,
        "application_type_new": not is_renewal,
        "application_type_renewal": is_renewal,
        # Line 1a is three SEPARATE boxes (First / Middle / Last name) on
        # the real PDF, not one combined field — verified via widget
        # /Rect positions matching the "First name / Middle name / Last
        # name" column labels above them.
        "first_name": ident.first_name,
        "middle_initial": ident.middle_initial,
        "last_name": ident.last_name,
        # Line 1b "Name at birth if different" is intentionally left
        # unmapped: the real PDF instructs filers to leave it blank unless
        # the name at birth differs from line 1a, and state has no
        # dedicated birth-name field to detect that — re-asserting the
        # current name here would misrepresent "no change" as "here is
        # your birth name."
        "mailing_address_line1": f"{mail['line1']} {mail['line2']}".strip(),
        "mailing_city_state_zip": _city_line(mail),
        "foreign_address_line1": f"{home['line1']} {home['line2']}".strip(),
        "foreign_city_country": _city_line(home),
        "birth_date": _fmt_comb_date(ident.date_of_birth),
        "country_of_birth": country_name(ident.country_of_birth),
        "sex_male": ident.sex == "M",
        "sex_female": ident.sex == "F",
        "country_of_citizenship": country_name(ident.country_of_citizenship),
        # Line 6c: type of visa, number and expiration date in one box.
        "visa_type": join_nonempty(visa, ident.visa_number, date_mdy(ident.visa_expiration)),
        # Line 6d "Date of entry into the United States" — real 8-cell
        # comb field, same MMDDYYYY format as birth_date.
        "us_entry_date": _fmt_comb_date(state.residency.first_us_entry_date),
        "passport_number": ident.passport_number,
        "passport_country": country_name(ident.passport_country),
        "passport_expiration": _fmt_comb_date(ident.passport_expiration),
        # Line 6g — school or employer, its city and state, and the length of stay.
        "school_name": state.school.name,
        "school_city_state": ", ".join(p.strip() for p in state.school.address.split(",")[-2:]),
        "school_length_of_stay": state.school.length_of_stay,
        # Line 6d "Identification document(s) submitted" — this engine
        # only ever collects passport data (no driver's license/USCIS
        # document intake), so the Passport checkbox is checked exactly
        # when we actually have a passport number to show; the other
        # three checkboxes (driver's license/State ID, USCIS
        # documentation, Other) have no backing data and are left unset.
        "id_doc_passport": bool(ident.passport_number),
        "applicant_phone": ident.daytime_phone,
        "treaty_country": treaty_country,
        "treaty_article": treaty_article,
        "previously_received_itin_no": not is_renewal,
        "previously_received_itin_yes": is_renewal,
        "prior_itin_group1": prior_itin_digits[0:3] if has_prior_itin else "",
        "prior_itin_group2": prior_itin_digits[3:5] if has_prior_itin else "",
        "prior_itin_group3": prior_itin_digits[5:9] if has_prior_itin else "",
        "prior_itin_name_first": ident.first_name if has_prior_itin else "",
        "prior_itin_name_middle": ident.middle_initial if has_prior_itin else "",
        "prior_itin_name_last": ident.last_name if has_prior_itin else "",
    }
