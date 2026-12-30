# DETERMINISTIC ZONE: NO LLM CALLS ALLOWED IN THIS FILE.
"""NY state tax math — IT-203 graduated brackets, standard deduction, NYC, Yonkers.

NY starts from federal AGI. Treaty-exempt income is not in federal AGI and NY
has no modification adding it back, so it stays exempt. For nonresidents, the
tax is calculated as if the filer were a NY resident on the full income and
then prorated by the income percentage on IT-203 line 45.

Key NY rules:
    * NY standard deduction is available to nonresident filers (unlike
      federal NRA rules) — $8,000 single TY2025.
    * NY itemized deductions broadly track federal Schedule A but allow
      property tax and mortgage interest (we do not implement NY itemized
      in v1; defaults to standard deduction).
    * Household credit (line 39): single, not claimable as a dependent, federal
      AGI of $28,000 or less.
    * The printed NYS/NYC tax tables apply below $65,000 of taxable income.
    * NYC tax: only NYC residents; nonresidents owe $0 NYC tax.
    * Yonkers: residents pay 16.675% surcharge on NY state tax;
      nonresidents who earn in Yonkers pay 0.5% on earnings.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List

from src.database.tax_year import load_year
from src.functions.tax_math import round_dollar

ZERO = Decimal("0")


def _d(value) -> Decimal:
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _ny_tax_table_income(taxable_income: Decimal) -> Decimal:
    """Row midpoint of the printed NYS/NYC tax table ($50 rows after the first three)."""
    if taxable_income < 13:
        return ZERO
    if taxable_income < 25:
        return Decimal(19)
    if taxable_income < 50:
        return Decimal("37.5")
    return (taxable_income // 50) * 50 + 25


@dataclass
class NYTaxResult:
    ny_agi: Decimal = ZERO                 # NY AGI after federal modifications
    ny_standard_deduction: Decimal = ZERO
    ny_taxable_income: Decimal = ZERO
    ny_tax_resident_basis: Decimal = ZERO  # Tax computed as if NY resident
    ny_deduction_type: str = "standard"
    ny_household_credit: Decimal = ZERO    # Line 39
    ny_base_tax: Decimal = ZERO            # Line 44
    ny_source_income: Decimal = ZERO       # NY-source portion (for nonresidents)
    ny_income_percentage: Decimal = ZERO   # Allocation factor for nonresidents
    ny_tax_apportioned: Decimal = ZERO     # Final NY tax (= resident_basis × pct)
    nyc_tax: Decimal = ZERO
    yonkers_tax: Decimal = ZERO
    total_ny_state_local: Decimal = ZERO

    def to_dict_floats(self) -> dict:
        return {
            "ny_agi": float(self.ny_agi),
            "ny_standard_deduction": float(self.ny_standard_deduction),
            "ny_taxable_income": float(self.ny_taxable_income),
            "ny_tax_resident_basis": float(self.ny_tax_resident_basis),
            "ny_deduction_type": self.ny_deduction_type,
            "ny_household_credit": float(self.ny_household_credit),
            "ny_base_tax": float(self.ny_base_tax),
            "ny_source_income": float(self.ny_source_income),
            "ny_income_percentage": float(self.ny_income_percentage),
            "ny_tax_apportioned": float(self.ny_tax_apportioned),
            "nyc_tax": float(self.nyc_tax),
            "yonkers_tax": float(self.yonkers_tax),
            "total_ny_state_local": float(self.total_ny_state_local),
        }


class NYTaxCalculator:
    """Computes NY state, NYC, and Yonkers tax from federal AGI."""

    def __init__(self, tax_year: int = 2025) -> None:
        year = load_year(tax_year)
        if year.ny is None:
            raise FileNotFoundError(f"NY data missing for tax year {tax_year}")
        self.brackets_single: List[dict] = year.ny.get("brackets_single", [])  # type: ignore[arg-type]
        self.brackets_qss: List[dict] = year.ny.get("brackets_qss", [])  # type: ignore[arg-type]
        self.household_credit: List[dict] = (
            year.ny.get("household_credit_single") or {}  # type: ignore[union-attr]
        ).get("rows", [])
        self.table_limit = _d(year.ny.get("tax_table_max_taxable_income", 0))
        self.standard_deduction: Dict[str, float] = year.ny.get("standard_deduction", {})  # type: ignore[arg-type]
        self.nyc_brackets_single: List[dict] = year.ny.get("nyc_brackets_single", [])  # type: ignore[arg-type]
        self.yonkers: Dict[str, float] = year.ny.get("yonkers", {})  # type: ignore[arg-type]

    # ------------------------------------------------------------------
    # Bracket math
    # ------------------------------------------------------------------

    def _apply_brackets(self, taxable_income: Decimal, brackets: List[dict]) -> Decimal:
        if taxable_income <= ZERO or not brackets:
            return ZERO
        if taxable_income < self.table_limit:
            taxable_income = _ny_tax_table_income(taxable_income)
        tax = ZERO
        remaining = taxable_income
        previous_up_to = ZERO
        for row in brackets:
            up_to = row.get("up_to")
            rate = _d(row["rate"])
            if up_to is None:
                chunk = remaining
            else:
                bracket_size = _d(up_to) - previous_up_to
                chunk = min(remaining, bracket_size)
            tax += chunk * rate
            remaining -= chunk
            if up_to is not None:
                previous_up_to = _d(up_to)
            if remaining <= ZERO:
                break
        return round_dollar(tax)

    def _household_credit(self, federal_agi: Decimal) -> Decimal:
        """Household credit table 1 (single filers)."""
        for row in self.household_credit:
            if federal_agi <= _d(row["agi_up_to"]):
                return _d(row["credit"])
        return ZERO

    def standard_deduction_for(self, filing_status: str, is_dependent: bool = False) -> Decimal:
        key = filing_status if filing_status in self.standard_deduction else "single"
        if key == "single" and is_dependent:
            key = "single_dependent"
        return _d(self.standard_deduction.get(key, 8000))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def compute(
        self,
        *,
        federal_agi: float,
        ny_source_income: float = 0.0,
        ny_residency_status: str = "nonresident",
        filing_status: str = "single",
        can_be_claimed_as_dependent: bool = False,
        itemized_deduction: float = 0.0,
        nyc_resident: bool = False,
        yonkers_resident: bool = False,
        yonkers_nonresident_earnings: float = 0.0,
    ) -> NYTaxResult:
        """Compute NY state + NYC + Yonkers tax.

        Args:
            federal_agi: 1040-NR line 11 figure.
            ny_source_income: NY-source portion of total income (used by
                nonresidents for the income-percentage allocation).
            ny_residency_status: ``resident`` / ``part_year`` / ``nonresident``.
            filing_status: ``single`` / ``mfs`` / ``qss``.
            itemized_deduction: NY itemized total (Form IT-203-D line 15); used
                when larger than the standard deduction. 0 = none.
            can_be_claimed_as_dependent: Lowers a single filer's standard
                deduction to $3,100 and removes the household credit.
            nyc_resident: True if the filer is a NYC resident (drives NYC tax).
            yonkers_resident: True if the filer is a Yonkers resident.
            yonkers_nonresident_earnings: Earnings in Yonkers by a non-Yonkers
                resident (drives Yonkers nonresident earnings tax).
        """
        result = NYTaxResult()

        result.ny_agi = _d(federal_agi)

        result.ny_standard_deduction = self.standard_deduction_for(
            filing_status, can_be_claimed_as_dependent
        )
        if _d(itemized_deduction) > result.ny_standard_deduction:
            result.ny_standard_deduction = _d(itemized_deduction)
            result.ny_deduction_type = "itemized"

        result.ny_taxable_income = max(ZERO, result.ny_agi - result.ny_standard_deduction)
        result.ny_tax_resident_basis = self._apply_brackets(
            result.ny_taxable_income,
            self.brackets_qss if filing_status == "qss" else self.brackets_single,
        )
        if filing_status == "single" and not can_be_claimed_as_dependent:
            result.ny_household_credit = min(
                self._household_credit(result.ny_agi), result.ny_tax_resident_basis
            )
        result.ny_base_tax = result.ny_tax_resident_basis - result.ny_household_credit

        # Nonresident allocation (IT-203 nonresident-income-percentage).
        if ny_residency_status == "resident":
            result.ny_source_income = result.ny_agi
            result.ny_income_percentage = _d("1.0")
            result.ny_tax_apportioned = result.ny_base_tax
        else:
            result.ny_source_income = _d(ny_source_income)
            if result.ny_agi > ZERO:
                # Line 45: "Round result to 4 decimal places".
                result.ny_income_percentage = min(
                    Decimal(1), result.ny_source_income / result.ny_agi
                ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            else:
                result.ny_income_percentage = ZERO
            result.ny_tax_apportioned = round_dollar(
                result.ny_base_tax * result.ny_income_percentage
            )

        # NYC — only residents.
        if nyc_resident and ny_residency_status in {"resident", "part_year"}:
            result.nyc_tax = self._apply_brackets(
                result.ny_taxable_income, self.nyc_brackets_single
            )
        else:
            result.nyc_tax = ZERO

        # Yonkers.
        if yonkers_resident and ny_residency_status in {"resident", "part_year"}:
            result.yonkers_tax = round_dollar(
                result.ny_tax_apportioned * _d(self.yonkers.get("resident_surcharge_rate", 0.0))
            )
        elif yonkers_nonresident_earnings > 0:
            result.yonkers_tax = round_dollar(
                _d(yonkers_nonresident_earnings)
                * _d(self.yonkers.get("nonresident_earnings_rate", 0.0))
            )

        result.total_ny_state_local = (
            result.ny_tax_apportioned + result.nyc_tax + result.yonkers_tax
        )
        return result
