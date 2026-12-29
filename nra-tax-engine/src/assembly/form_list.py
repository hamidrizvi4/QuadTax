"""Which forms this return consists of — the single source for populator and packager."""

from __future__ import annotations

from typing import TYPE_CHECKING, List

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


def needs_1040nr(state: "ReturnStateObject") -> bool:
    """A filer with no US income and nothing withheld files Form 8843 alone.

    Bank interest does not count: it is exempt for nonresidents.
    """
    income = state.income
    return (
        income.eci_taxable_total
        + income.fdap_taxable_total
        + state.tax.total_withholding_credits
        + state.treaty.exempt_amount_applied
    ) > 0


def forms_to_file(state: "ReturnStateObject") -> List[str]:
    """Ordered, de-duplicated list of the forms to produce."""
    # Form 8843 is only for exempt individuals (F/J/M/Q inside their window).
    core = ["8843"] if state.residency.is_exempt_individual else []
    if not needs_1040nr(state):
        return core

    forms = ["1040-NR", "Schedule-OI", *core]
    itemizing = float((state.sch_a or {}).get("total", 0.0)) > 0
    if itemizing:
        forms.append("Schedule-A")
    if float(state.income.fdap_taxable_total) > 0:
        forms.append("Schedule-NEC")
    forms.extend(state.forms_required)
    if "IT-203" in forms and state.ny.ny_deduction_type == "itemized":
        forms.append("IT-203-D")
    return list(dict.fromkeys(forms))
