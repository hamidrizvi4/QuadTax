"""Form IT-203 — NY Nonresident / Part-Year Resident Income Tax Return.

Maps the finalized :class:`ReturnStateObject` to the real AcroForm field
names on the vendored NY DTF IT-203 (2025) PDF (verified via a position-
correlated field/text dump of the actual template, not assumed from a
generic 1040-style layout).

Column semantics on the IT-203 income-reconciliation lines (1-31): the
"Federal amount" column is the figure that appears on the attached
federal return; the "New York State amount" column is the NY-source
portion for a nonresident/part-year filer (NY instructs nonresidents to
fill in the NY column for lines that show NY-source income — see IT-203-I).
Only the lines this engine's filers can have are filled:

    Line 1   Wages — equals 1040-NR line 1a (treaty-exempt pay already excluded).
    Line 16  Other income — taxable scholarship, equals 1040-NR line 8. Passive
             (Schedule NEC) income is not in federal AGI, so it is not here.
    Line 19  Federal AGI — equals 1040-NR line 11a.
    Line 22  Blank: NY has no modification adding treaty-exempt income back.
    Lines 38-46  tax on the full-year base, minus the household credit (39),
             times the income percentage (45), rounded to 4 decimals.

A nonresident prints ``NR`` for county and school district and gives the
permanent home outside New York (IT-203-I).

Fields with no backing intake data (Yonkers-living-quarters months, part-year
NYS move date/residency detail, dependents chart, paid
preparer section, MCTMT net-earnings base and tax (lines 52b-52f), spouse's
occupation/date-of-birth, "other penalties and interest" (line 72),
foreign-account-for-refund/EFW checkbox) are deliberately left unmapped
rather than guessed. Signature/date fields (taxpayer's own signing date)
are also deliberately left blank even though a "today's date" value could
be computed — the signature date must reflect when the filer actually
signs, which is unknowable at PDF-assembly time, and
``FormPopulator._inject_pdf_data`` flattens (locks) every field on write,
so a wrong pre-filled date could never be corrected by the filer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.assembly.forms._common import (
    apartment,
    foreign_address,
    full_name,
    mailing_address,
    yes_no,
)
from src.assembly.forms._common import join_nonempty
from src.assembly.forms._common import money as _fmt_money

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


def _fmt_money_always(value) -> str:
    """Like _fmt_money but never collapses $0 to blank (for "do not leave
    blank" lines, e.g. IT-203 line 56 sales/use tax)."""
    try:
        rounded = round(float(value or 0))
    except (TypeError, ValueError):
        rounded = 0
    return str(rounded)


def _fmt_mmddyyyy(iso_date) -> str:
    if not iso_date:
        return ""
    try:
        y, m, d = str(iso_date).split("-")
        return f"{m}{d}{y}"
    except ValueError:
        return ""


def _split_phone(phone) -> tuple[str, str]:
    """Split a free-text daytime phone number into (area code, remainder).

    IT-203's signature block (unlike the federal 1040-NR's single phone
    field) has two separate boxes: a 3-digit area-code box and a
    remaining-digits box. ``Identity.daytime_phone`` is free text with no
    guaranteed format, so this only splits when it unambiguously parses as
    a 10-digit US number; anything else (missing, international, malformed)
    is left as two blanks rather than guessing where the area code ends.
    """
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) == 10:
        return digits[:3], digits[3:]
    return "", ""


def compute_field_map(state: "ReturnStateObject") -> dict:
    ident = state.identity
    ny = state.ny
    extras = state.extras
    tax = state.tax
    sch_a = state.sch_a or {}
    # NY itemized deductions exclude state and local income taxes (Form
    # IT-203-D); l9 already chose the larger deduction.
    itemized = ny.ny_deduction_type == "itemized"
    deduction = float(ny.ny_standard_deduction)

    wages, scholarship = tax.line_1a_compensation, tax.line_8_scholarship
    is_nonresident = ny.residency_status == "nonresident"
    # Domicile: the filer's home country unless they moved to NY for good.
    has_foreign_home = is_nonresident and bool(ident.foreign_address_line1)
    mail = mailing_address(ident)
    home = foreign_address(ident) if has_foreign_home else mail
    foreign_account_yes, foreign_account_no = yes_no(
        state.declarations.foreign_financial_account
    )

    yonkers_home = ny.abode_months_in_year > 0 and ident.us_city.strip().lower() == "yonkers"
    yonkers_job = "yonkers" in state.income.employer_address.lower()

    refund_due = max(0.0, -float(ny.ny_refund_or_owed))
    amount_owed = max(0.0, float(ny.ny_refund_or_owed))

    # NB: the MFS export state contains a mis-encoded apostrophe baked into
    # the real vendored PDF's AcroForm (the byte sequence for "'s" was
    # mangled into a single CJK codepoint, U+6060, during the vendor's PDF
    # authoring — verified byte-for-byte against the real widget's /AP/N
    # export state, which reads literally "...enter spouse恠 social
    # security number above)" with NO separate "s" after the mangled
    # character). This must match byte-for-byte or pypdf's checkbox
    # pass-through in _format_for_acro won't match any of the field's real
    # export states and the MFS box will silently render unchecked. Use the
    # escape (not a literal character) so this doesn't silently rot on
    # re-save/re-encode.
    filing_status_state = {
        "single": "/1 Single",
        "mfs": "/3 Married Filing Seperate Return (enter spouse恠 social security number above)",
        "qss": "/Qualifying widow(er) with dependent child",
    }.get(ident.filing_status, "/1 Single")

    field_map = {
        # Header — identity
        "your_first_name": f"{ident.first_name} {ident.middle_initial}".strip(),
        "your_last_name": ident.last_name,
        "your_dob": _fmt_mmddyyyy(ident.date_of_birth),
        "your_ssn": ident.primary_tin,
        # The form has no province box: IT-203-I wants it next to the city.
        "mailing_address": mail["line1"],
        "apartment_number_1": apartment(mail["line2"]),
        "city_1": join_nonempty(mail["city"], mail["province"]),
        "state_1": mail["state"],
        "zip_1": mail["zip"] or mail["postal_code"],
        "country_1": mail["country"],
        "county_of_residence": "NR" if is_nonresident else "",
        "school_district_name": "NR" if is_nonresident else "",
        "permanent_home_address": home["line1"],
        "apartment_number_2": apartment(home["line2"]),
        "city_2": join_nonempty(home["city"], home["province"]),
        "state_2": home["state"],
        "zip_2": home["zip"] or home["postal_code"],
        "country_2": home["country"],
        "filing_status": filing_status_state,
        # Item B — did you itemize on the FEDERAL return?
        "item_b_itemized": "/yes" if float(sch_a.get("total", 0.0)) > 0 else "/no",
        "item_d1_foreign_account": (
            "/yes" if foreign_account_yes else "/no" if foreign_account_no else ""
        ),
        "name_on_page_3": full_name(ident),
        # Item C — can be claimed as a dependent on another's federal return
        "item_c_dependent": "/yes" if extras.can_be_claimed_as_dependent else "/no",
        # Item H — maintained living quarters in NYS during 2025. NB: the
        # real AcroForm field is internally named "In NYC" (a vendor
        # misnomer baked into the PDF) but the printed label right next to
        # it reads "Did you or your spouse maintain living quarters in NYS
        # in 2025?" — verified via position-correlated text extraction, not
        # the field's own (misleading) name.
        # Item D2 (1)/(4) — a home, or else a job, in Yonkers.
        "item_d2_yonkers_home": "/yes" if yonkers_home else "/no",
        "item_d2_yonkers_work": "" if yonkers_home else "/yes" if yonkers_job else "/no",
        "item_h_living_quarters": "/yes" if ny.abode_months_in_year > 0 else "/no",
        # QuadTax is never the third-party designee, as on Form 1040-NR.
        "third_party_designee": "/no",
        "signature_occupation": ident.occupation,
        # Signature-block contact info (page 4). IT-203 splits the phone
        # number into a separate area-code box, unlike the federal 1040-NR's
        # single field — see _split_phone.
        "signature_phone_area_code": _split_phone(ident.daytime_phone)[0],
        "signature_phone_number": _split_phone(ident.daytime_phone)[1],
        "signature_email": ident.email,
        # Income (federal column / NY column) — see module docstring.
        "line_1_federal": _fmt_money(wages),
        "line_1_ny": _fmt_money(ny.ny_source_wages),
        "line_16_identify": "Scholarship 1042-S" if scholarship else "",
        "line_16_federal": _fmt_money(scholarship),
        "line_16_ny": _fmt_money(ny.ny_source_1042s_gross),
        "line_17_federal": _fmt_money(ny.ny_agi),
        "line_17_ny": _fmt_money(ny.ny_source_income),
        "line_19_federal": _fmt_money(ny.ny_agi),
        "line_19_ny": _fmt_money(ny.ny_source_income),
        "line_23_federal": _fmt_money(ny.ny_agi),
        "line_23_ny": _fmt_money(ny.ny_source_income),
        "line_31_federal": _fmt_money(ny.ny_agi),
        "line_31_ny": _fmt_money(ny.ny_source_income),
        "line_32_federal": _fmt_money(ny.ny_agi),
        "deduction_type": "/Itemized" if itemized else "/Standard",
        "line_33_dollars": _fmt_money(deduction),
        "line_34_dollars": _fmt_money(max(0.0, ny.ny_agi - deduction)),
        # Line 35 — dependent exemptions ($1,000 each): no dependents tracked.
        "line_36_dollars": _fmt_money(ny.ny_taxable_income),
        "line_37_dollars": _fmt_money(ny.ny_taxable_income),
        "line_38_dollars": _fmt_money(ny.ny_tax_resident_basis),
        "line_39_dollars": _fmt_money(ny.ny_household_credit),
        "line_40_dollars": _fmt_money(ny.ny_base_tax),
        "line_42_dollars": _fmt_money(ny.ny_base_tax),
        "line_44_dollars": _fmt_money(ny.ny_base_tax),
        # The small box in front of line 45 stays empty: IT-203-I asks for the
        # decimal on line 45 itself and says not to convert it to a percentage.
        "line_45_dollars": f"{float(ny.ny_income_percentage):.4f}",
        "line_45_nys_dollars": _fmt_money(ny.ny_source_income),
        "line_45_federal_dollars": _fmt_money(ny.ny_agi),
        "line_46_dollars": _fmt_money(ny.ny_tax_apportioned),
        "line_48_dollars": _fmt_money(ny.ny_tax_apportioned),
        "line_50_dollars": _fmt_money(ny.ny_tax_apportioned),
        "line_51_dollars": _fmt_money(ny.nyc_tax),
        "line_52a_dollars": _fmt_money(ny.nyc_tax),
        "line_54_dollars": _fmt_money(ny.yonkers_tax),
        "line_55_dollars": _fmt_money(ny.nyc_tax + ny.yonkers_tax),
        # Line 56 — sales/use tax; form explicitly says "Do not leave blank."
        "line_56_dollars": _fmt_money_always(0),
        "line_58_dollars": _fmt_money(ny.total_ny_state_local),
        "line_59_dollars": _fmt_money(ny.total_ny_state_local),
        "line_62_dollars": _fmt_money(ny.ny_withholding),
        "line_63_dollars": _fmt_money(ny.nyc_withholding),
        "line_66_dollars": _fmt_money(ny.ny_withholding + ny.nyc_withholding),
        "line_67_dollars": _fmt_money(refund_due),
        "line_68_dollars": _fmt_money(refund_due),
        # Line 68a (amount of line 68 deposited into a NYS 529 account) is
        # unmodeled/always $0 — no 529-deposit intake exists — so line 68b
        # ("Total refund after NYS 529 account deposit", i.e. 68 - 68a)
        # algebraically collapses to line 68 unchanged. This is a real,
        # derived value (not a fabrication): previously omitted entirely,
        # leaving the final refund total blank on the printed form even
        # though line 68 right above it was filled.
        "line_68b_dollars": _fmt_money(refund_due),
        "line_70_dollars": _fmt_money(amount_owed),
        "_residency_reason": ny.residency_reason,
    }

    # Refund method — mark a choice whenever a refund is actually due; leave
    # both radio states off when there's no refund (a balance-due filer
    # picks a payment method via lines 70/73/74 instead, which this engine
    # also doesn't model — see _note).
    if refund_due > 0:
        if tax.direct_deposit:
            field_map["refund_method"] = "/direct deposit"
            field_map["account_type"] = (
                "/Personal savings" if tax.account_type == "savings" else "/Personal checking"
            )
            field_map["routing_number"] = tax.routing_number
            field_map["account_number"] = tax.account_number
        else:
            # The real export state for "paper check" is confusingly named
            # "/debit card" in the vendored PDF's own AcroForm (verified via
            # the raw widget /AP/N dump — there is no "debit card" text
            # printed anywhere on the form itself; this is a vendor
            # artifact, not a typo introduced here). Explicitly marking it
            # — rather than leaving both refund-method boxes blank, as a
            # prior version of this module did — avoids an ambiguous
            # printed return whenever a refund is due but no bank details
            # were captured.
            field_map["refund_method"] = "/debit card"

    # Spouse fields — IT-203 (unlike the federal 1040-NR) has real spouse
    # identification lines; wire them for MFS/QSS filers who provided them.
    if ident.filing_status == "mfs":
        field_map["spouse_first_name"] = ident.spouse_first_name
        field_map["spouse_last_name"] = ident.spouse_last_name
        field_map["spouse_ssn"] = ident.spouse_ssn_or_itin

    return field_map
