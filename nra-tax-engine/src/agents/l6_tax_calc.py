"""L6 Tax Calculation Agent — turns income, treaty and deduction state into tax.

This agent runs NO LLM calls. Every amount that lands on a Form 1040-NR line is
rounded to whole dollars HERE, once, so the printed lines always add up:

    line 1a  compensation − treaty-exempt compensation
    line 8   F/J/M/Q taxable scholarship − treaty-exempt scholarship (Sch. 1, 8r)
    line 11  AGI = 1a + 8                (FDAP is never in AGI)
    line 12  larger of Schedule A or, for India Art. 21(2), the standard deduction
    line 15  taxable income = 11 − 12
    line 16  Tax Table / rate schedule on line 15
    line 23a flat-rate tax on Schedule NEC income
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, NamedTuple, Tuple

from src.database.tax_year import load_year
from src.functions.sch_a_nra import choose_deduction, compute_sch_a_nra
from src.functions.tax_math import TaxCalculator, flat_tax, round_dollar

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


# Treaty categories that exempt compensation (line 1a) as opposed to scholarship.
COMPENSATION_TREATY_CATEGORIES = frozenset(
    {
        "student_personal_services",
        "teaching_research",
        "independent_personal_services",
        "dependent_personal_services",
        "apprentice_trainee",
        "foreign_source_remittance",
    }
)
SCHOLARSHIP_TREATY_CATEGORIES = frozenset({"scholarship_fellowship"})


def is_india_standard_deduction(benefit: dict) -> bool:
    """India Art. 21(2) grants a deduction (line 12), not an income exemption."""
    return benefit.get("country_iso2") == "IN" and benefit.get("article_id") == "21(2)"


def treaty_exemptions(state: "ReturnStateObject") -> Tuple[float, float]:
    """(exempt compensation, exempt scholarship) over all applied treaty articles."""
    compensation = scholarship = 0.0
    for benefit in state.treaty.applied_benefits:
        exempt = max(0.0, float(benefit.get("exempt_amount", 0.0) or 0.0))
        if is_india_standard_deduction(benefit):
            continue
        if benefit.get("category") in COMPENSATION_TREATY_CATEGORIES:
            compensation += exempt
        elif benefit.get("category") in SCHOLARSHIP_TREATY_CATEGORIES:
            scholarship += exempt
    return compensation, scholarship


class FlatColumn(NamedTuple):
    """One rate column of Schedule NEC: line 13 is ``amount``, line 14 is ``tax``."""

    rate: float
    kinds: List[str]
    amount: float
    tax: float


def flat_rate_columns(amounts: Dict[str, float], rates: Dict[str, float]) -> List[FlatColumn]:
    """Schedule NEC adds up, taxes and rounds each rate's column on its own."""
    columns = []
    for rate in sorted(set(rates.values())):
        kinds = [kind for kind in amounts if rates[kind] == rate]
        subtotal = sum(amounts[kind] for kind in kinds)
        columns.append(FlatColumn(rate, kinds, subtotal, flat_tax(subtotal, rate)))
    return columns


def _whole(value) -> float:
    return float(round_dollar(value))


class TaxCalculationAgent:
    """Deterministic orchestrator for tax computations."""

    def process_tax(self, current_state: "ReturnStateObject") -> "ReturnStateObject":
        """Apply deductions, execute tax math, and mutate ReturnStateObject."""
        income = current_state.income
        tax = current_state.tax

        # --- 1. Treaty exemptions, by the kind of income they cover --------
        exempt_compensation, exempt_scholarship = treaty_exemptions(current_state)
        india_standard_deduction = any(
            is_india_standard_deduction(b) and float(b.get("exempt_amount") or 0.0) > 0
            for b in current_state.treaty.applied_benefits
        )

        scholarship = float(income.scholarship_eci_total)
        compensation = max(0.0, float(income.eci_taxable_total) - scholarship)
        fdap = float(income.fdap_taxable_total)

        exempt_compensation = min(exempt_compensation, compensation)
        # A scholarship exemption applies to the §871(c) bucket first; only a
        # non-F/J/M/Q filer has scholarship sitting in the FDAP bucket.
        exempt_from_eci = min(exempt_scholarship, scholarship)
        exempt_from_fdap = min(exempt_scholarship - exempt_from_eci, fdap)

        # --- 2. Whole-dollar 1040-NR lines ---------------------------------
        line_1k = _whole(exempt_compensation + exempt_from_eci + exempt_from_fdap)
        line_1a = _whole(compensation - exempt_compensation)
        line_8 = _whole(scholarship - exempt_from_eci)
        by_type = dict(income.fdap_by_type)
        by_type["other"] = by_type.get("other", 0.0) + (fdap - sum(by_type.values()))
        by_type["other"] -= exempt_from_fdap
        net_by_type = {kind: _whole(amount) for kind, amount in by_type.items() if amount > 0}
        net_fdap = sum(net_by_type.values())
        agi = line_1a + line_8

        # --- 3. Line 12: itemized vs. India standard deduction -------------
        report = current_state.withholding_report or {}
        sch_a = compute_sch_a_nra(
            filing_status=current_state.identity.filing_status,
            state_income_tax_withheld=_whole(report.get("state_income_tax_w2", 0.0)),
            local_income_tax_withheld=_whole(report.get("local_income_tax_w2", 0.0)),
            # Schedule A: cash gifts count up to 60% of AGI.
            charitable_cash=min(
                _whole(current_state.extras.charitable_cash_gifts), _whole(agi * 0.6)
            ),
        )
        standard = 0.0
        if india_standard_deduction:
            amounts = load_year(current_state.tax_year).standard_deduction
            if current_state.extras.can_be_claimed_as_dependent:
                # IRC §63(c)(5): capped when someone else can claim the filer.
                standard = amounts.for_dependent(
                    "single", earned_income=line_1a, india_treaty=True
                )
            else:
                standard = amounts.for_status("single", india_treaty=True)

        deduction, deduction_type = choose_deduction(
            itemized_total=float(sch_a.total) if agi > 0 else 0.0,
            standard_deduction_available=standard,
        )
        if deduction <= 0:
            deduction_type = "none"
        # Schedule A is filed (and state.sch_a kept) only when actually used.
        current_state.sch_a = sch_a.to_dict_floats() if deduction_type == "itemized" else {}

        taxable_income = max(0.0, agi - deduction)

        # --- 4. Liability ---------------------------------------------------
        full_rate = load_year(current_state.tax_year).sch_nec.default_rate
        rates = {kind: full_rate for kind in net_by_type}
        if "dividends" in rates and current_state.treaty.dividend_rate:
            rates["dividends"] = current_state.treaty.dividend_rate
        eci_tax = TaxCalculator(
            tax_year=current_state.tax_year,
            filing_status=current_state.identity.filing_status,
        ).calculate_tax_liability(
            eci_taxable_income=taxable_income, fdap_taxable_income=0.0, fdap_rate=full_rate,
        )["eci_tax_liability"]
        fdap_tax = sum(column.tax for column in flat_rate_columns(net_by_type, rates))

        # --- 5. State mutation ---------------------------------------------
        tax.line_1a_compensation = line_1a
        tax.line_1k_treaty_exempt = line_1k
        tax.line_8_scholarship = line_8
        tax.net_fdap = net_fdap
        tax.net_fdap_by_type = net_by_type
        tax.fdap_rates = rates
        tax.agi = agi
        tax.deduction_amount = deduction
        tax.deduction_type = deduction_type
        tax.taxable_income = taxable_income
        tax.eci_tax_liability = eci_tax
        tax.fdap_tax_liability = fdap_tax
        tax.total_tax_liability = eci_tax + fdap_tax

        current_state.mark_layer_complete("L6")
        return current_state
