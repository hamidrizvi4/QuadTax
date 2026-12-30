# DETERMINISTIC ZONE: NO LLM CALLS ALLOWED IN THIS FILE.
"""NY-source income allocation for nonresident filers.

NY nonresidents are taxed only on NY-source income (NY Tax Law §631): pay for
work done in New York and scholarships from a New York school. W-2 box 15 says
which state the wages belong to. Someone who did ONE job partly in New York can
give work days instead; then

    NY-source wages = total wages × (NY work days / total work days)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class NYSourceAllocation:
    total_wages: float = 0.0
    ny_source_wages: float = 0.0
    non_ny_source_wages: float = 0.0
    ny_work_days: int = 0
    total_work_days: int = 0
    ny_source_pct: float = 0.0
    ny_source_1042s_gross: float = 0.0

    def to_dict(self) -> dict:
        return {
            "total_wages": self.total_wages,
            "ny_source_wages": self.ny_source_wages,
            "non_ny_source_wages": self.non_ny_source_wages,
            "ny_work_days": self.ny_work_days,
            "total_work_days": self.total_work_days,
            "ny_source_pct": self.ny_source_pct,
            "ny_source_1042s_gross": self.ny_source_1042s_gross,
        }


def allocate(
    *,
    total_w2_wages: float,
    ny_work_days: int,
    total_work_days: int,
    employer_in_ny: bool = True,
    total_1042s_gross: float = 0.0,
    institution_1042s_in_ny: bool = True,
    ny_pay: Optional[float] = None,
    ny_scholarship: Optional[float] = None,
) -> NYSourceAllocation:
    """The New York part of the pay and the scholarship on the federal return.

    Args:
        total_w2_wages: Aggregate W-2 box 1 wages.
        ny_work_days: Days the filer physically worked in NY.
        total_work_days: Total days the filer worked anywhere.
        employer_in_ny: True if the W-2 employer is based in NY (drives the
            apportionment formula).
        total_1042s_gross: Aggregate 1042-S gross (typically the university
            scholarship/wages).
        institution_1042s_in_ny: True if the 1042-S issuer is a NY institution
            (the dominant case for NY-state-school F-1 students).
        ny_pay: The part of ``total_w2_wages`` that the filer's papers place in
            New York. None = all of it.
        ny_scholarship: The same for ``total_1042s_gross``.
    """
    result = NYSourceAllocation(
        total_wages=total_w2_wages,
        ny_work_days=ny_work_days,
        total_work_days=total_work_days,
    )

    # W-2 apportionment.
    # What counts is where the work was done, not where the employer is.
    if total_work_days > 0:
        pct = max(0.0, min(1.0, ny_work_days / total_work_days))
        result.ny_source_pct = pct
        result.ny_source_wages = round(total_w2_wages * pct, 2)
    elif employer_in_ny:
        result.ny_source_wages = (
            total_w2_wages if ny_pay is None else min(total_w2_wages, ny_pay)
        )
        result.ny_source_pct = (
            result.ny_source_wages / total_w2_wages if total_w2_wages > 0 else 0.0
        )
    else:
        # Employer outside NY and no NY work days reported → no NY-source wages.
        result.ny_source_pct = 0.0
        result.ny_source_wages = 0.0

    result.non_ny_source_wages = max(0.0, total_w2_wages - result.ny_source_wages)

    # 1042-S routing.
    if institution_1042s_in_ny:
        result.ny_source_1042s_gross = (
            total_1042s_gross if ny_scholarship is None else min(total_1042s_gross, ny_scholarship)
        )
    else:
        result.ny_source_1042s_gross = 0.0

    return result
