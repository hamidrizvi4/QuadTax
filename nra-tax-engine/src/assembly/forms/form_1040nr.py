"""Form 1040-NR (US Nonresident Alien Income Tax Return).

Maps the finalized :class:`ReturnStateObject` to the AcroForm field names
on the vendored TY2025 Form 1040-NR (``assets/templates/2025/f1040nr.pdf``).

Field-name / line-number map below was verified against the real vendored
PDF's own widget annotations (fully-qualified AcroForm field names + each
checkbox's real ``/AP /N`` export states, walked from the raw ``/Annots``
array — NOT ``reader.get_fields()``'s ``/_States_``, which is unreliable
for multi-kid radio groups) AND its embedded XFA ``<template>`` packet's
accessibility ``<speak>`` text, which gives the IRS's own authoritative
line label for every field. Do NOT trust line-number assumptions from
older 1040-NR revisions or from field-name text alone (e.g. ``f2_10``
looks unrelated to line 23a but is real line 17) — re-verify against the
current year's own AcroForm/XFA structure if the IRS reflows the form.

Every dollar amount comes from ``state.tax``, where L6 already rounded it to
whole dollars, so the printed lines add up exactly: 1a = 1z, 1z + 8 = 9 = 11a,
11b - 14 = 15. FDAP income never appears on lines 1-15; only its tax does, on
line 23a from Schedule NEC.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.assembly.forms._common import mailing_address
from src.assembly.forms._common import money as _fmt_money
from src.functions.tax_math import round_dollar

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


def compute_field_map(state: "ReturnStateObject") -> dict:
    ident = state.identity
    tax = state.tax

    agi = float(tax.agi)
    deduction_amount = float(tax.deduction_amount)
    eci_tax = float(tax.eci_tax_liability)
    fdap_tax = float(tax.fdap_tax_liability)

    amt_owed = float((state.amt or {}).get("amt_owed", 0.0))

    # Withholding sources by line.
    wh = state.withholding_report or {}
    # Rounded per line, so that 25d is the sum of what is printed.
    w2_withholding = float(round_dollar(wh.get("federal_w2", 0.0)))
    withholding_1099 = float(round_dollar(wh.get("federal_1099", 0.0)))
    withholding_1042s = float(wh.get("federal_1042s_ch3", 0.0)) + float(
        wh.get("federal_1042s_ch4", 0.0)
    )

    # Line 18 = "Add lines 16 and 17." Lines 19-21 (child tax credit /
    # Schedule 3 credits) have no state backing in this engine (no credits
    # layer implemented) so they are correctly 0/blank, which makes line 22
    # ("Subtract line 21 from line 18") collapse to line 18 unchanged.
    line_18_tax_and_amt = eci_tax + amt_owed
    line_22_after_credits = line_18_tax_and_amt

    # Line 23d = "Add lines 23a through 23c." 23b (self-employment/other
    # Schedule 2 Part II taxes) and 23c (transportation tax) have no state
    # backing anywhere in this engine — genuinely $0, not a lazy stub — so
    # the subtotal collapses to line 23a (the Schedule NEC/FDAP tax).
    line_23d_subtotal = fdap_tax

    # Line 25d = "Add lines 25a through 25c." 25c ("Other forms") has no
    # state backing, so the subtotal is just W-2 + 1099 withholding.
    line_25d_subtotal = w2_withholding + withholding_1099

    # Total tax (line 24) = regular ECI tax + AMT (line 22) + FDAP/Sch NEC
    # tax + other taxes (0) + transportation (0) (line 23d) — algebraically
    # the same total tax.total_tax_liability (eci_tax + fdap_tax) + AMT the
    # old code already produced, just now actually reconcilable line-by-line
    # against the intermediate lines above instead of appearing as an
    # unexplained lump sum with lines 18/22/23a/23d all blank.
    total_tax = float(tax.total_tax_liability) + amt_owed

    address = mailing_address(ident)

    mapping: dict[str, object] = {
        # Header — identity
        "tax_year": state.tax_year,
        "first_name_mi": f"{ident.first_name} {ident.middle_initial}".strip(),
        "last_name": ident.last_name,
        "identifying_number": ident.primary_tin,
        "us_address_line1": address["line1"],
        "us_address_line2": address["line2"],
        "us_city": address["city"],
        "us_state": address["state"],
        "us_zip": address["zip"],
        "foreign_country_name": address["country"],
        "foreign_province_state": address["province"],
        "foreign_postal_code": address["postal_code"],
        # Filing Status (real form has 5 boxes: Single / Married filing
        # separately (MFS) / Qualifying surviving spouse (QSS) / Estate /
        # Trust — verified via the vendored PDF's XFA accessibility text.
        # ReturnStateObject only models the first three (individual-filer
        # statuses valid for an NRA); Estate/Trust have no state field and
        # are intentionally left unmapped).
        "filing_status_single": True if ident.filing_status == "single" else False,
        "filing_status_mfs": True if ident.filing_status == "mfs" else False,
        "filing_status_qss": True if ident.filing_status == "qss" else False,
        # Digital Assets question (top of page 1) — from the intake extras step.
        "digital_assets_yes": state.extras.had_digital_assets,
        "digital_assets_no": not state.extras.had_digital_assets,
        # Line 1a — compensation (W-2 plus 1042-S pay), without the part a treaty
        # exempts: that goes on line 1k and is not subtracted again. Lines
        # 1b-1h do not apply to our filers, so 1z equals 1a.
        "line_1a_wages": _fmt_money(tax.line_1a_compensation),
        "line_1k_treaty_exempt": _fmt_money(tax.line_1k_treaty_exempt),
        "line_1z_total_wages_net": _fmt_money(tax.line_1a_compensation),
        # Line 8 — F/J/M/Q taxable scholarship, via Schedule 1 line 8r.
        "line_8_additional_income": _fmt_money(tax.line_8_scholarship),
        "line_9_total_income": _fmt_money(agi),
        "line_11_agi": _fmt_money(agi),
        # Line 11b — page 2 repeats line 11a's AGI verbatim ("Amount from
        # line 11a"). Previously unmapped entirely, leaving page 2's own
        # taxable-income derivation (11b − 14 = 15) visibly blank on the
        # printed form even though line 15 itself was filled.
        "line_11b_agi": _fmt_money(agi),
        # Line 12 — deduction (itemized OR India standard; from L6).
        "line_12_deduction": _fmt_money(deduction_amount),
        # Line 14 — "Add lines 12 through 13c." 13a (QBI)/13b (estates &
        # trusts)/13c (Schedule 1-A) have no state backing, so the subtotal
        # collapses to line 12. Previously unmapped, leaving line 15's own
        # "subtract line 14 from line 11b" derivation unexplained on the PDF.
        "line_14_deductions_subtotal": _fmt_money(deduction_amount),
        # Line 15 — taxable income (from L6: AGI − line-12 deduction).
        "line_15_taxable_income": _fmt_money(tax.taxable_income),
        # Line 16 — tax on ECI (graduated brackets, from L6).
        "line_16_tax": _fmt_money(eci_tax),
        # Line 17 — "Amount from Schedule 2 (Form 1040), line 3" = AMT +
        # excess advance premium tax credit repayment (the latter unmodeled
        # here). NOTE: this is real Line 17, NOT line 23a — line 23a is a
        # completely different amount (Schedule NEC/FDAP tax; see below).
        # The old code named this key "line_23a_amt" despite already
        # targeting the correct field (f2_10 = line 17) in the JSON remap —
        # renamed for accuracy so a future edit doesn't collide it with the
        # real line 23a now populated below.
        "line_17_sch2_amt": _fmt_money(amt_owed),
        # Line 18 — "Add lines 16 and 17." Previously unmapped.
        "line_18_tax_and_amt": _fmt_money(line_18_tax_and_amt),
        # Line 22 — "Subtract line 21 from line 18" (lines 19-21 credits
        # are unmodeled/0). Previously unmapped.
        "line_22_tax_after_credits": _fmt_money(line_22_after_credits),
        # Line 23a — "Tax on income not effectively connected... from
        # Schedule NEC (Form 1040-NR), line 15" = the FDAP flat-rate tax.
        # Previously never mapped to any field at all (a real, nonzero
        # dollar figure — already shown correctly on Schedule NEC — was
        # invisible on the 1040-NR itself for any filer with FDAP income).
        "line_23a_fdap_tax": _fmt_money(fdap_tax),
        # Line 23b — "Other taxes, including self-employment tax, from
        # Schedule 2 (Form 1040), line 21." This engine has no
        # self-employment-tax or Schedule 2 Part II computation anywhere —
        # genuinely $0 for every filer this engine supports, not a stub.
        "line_23b_other_taxes": _fmt_money(0.0),
        # Line 23d — "Add lines 23a through 23c." Previously unmapped.
        "line_23d_addl_tax_subtotal": _fmt_money(line_23d_subtotal),
        # Line 24 — total tax (ECI + AMT + FDAP/Sch NEC + other taxes).
        "line_24_total_tax": _fmt_money(total_tax),
        # Line 25a — federal withholding from W-2 box 2.
        "line_25a_w2_withholding": _fmt_money(w2_withholding),
        # Line 25b — federal withholding from 1099 forms. (Renamed from
        # "line_25c_1099_withholding" — the JSON remap already correctly
        # targeted the real line 25b field; only the Python key's own name
        # was off by a letter from the real form.)
        "line_25b_1099_withholding": _fmt_money(withholding_1099),
        # Line 25d — "Add lines 25a through 25c." Previously unmapped.
        "line_25d_subtotal": _fmt_money(line_25d_subtotal),
        # Line 25g — federal withholding from 1042-S box 7a (Ch 3 + Ch 4).
        # (Renamed from "line_25b_1042s_withholding" — same off-by-letter
        # naming issue as line 25b above; the JSON target was already
        # correct.)
        "line_25g_1042s_withholding": _fmt_money(withholding_1042s),
        # Line 26 — estimated tax payments.
        "line_26_estimated_payments": _fmt_money(wh.get("federal_estimated_payments", 0.0)),
        # Line 33 — total payments. (Renamed from "line_32_total_payments" —
        # real line 32 is "total other payments and refundable credits"
        # (ACTC/1040-C/adoption credit/Schedule 3), which this engine
        # doesn't model and is correctly left blank; this value is what the
        # real form calls line 33.)
        "line_33_total_payments": _fmt_money(tax.total_withholding_credits),
        # Line 34 — amount overpaid. (Renamed from "line_33_refund" — real
        # line 33 is total payments, above; "amount you overpaid" is line 34.)
        "line_34_overpaid": _fmt_money(
            max(0.0, -float(tax.refund_or_owed))
        ),
        # Line 35a — amount of the overpayment refunded to the filer (by
        # check or direct deposit — not conditioned on direct_deposit; that
        # flag only controls whether 35b/c/d below get filled).
        "line_35a_direct_deposit_refund": _fmt_money(max(0.0, -float(tax.refund_or_owed))),
        # Line 35b/c/d — direct deposit routing/account details, only when
        # the filer actually requested direct deposit.
        "line_35b_routing_number": tax.routing_number if tax.direct_deposit else "",
        "line_35c_account_type_checking": bool(
            tax.direct_deposit and tax.account_type == "checking"
        ),
        "line_35c_account_type_savings": bool(
            tax.direct_deposit and tax.account_type == "savings"
        ),
        "line_35d_account_number": tax.account_number if tax.direct_deposit else "",
        # Line 37 — amount you owe.
        "line_37_owed": _fmt_money(max(0.0, float(tax.refund_or_owed))),
        # Line 38 (estimated tax penalty) stays blank: the IRS figures it and bills
        # the filer (Form 2210, page 1).
        # Third-party designee: QuadTax is never one.
        "third_party_designee_yes": False,
        "third_party_designee_no": True,
        # Signature block
        "signature_occupation": ident.occupation,
        "signature_daytime_phone": ident.daytime_phone,
        "signature_email": ident.email,
    }
    return mapping
