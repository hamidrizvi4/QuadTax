"""Schedule OI (1040-NR) — Other Information. ALWAYS required.

Captures the demographic information the IRS uses to validate residency,
treaty claims, prior-year filings, and elections. Most NRA tax software
gets this wrong by omitting Item L (treaty article table); QuadTax
populates it from :attr:`TreatyState.applied_benefits`.

Field-letter map (verified against the real vendored TY2025 AcroForm —
``assets/templates/2025/f1040nro.pdf`` — via its embedded XFA template's
accessibility ``<speak>`` text, which gives the authoritative line label
for every field; do NOT trust letter assumptions from older Schedule OI
revisions, they were reshuffled in the 2022+ redesign):

    Header — name / identifying number  (f1_1 / f1_2)
    A  — country of citizenship                          (f1_3)
    B  — country of tax residence                         (f1_4)
    C  — ever applied for a green card?           Yes/No  (c1_1[0]/[1])
    D1 — ever a U.S. citizen?                     Yes/No  (c1_2[0]/[1])
    D2 — ever a green card holder?                Yes/No  (c1_3[0]/[1])
    E  — visa type / immigration status on 12/31          (f1_5)
    F  — ever changed visa/immigration status?    Yes/No  (c1_4[0]/[1])
         if yes, date and nature of the change             (f1_6)
    G  — dates entered/left the US (up to 8 pairs)        (f1_7..f1_22)
         Canada/Mexico frequent-commuter exception          (c1_5[0]/[1])
    H  — days present: tax_year-2, tax_year-1, tax_year   (f1_23/f1_24/f1_25)
    I  — filed a US return in a prior year?       Yes/No  (c1_6[0]/[1])
         if yes, latest year + form number filed           (f1_26)
    J  — filing a return for a trust?             Yes/No  (c1_7[0]/[1])
         if yes, grantor-trust ownership/distribution Q     (c1_8[0]/[1])
    K  — total compensation >= $250,000?          Yes/No  (c1_9[0]/[1])
         if yes, alternative sourcing method used?          (c1_10[0]/[1])
    L1 — treaty table, up to 3 rows: country / article /
         months claimed in prior years / amount exempt      (f1_27..f1_38)
         (e) Total -> Form 1040-NR line 1k                  (f1_39)
    L2 — subject to tax in a foreign country on 1(d)?       (c1_11[0]/[1])
    L3 — claiming benefits under Competent Authority?       (c1_12[0]/[1])
    M1 — first year of a §871(d) real-property election      (c1_13)
    M2 — continuing (previous-year, unrevoked) §871(d)
         election                                            (c1_14)

Questions that need the filer's own answer (C, D1, D2, F, L2) come from
``state.declarations``; an unanswered one leaves both boxes empty. J and L3 are
"No" by construction — the engine prepares neither trust returns nor Competent
Authority claims — and K follows from the documents.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, List

from src.agents.l6_tax_calc import is_india_standard_deduction
from src.assembly.forms._common import date_mdy, full_name, money, yes_no
from src.database.countries import country_name
from src.functions.travel_days import stays_in_year

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject

_TRAVEL_ROWS = 8


def _travel_rows(state: "ReturnStateObject") -> List[dict]:
    """Item G. Per the instructions: someone already in the US on January 1 enters
    1/1 as the first date, and no departure date is given when still here on
    December 31."""
    year = state.tax_year
    rows = []
    for stay in stays_in_year(state.residency.travel, year)[:_TRAVEL_ROWS]:
        entry = max(stay["entry_date"], f"{year}-01-01")
        exit_ = stay.get("exit_date") or ""
        rows.append(
            {
                "entered": date_mdy(entry, 2),
                "departed": date_mdy(exit_, 2) if exit_ and exit_ < f"{year}-12-31" else "",
            }
        )
    return rows


def compute_field_map(state: "ReturnStateObject") -> dict:
    ident = state.identity
    residency = state.residency
    extras = state.extras
    declared = state.declarations

    # India Art. 21(2) is a deduction on 1040-NR line 12, not exempt income, so it
    # is not an item L row.
    benefits = [b for b in state.treaty.applied_benefits if not is_india_standard_deduction(b)]
    treaty_rows = [
        {
            "country": b.get("country_name", ""),
            "article": b.get("article_id", ""),
            "months_prior_years": _months_claimed_before(state),
            "amount_this_year": money(b.get("exempt_amount", 0.0)),
        }
        for b in benefits
    ]

    applied_yes, applied_no = yes_no(declared.applied_for_green_card)
    citizen_yes, citizen_no = yes_no(declared.ever_us_citizen)
    green_card_yes, green_card_no = yes_no(declared.ever_green_card_holder)
    changed_yes, changed_no = yes_no(declared.changed_visa_status)
    abroad_yes, abroad_no = yes_no(declared.treaty_income_taxed_abroad if benefits else None)
    filed_yes, filed_no = yes_no(extras.filed_previous_federal_return)
    compensation = state.income.eci_taxable_total - state.income.scholarship_eci_total
    high_pay_yes, high_pay_no = yes_no(compensation >= 250_000)

    return {
        "header_name": full_name(ident),
        "header_identifying_number": ident.primary_tin,
        "item_A_country_citizenship": country_name(ident.country_of_citizenship),
        "item_B_country_tax_residence": country_name(ident.country_of_tax_residence),
        "item_C_applied_green_card_yes": applied_yes,
        "item_C_applied_green_card_no": applied_no,
        "item_D1_us_citizen_yes": citizen_yes,
        "item_D1_us_citizen_no": citizen_no,
        "item_D2_green_card_yes": green_card_yes,
        "item_D2_green_card_no": green_card_no,
        "item_E_visa_type": residency.visa_type or residency.exempt_visa_type or "",
        "item_F_changed_visa_yes": changed_yes,
        "item_F_changed_visa_no": changed_no,
        "item_F_change_details": declared.visa_change_details if changed_yes else "",
        "item_G_travel_rows": _travel_rows(state),
        "item_H_days_year_minus_2": residency.days_present_year_minus_2,
        "item_H_days_year_minus_1": residency.days_present_year_minus_1,
        "item_H_days_current_year": residency.days_present_current_year,
        "item_I_filed_1040_prior_year_yes": filed_yes,
        "item_I_filed_1040_prior_year_no": filed_no,
        "item_I_prior_return_year_and_form": (
            f"{extras.previous_return_year} {extras.previous_return_type}".strip()
            if filed_yes and extras.previous_return_year
            else ""
        ),
        "item_J_trust_no": True,
        "item_K_compensation_250k_yes": high_pay_yes,
        "item_K_compensation_250k_no": high_pay_no,
        "item_L_treaty_rows": treaty_rows,
        # The form requires this total to equal 1040-NR line 1k; both read the
        # same state field.
        "item_L_total_exempt_amount": money(state.tax.line_1k_treaty_exempt),
        "item_L2_taxed_abroad_yes": abroad_yes,
        "item_L2_taxed_abroad_no": abroad_no,
        "item_L3_competent_authority_no": bool(benefits),
        # Only reachable with force_assembly: validate_post_l1 blocks this election.
        "item_M1_871d_election_first_year": state.elections.section_871d_election,
    }


def _months_claimed_before(state: "ReturnStateObject") -> str:
    """Column (c): blank unless known. A first-year filer has claimed zero months."""
    return "0" if state.residency.years_in_exempt_status <= 1 else (
        str(state.treaty.prior_months_claimed)
        if state.treaty.prior_months_claimed is not None
        else ""
    )
