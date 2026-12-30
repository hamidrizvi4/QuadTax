"""Plain-English explanation of a finished return, one short section per topic.

Reads the final state only and never computes: every number here is the number
printed on a form. No LLM.
"""

from __future__ import annotations

from typing import Dict, List

from src.agents.l6_tax_calc import flat_rate_columns, is_india_standard_deduction
from src.database.countries import country_name
from src.orchestrator.state import ReturnStateObject


_FLAT_INCOME = {"other": "other income on Form 1042-S"}


def _usd(amount: float) -> str:
    return f"${amount:,.0f}"


def _result(amount: float, who: str) -> str:
    if amount < 0:
        return f"{who[0].upper()}{who[1:]} owes you {_usd(-amount)}."
    if amount > 0:
        return f"You owe {who} {_usd(amount)}."
    return f"Nothing to pay to {who} and nothing to get back."


class NarrativeGenerator:
    """Builds the "how we got this" text shown next to the results."""

    def generate_sections(self, state: ReturnStateObject) -> Dict[str, str]:
        """Ordered ``title -> text``; one sentence per line, empty topics left out."""
        sections = {
            "Your status": self._residency(state),
            "Your income": self._income(state),
            "Your tax treaty": self._treaty(state),
            "Federal tax": self._federal(state),
            "Social Security and Medicare": self._fica(state),
            "New York": self._new_york(state),
        }
        return {title: "\n".join(lines) for title, lines in sections.items() if lines}

    @staticmethod
    def _residency(state: ReturnStateObject) -> List[str]:
        r = state.residency
        if r.status != "nonresident_alien":
            return []
        lines = [
            f"You are a nonresident for {state.tax_year}, so you file Form 1040-NR and only "
            "US income is taxed."
        ]
        if r.is_exempt_individual:
            lines.append(
                f"This is calendar year {r.years_in_exempt_status} on your {r.visa_type} visa. "
                f"Your {r.days_present_current_year} days in the US do not count toward "
                "becoming a resident, which Form 8843 tells the IRS."
            )
        return lines

    @staticmethod
    def _income(state: ReturnStateObject) -> List[str]:
        i = state.income
        rows = (
            ("Wages on your W-2", i.total_w2_wages),
            ("Income on Form 1042-S", i.total_1042s_gross),
            ("Scholarship for tuition and fees, which is tax-free", i.exempt_scholarship_total),
            ("Bank interest, which is tax-free for nonresidents", i.exempt_interest_total),
        )
        return [f"{label}: {_usd(amount)}." for label, amount in rows if amount > 0]

    @staticmethod
    def _treaty(state: ReturnStateObject) -> List[str]:
        lines = []
        for benefit in state.treaty.applied_benefits:
            country, article = country_name(benefit["country_iso2"]), benefit["article_id"]
            if is_india_standard_deduction(benefit):
                if state.tax.deduction_type == "standard":
                    lines.append(
                        f"Article {article} of the US-India treaty gives you the standard "
                        f"deduction of {_usd(state.tax.deduction_amount)}."
                    )
            else:
                lines.append(
                    f"Article {article} of the US-{country} treaty makes "
                    f"{_usd(benefit['exempt_amount'])} tax-free."
                )
        return lines

    @staticmethod
    def _federal(state: ReturnStateObject) -> List[str]:
        t = state.tax
        if t.agi + t.net_fdap + t.total_withholding_credits <= 0:
            return []
        lines = [f"Income taxed at the normal rates: {_usd(t.agi)}."]
        if t.deduction_amount > 0:
            kind = "state tax and gifts" if t.deduction_type == "itemized" else "standard deduction"
            lines.append(f"Minus your deduction ({kind}): {_usd(t.deduction_amount)}.")
            lines.append(f"Taxable income: {_usd(t.taxable_income)}.")
        lines.append(f"Tax from the IRS tables: {_usd(t.eci_tax_liability)}.")
        for column in flat_rate_columns(t.net_fdap_by_type, t.fdap_rates):
            names = " and ".join(_FLAT_INCOME.get(kind, kind) for kind in column.kinds)
            treaty = ", the rate in your tax treaty" if column.rate < 0.30 else ""
            lines.append(f"Tax on {names} at {column.rate:.0%}{treaty}: {_usd(column.tax)}.")
        lines.append(f"Already withheld or paid: {_usd(t.total_withholding_credits)}.")
        lines.append(_result(t.refund_or_owed, "the IRS"))
        return lines

    @staticmethod
    def _fica(state: ReturnStateObject) -> List[str]:
        total = state.fica.incorrect_ss_withheld + state.fica.incorrect_medicare_withheld
        if not state.fica.requires_form_843 or total <= 0:
            return []
        exempt = "but students and scholars on your visa are exempt."
        if len(state.income.fica_employers) > 1:
            return [
                f"Your employers took {_usd(total)} for Social Security and Medicare, {exempt}",
                "Ask each of them first. For those that do not refund it, mail their Form 843 "
                "by itself.",
            ]
        return [
            f"Your employer took {_usd(total)} for Social Security and Medicare, {exempt}",
            "Ask the employer first. If they do not refund it, mail Form 843 by itself.",
        ]

    @staticmethod
    def _new_york(state: ReturnStateObject) -> List[str]:
        ny = state.ny
        if ny.residency_status == "pending" or "IT-203" not in state.forms_required:
            return []
        return [
            ny.residency_reason,
            f"Income: {_usd(ny.ny_agi)}. Deduction: {_usd(ny.ny_standard_deduction)}. "
            f"Taxable: {_usd(ny.ny_taxable_income)}.",
            f"{ny.ny_income_percentage:.2%} of that income comes from New York, so the tax is "
            f"{_usd(ny.total_ny_state_local)}. Withheld: "
            f"{_usd(ny.ny_withholding + ny.nyc_withholding)}.",
            _result(ny.ny_refund_or_owed, "New York"),
        ]
