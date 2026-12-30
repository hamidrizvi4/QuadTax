# DETERMINISTIC ZONE: NO LLM CALLS ALLOWED IN THIS FILE.
"""Income Code Mapper — routes each 1042-S entry to its tax treatment.

Codes follow the "Income Codes" list in the Form 1042-S instructions
(Appendix A). Three outcomes:

    * ``ECI``      — graduated rates on Form 1040-NR. ``bucket`` says whether it
      is ``compensation`` (line 1a) or ``scholarship`` (Schedule 1, line 8r).
    * ``FDAP``     — flat 30% (or treaty rate) on Schedule NEC; ``bucket`` is
      the Schedule NEC line group.
    * ``EXCLUDED`` — not taxable, or handled separately.

Why F/J/M/Q scholarships are ECI: IRC §871(c) treats the taxable part of a
U.S.-source scholarship received by an F, J, M or Q nonimmigrant as effectively
connected with a U.S. trade or business (Pub. 519, ch. 4). The familiar 14% is
only the *withholding* rate under §1441(b); the actual tax uses graduated rates,
and the 14% withheld is credited on line 25g.
"""

from __future__ import annotations

from typing import Any, Union

FJMQ_VISAS = frozenset({"F-1", "J-1", "M-1", "Q-1"})


class IncomeCodeMapper:
    """Maps 1042-S Box 1 income codes to ECI / FDAP / EXCLUDED routing."""

    # Personal-services compensation, taxed at graduated rates.
    # 17 independent services; 18 dependent services; 19 teaching;
    # 20 studying and training; 42/43 artists and athletes (without/with CWA).
    ECI_CODES = frozenset({17, 18, 19, 20, 42, 43})

    INTEREST_CODES = frozenset({1, 2, 3, 4, 5, 30, 31, 33, 51, 54})
    DIVIDEND_CODES = frozenset({6, 7, 8, 34, 40, 52, 53, 56})
    ROYALTY_CODES = frozenset({10, 11, 12, 13})
    # 9 capital gains; 14 real property; 15 pensions; 23 other income; 24 QIE
    # distributions; 25 trust distributions; 26 growing crops/timber; 27 PTP;
    # 28 gambling; 32 notional principal; 35 other substitute payments;
    # 36 capital gain distributions (treaty dividend rates do not cover them);
    # 38/39 §877A items; 41 guarantee of indebtedness; 44 federal procurement;
    # 50 income previously reported under escrow; 55 life-insurance benefits.
    OTHER_FDAP_CODES = frozenset(
        {9, 14, 15, 23, 24, 25, 26, 27, 28, 32, 35, 36, 38, 39, 41, 44, 50, 55}
    )
    FDAP_CODES = INTEREST_CODES | DIVIDEND_CODES | ROYALTY_CODES | OTHER_FDAP_CODES

    # 29 deposit interest and 22 foreign-branch deposit interest are exempt
    # under IRC §871(i)(2)(A); 37 is a return of the filer's own capital.
    EXCLUDED_CODES = frozenset({22, 29, 37})

    def route_1042s_income(
        self,
        income_code: Union[int, str],
        gross_amount: float,
        requires_services: bool,
        is_qualified_expense: bool,
        visa_type: str = "F-1",
    ) -> dict[str, Any]:
        """Route 1042-S gross income deterministically per IRS rules.

        Args:
            income_code: 1042-S box 1 two-digit income code.
            gross_amount: Box 2 gross income.
            requires_services: True if the grant required teaching, research,
                or other services as a condition of receiving it.
            is_qualified_expense: True if the scholarship only paid tuition,
                required fees, books and supplies (§117).
            visa_type: The filer's visa — decides ECI vs. FDAP for code 16.

        Returns:
            Dict with ``category``, ``bucket`` and ``taxable_amount``.
        """
        try:
            code = int(income_code)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid income code format: {income_code}") from exc

        if code in self.EXCLUDED_CODES:
            return {"category": "EXCLUDED", "bucket": "excluded", "taxable_amount": 0.0}

        if code == 16:
            # §117 comes first: money spent on tuition is not income at all.
            if is_qualified_expense:
                return {"category": "EXCLUDED", "bucket": "excluded", "taxable_amount": 0.0}
            if requires_services:
                return {
                    "category": "ECI",
                    "bucket": "compensation",
                    "taxable_amount": gross_amount,
                }
            if visa_type in FJMQ_VISAS:
                return {
                    "category": "ECI",
                    "bucket": "scholarship",
                    "taxable_amount": gross_amount,
                }
            return {"category": "FDAP", "bucket": "other", "taxable_amount": gross_amount}

        if code in self.ECI_CODES:
            return {"category": "ECI", "bucket": "compensation", "taxable_amount": gross_amount}

        for codes, bucket in (
            (self.DIVIDEND_CODES, "dividends"),
            (self.INTEREST_CODES, "interest"),
            (self.ROYALTY_CODES, "royalties"),
            (self.OTHER_FDAP_CODES, "other"),
        ):
            if code in codes:
                return {"category": "FDAP", "bucket": bucket, "taxable_amount": gross_amount}

        raise ValueError(f"Unknown or unsupported 1042-S income code: {code}")
