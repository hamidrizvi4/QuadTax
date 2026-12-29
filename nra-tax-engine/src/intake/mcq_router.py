"""MCQ router — projects :class:`IntakePayload` into the engine's state.

Phase 6 replaces the previous NotImplementedError stubs with a deterministic
projection from the rich intake payload to (a) a pre-populated
:class:`ReturnStateObject` ready for the L1-L9 pipeline, and (b) the
legacy ``mcq_answers`` dict the orchestrator's older API consumed.

There is no LLM call in this module — every mapping is a direct copy.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict

from pydantic import BaseModel

from src.intake.intake_schema import IntakePayload

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


def _copy(source: BaseModel, target: BaseModel) -> None:
    """Copy every intake field; the state model must declare each one.

    ``setattr`` on a Pydantic model raises for an unknown field, so an intake
    field that has no home in the state fails loudly instead of being dropped.
    """
    for name in type(source).model_fields:
        setattr(target, name, getattr(source, name))


class MCQRouter:
    """Deterministic projector from :class:`IntakePayload` to engine inputs."""

    def populate_state(self, payload: IntakePayload) -> "ReturnStateObject":
        """Return a fresh :class:`ReturnStateObject` seeded from ``payload``."""
        from src.orchestrator.state import ReturnStateObject

        state = ReturnStateObject(tax_year=payload.residency.tax_year)

        _copy(payload.identity, state.identity)
        # A married nonresident cannot file as single (or jointly).
        if payload.extras.was_married_on_last_day and state.identity.filing_status == "single":
            state.identity.filing_status = "mfs"
        _copy(payload.school, state.school)
        _copy(payload.declarations, state.declarations)

        # Residency seed — the L1 agent will overwrite status / day counts
        # but the visa_type, subtype, and arrival year come from intake.
        # visa_subtype specifically distinguishes a J-1 teacher/researcher
        # (2-year exempt window) from a J-1 student (5-year window) — L1
        # reads this to pick the right window.
        state.residency.visa_type = payload.residency.visa_type
        state.residency.exempt_visa_type = payload.residency.visa_type
        state.residency.travel = [stay.model_dump() for stay in payload.residency.travel]
        state.residency.visa_subtype = payload.residency.visa_subtype
        state.residency.prior_year_residency_status = (
            payload.residency.prior_year_residency_status
        )
        # Dual-status detection inputs — see ResidencyState's docstrings.
        state.residency.first_us_entry_date = payload.residency.first_us_entry_date
        state.residency.is_still_in_us = payload.residency.is_still_in_us
        state.residency.intended_departure_date = payload.residency.intended_departure_date

        # Employer identification for Form 843 / 8316 / IT-203-B. Layer 3
        # (income) does not derive this from W-2 OCR text, so it must come
        # from intake or it stays blank on every downstream form.
        state.income.employer_name = payload.fica.employer_name
        state.income.employer_ein = payload.fica.employer_ein

        # Whether the filer actually confirmed asking their employer for a
        # FICA refund — Form 843/8316's explanation text uses this to avoid
        # asserting employer refusal as fact when it hasn't been confirmed.
        state.fica.employer_attempted_refund = payload.fica.employer_attempted_refund
        state.fica.has_form_8316 = payload.fica.has_form_8316

        # Prior-year treaty claim, for Schedule OI Item L display only.
        state.treaty.prior_months_claimed = (
            payload.income.prior_months_treaty_claimed
            if payload.extras.filed_previous_federal_return
            else 0
        )
        state.treaty.prior_year_treaty_claim_total = (
            payload.income.prior_year_treaty_claim_total
        )

        # Direct deposit — Form 1040-NR line 35b/c/d.
        _copy(payload.banking, state.tax)
        state.tax.direct_deposit = bool(
            payload.banking.routing_number and payload.banking.account_number
        )
        state.tax.account_type = payload.banking.account_type or "checking"

        # Elections out of scope for this engine: validate_post_l1 blocks
        # assembly when any is set.
        _copy(payload.elections, state.elections)
        _copy(payload.extras, state.extras)

        return state

    def to_mcq_answers(self, payload: IntakePayload) -> Dict[str, Any]:
        """Project ``payload`` into the legacy mcq_answers dict the engine consumes.

        Maintains backward compatibility with
        :meth:`TaxEngine.run_full_pipeline` whose existing signature takes a
        flat dict for the orchestrator's per-layer calls.
        """
        d: Dict[str, Any] = {
            "tax_year": payload.residency.tax_year,
            "visa_type": payload.residency.visa_type,
            "first_us_arrival_year": payload.residency.first_us_arrival_year,
            "tax_residence_country": payload.identity.country_of_tax_residence,
            "income_description": payload.income.income_description,
            "requires_services": payload.income.requires_services,
            "is_qualified_expense": payload.income.is_qualified_expense,
        }
        if payload.ny is not None:
            d["ny_intake"] = payload.ny.model_dump()
        return d
