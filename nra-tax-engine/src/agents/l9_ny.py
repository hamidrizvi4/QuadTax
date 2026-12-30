"""L9 NY Agent — Drives the New York state pipeline.

Deterministic orchestrator that reads NY-specific MCQ answers from intake,
classifies NY residency, allocates NY-source income, computes NY/NYC/Yonkers
tax liability, and writes the results to :class:`NYTaxState`.

No LLM calls in this layer — every decision is deterministic and cited.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Tuple

from src.agents.l6_tax_calc import treaty_exemptions
from src.functions import ny_residency, ny_source_allocator
from src.functions.ny_tax_math import NYTaxCalculator
from src.functions.tax_math import round_dollar

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


def _from_new_york(state: "ReturnStateObject") -> Tuple[float, float]:
    """The New York part of 1040-NR lines 1a (pay) and 8 (scholarship), in whole dollars.

    A treaty exemption counts first against pay on a Form 1042-S, because that is where
    a school reports exempt pay, and what is left against all W-2 wages alike.
    """
    income = state.income
    exempt_pay, exempt_scholarship = treaty_exemptions(state)

    def taxed(ny_part: float, total: float, exempt: float) -> float:
        return ny_part * (1 - min(exempt, total) / total) if total > 0 else 0.0

    pay = taxed(income.ny_pay_1042s, income.pay_1042s_total, exempt_pay) + taxed(
        income.ny_w2_wages,
        income.total_w2_wages,
        max(0.0, exempt_pay - income.pay_1042s_total),
    )
    scholarship = taxed(income.ny_scholarship, income.scholarship_eci_total, exempt_scholarship)
    return float(round_dollar(pay)), float(round_dollar(scholarship))


def _no_return_needed(state: "ReturnStateObject", standard_deduction: float) -> str:
    """Why this nonresident need not file Form IT-203, or "" when they must.

    IT-203-I, "Who must file": a nonresident files with New York income AND federal AGI
    above the New York standard deduction, or to get New York tax back.
    """
    ny = state.ny
    if ny.ny_withholding + ny.nyc_withholding > 0:
        return ""
    if ny.ny_source_income <= 0:
        reason = "none of your taxable income came from New York"
    elif state.tax.agi <= standard_deduction:
        reason = f"your income is not above ${standard_deduction:,.0f}"
    else:
        return ""
    return (
        f"You do not need a New York return: {reason}, and no New York tax was withheld "
        "from you that you could get back."
    )


class NYAgent:
    """Drives the NY pipeline using the deterministic ny_* modules."""

    def process_ny(
        self,
        current_state: "ReturnStateObject",
        ny_intake: Dict[str, Any] | None = None,
    ) -> "ReturnStateObject":
        """Compute NY residency, allocation, and tax. Mutates ``current_state.ny``.

        Args:
            current_state: Federal pipeline output (L1-L8 complete).
            ny_intake: NY-specific MCQ dict with keys:
                ``days_in_ny`` (int), ``has_permanent_abode_in_ny`` (bool),
                ``abode_months_in_year`` (int), ``is_student_dorm`` (bool),
                ``domiciled_in_ny`` (bool), ``moved_into_ny_mid_year`` (bool),
                ``moved_out_of_ny_mid_year`` (bool), ``nyc_address`` (bool),
                ``yonkers_address`` (bool), ``ny_work_days`` (int),
                ``total_work_days`` (int), ``employer_in_ny`` (bool),
                ``institution_1042s_in_ny`` (bool).
                Missing keys default to safe values for a typical F-1 student
                at a NY-located university living in dorm housing.
        """
        intake = ny_intake or {}

        # --- Step 1: NY residency classification --------------------------
        residency = ny_residency.evaluate(
            days_in_ny=intake.get("days_in_ny", 0),
            has_permanent_abode_in_ny=intake.get("has_permanent_abode_in_ny", False),
            abode_months_in_year=intake.get("abode_months_in_year", 0),
            is_student_dorm=intake.get("is_student_dorm", True),
            domiciled_in_ny=intake.get("domiciled_in_ny", False),
            moved_into_ny_mid_year=intake.get("moved_into_ny_mid_year", False),
            moved_out_of_ny_mid_year=intake.get("moved_out_of_ny_mid_year", False),
            nyc_address=intake.get("nyc_address", False),
            yonkers_address=intake.get("yonkers_address", False),
            is_undergraduate=current_state.school.is_undergraduate,
        )

        # --- Step 2: NY-source allocation (for nonresidents) --------------
        ny_pay, ny_scholarship = _from_new_york(current_state)
        allocation = ny_source_allocator.allocate(
            total_w2_wages=current_state.tax.line_1a_compensation,
            ny_work_days=intake.get("ny_work_days", 0),
            total_work_days=intake.get("total_work_days", 0),
            employer_in_ny=intake.get("employer_in_ny", True),
            total_1042s_gross=current_state.tax.line_8_scholarship,
            institution_1042s_in_ny=intake.get("institution_1042s_in_ny", True),
            ny_pay=ny_pay,
            ny_scholarship=ny_scholarship,
        )

        # --- Step 3: NY tax math ------------------------------------------
        ny_source_income = allocation.ny_source_wages + allocation.ny_source_1042s_gross

        # NY lets a filer itemize only after itemizing federally, and strips the
        # state/local income tax back out (Form IT-203-D line 9).
        sch_a = current_state.sch_a or {}
        ny_itemized = float(sch_a.get("total", 0.0)) - float(
            sch_a.get("state_local_income_tax", 0.0)
        )

        ny_calc = NYTaxCalculator(tax_year=current_state.tax_year)
        ny_result = ny_calc.compute(
            federal_agi=current_state.tax.agi,
            ny_source_income=ny_source_income,
            ny_residency_status=residency.status,
            filing_status=current_state.identity.filing_status,
            itemized_deduction=ny_itemized,
            can_be_claimed_as_dependent=current_state.extras.can_be_claimed_as_dependent,
            nyc_resident=residency.nyc_resident,
            yonkers_resident=residency.yonkers_resident,
        )

        # --- Step 4: State mutation ---------------------------------------
        ny_state = current_state.ny
        ny_state.residency_status = residency.status  # type: ignore[assignment]
        ny_state.residency_reason = residency.reason
        ny_state.days_in_ny = residency.days_in_ny
        ny_state.nyc_resident = residency.nyc_resident
        ny_state.yonkers_resident = residency.yonkers_resident
        # Raw intake counts already drive the allocation math above but were
        # never written back to state, so IT-203-B (which needs to *display*
        # these same figures) had nothing to read.
        ny_state.ny_work_days = intake.get("ny_work_days", 0)
        ny_state.total_work_days = intake.get("total_work_days", 0)
        ny_state.abode_months_in_year = intake.get("abode_months_in_year", 0)
        # Same class of bug as above: employer_in_ny drives the allocate()
        # apportionment branch above but was never written back, so
        # IT-203-B line 1n had no way to reproduce allocate()'s exact
        # formula for a non-NY employer (it would silently fall back to
        # the day-ratio branch even when allocate() zeroed out NY-source
        # wages because the employer isn't NY-based).
        ny_state.employer_in_ny = intake.get("employer_in_ny", True)

        ny_state.ny_source_wages = allocation.ny_source_wages
        ny_state.ny_source_1042s_gross = allocation.ny_source_1042s_gross
        ny_state.ny_source_income = ny_source_income
        ny_state.ny_income_percentage = float(ny_result.ny_income_percentage)

        ny_state.ny_agi = float(ny_result.ny_agi)
        ny_state.ny_standard_deduction = float(ny_result.ny_standard_deduction)
        ny_state.ny_taxable_income = float(ny_result.ny_taxable_income)
        ny_state.ny_tax_resident_basis = float(ny_result.ny_tax_resident_basis)
        ny_state.ny_deduction_type = ny_result.ny_deduction_type  # type: ignore[assignment]
        ny_state.ny_household_credit = float(ny_result.ny_household_credit)
        ny_state.ny_base_tax = float(ny_result.ny_base_tax)
        ny_state.ny_tax_apportioned = float(ny_result.ny_tax_apportioned)
        ny_state.nyc_tax = float(ny_result.nyc_tax)
        ny_state.yonkers_tax = float(ny_result.yonkers_tax)
        ny_state.total_ny_state_local = float(ny_result.total_ny_state_local)

        report = current_state.withholding_report or {}
        ny_state.ny_withholding = float(round_dollar(report.get("ny_income_tax_w2", report.get("state_income_tax_w2", 0.0))))
        ny_state.nyc_withholding = float(round_dollar(report.get("local_income_tax_w2", 0.0)))
        ny_state.ny_refund_or_owed = (
            ny_state.total_ny_state_local
            - ny_state.ny_withholding
            - ny_state.nyc_withholding
        )

        # --- Step 5: Forms required --------------------------------------
        not_needed = residency.status == "nonresident" and _no_return_needed(
            current_state,
            float(
                ny_calc.standard_deduction_for(
                    current_state.identity.filing_status,
                    current_state.extras.can_be_claimed_as_dependent,
                )
            ),
        )
        if not_needed:
            current_state.notices.append(not_needed)
        elif residency.status in ("nonresident", "part_year"):
            # IT-203-B only has something to say about a NY home or split work days.
            needs_203b = ny_state.abode_months_in_year > 0 or ny_state.total_work_days > 0
            for form in ("IT-203", "IT-203-B") if needs_203b else ("IT-203",):
                if form not in current_state.forms_required:
                    current_state.forms_required.append(form)
        else:  # resident
            # IT-201 is not vendored. The federal return is unaffected, so tell
            # the filer clearly instead of blocking everything.
            current_state.notices.append(
                f"New York counts you as a resident for {current_state.tax_year}, because "
                + (
                    "it is your permanent home."
                    if intake.get("domiciled_in_ny")
                    else "you kept a home there for most of the year and spent more than "
                    "183 days in the state."
                )
                + " You must file Form IT-201, which QuadTax cannot fill in yet, so there is "
                "no New York return in your packet. Your federal return is not affected."
            )

        current_state.mark_layer_complete("L9")
        return current_state
