# DETERMINISTIC ZONE: NO LLM CALLS ALLOWED IN THIS FILE.
"""Tax math — graduated brackets for ECI, flat rate for FDAP.

This module is the deterministic core of federal tax liability computation.
It reads year-keyed bracket tables from ``src/database/tax_year/<year>/`` via
:func:`src.database.tax_year.load_year` and applies them in sequence.

Backward compatibility:
    Callers that omit ``tax_year`` and ``filing_status`` will get TY2025 single
    filer brackets — the same data the year-keyed JSON files now hold.
"""

from __future__ import annotations

import json
from pathlib import Path
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional, Union

from src.database.tax_year import (
    NRA_ALLOWED_FILING_STATUSES,
    FilingStatus,
    load_year,
)

DEFAULT_TAX_YEAR = 2025
DEFAULT_FILING_STATUS: FilingStatus = "single"

# Form 1040-NR line 16: the IRS Tax Table is mandatory below this amount.
TAX_TABLE_LIMIT = Decimal("100000")


def round_dollar(value: Union[float, Decimal]) -> Decimal:
    """Round to whole dollars half-UP, as IRS and NY instructions require.

    Python's built-in ``round`` is half-to-even, which would turn $302.50 into
    $302 where the printed table says $303.
    """
    return Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def flat_tax(amount: Union[float, Decimal], rate: float) -> float:
    """One rate on one amount, in whole dollars, as on Schedule NEC line 14."""
    return float(round_dollar(Decimal(str(amount)) * Decimal(str(rate))))


def irs_tax_table_income(taxable_income: Union[float, Decimal]) -> Decimal:
    """Return the row midpoint the IRS Tax Table uses for ``taxable_income``.

    Rows are $25 wide below $3,000 (with three short rows at the start) and
    $50 wide up to $100,000; each row's tax is computed at its midpoint.
    """
    income = Decimal(str(taxable_income))
    if income < 5:
        return Decimal(0)
    if income < 15:
        return Decimal(10)
    if income < 25:
        return Decimal(20)
    width = Decimal(25) if income < 3000 else Decimal(50)
    return (income // width) * width + width / 2


class TaxCalculator:
    """Computes ECI tax via graduated brackets and FDAP tax at a flat rate.

    Args:
        tax_year: Calendar year of the return (default: 2025).
        filing_status: One of ``single`` / ``mfs`` / ``qss``. NRAs cannot
            file MFJ except via §6013(g) election; ``hoh`` is not permitted.
        db_path: Legacy escape hatch — when provided, loads a raw bracket
            list from a single JSON file (the pre-Phase-0 format). Kept so
            existing unit tests that construct ``TaxCalculator()`` with no
            arguments continue to work against the new year-keyed data.
    """

    def __init__(
        self,
        tax_year: int = DEFAULT_TAX_YEAR,
        filing_status: FilingStatus = DEFAULT_FILING_STATUS,
        db_path: Union[str, Path, None] = None,
    ) -> None:
        if filing_status not in NRA_ALLOWED_FILING_STATUSES and filing_status != "mfj":
            raise ValueError(
                f"Invalid filing_status '{filing_status}'. "
                f"NRA filers may use: {sorted(NRA_ALLOWED_FILING_STATUSES)}."
            )

        self.tax_year = tax_year
        self.filing_status: FilingStatus = filing_status

        if db_path is not None:
            with open(db_path, "r", encoding="utf-8") as f:
                self.brackets: List[Dict[str, Optional[float]]] = json.load(f)
        else:
            year = load_year(tax_year)
            try:
                rows = year.brackets[filing_status]
            except KeyError as e:
                raise ValueError(
                    f"No brackets available for filing_status '{filing_status}' in TY{tax_year}."
                ) from e
            self.brackets = [
                {"rate": b.rate, "up_to": b.up_to, "min": b.min, "base_tax": b.base_tax}
                for b in rows
            ]

    def calculate_tax_liability(
        self,
        eci_taxable_income: float,
        fdap_taxable_income: float,
        fdap_rate: float,
    ) -> Dict[str, float]:
        """Tax ECI with the IRS Tax Table (or rate schedule) and FDAP at a flat rate.

        Args:
            eci_taxable_income: Net ECI after deductions and treaty exemptions.
            fdap_taxable_income: Net FDAP after treaty exemptions (no deductions).
            fdap_rate: Statutory or treaty-overridden flat rate (e.g. 0.30, 0.14, 0.0).

        Returns:
            Dictionary with keys ``eci_tax_liability``, ``fdap_tax_liability``,
            and ``total_tax_liability``, each rounded to the nearest whole
            dollar per IRS practice.
        """
        eci = Decimal(str(eci_taxable_income))
        if eci < TAX_TABLE_LIMIT:
            eci = irs_tax_table_income(eci)
        eci_tax = self._graduated_tax(eci)

        eci_tax_rounded = float(round_dollar(eci_tax))
        fdap_tax_rounded = flat_tax(fdap_taxable_income, fdap_rate)

        return {
            "eci_tax_liability": eci_tax_rounded,
            "fdap_tax_liability": fdap_tax_rounded,
            "total_tax_liability": eci_tax_rounded + fdap_tax_rounded,
        }

    def _graduated_tax(self, income: Decimal) -> Decimal:
        """Apply the bracket schedule to ``income`` exactly (no rounding)."""
        eci_tax = Decimal(0)
        remaining_income = income
        previous_bracket_up_to = Decimal(0)

        for bracket in self.brackets:
            if remaining_income <= 0:
                break

            up_to = bracket.get("up_to")
            rate = Decimal(str(bracket["rate"]))

            if up_to is None:
                chunk = remaining_income
            else:
                bracket_size = Decimal(str(up_to)) - previous_bracket_up_to
                chunk = min(remaining_income, bracket_size)
                previous_bracket_up_to = Decimal(str(up_to))

            eci_tax += chunk * rate
            remaining_income -= chunk

        return eci_tax
