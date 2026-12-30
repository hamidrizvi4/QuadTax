"""Tax Engine — orchestrator that drives the layered DAG.

The engine wires together the LLM-powered extraction agents (L1, L3, L4) and
the deterministic calculators (L6, L7, L8) defined in
``src/functions/``, mutating a single :class:`ReturnStateObject` as each
layer completes. After all required layers finish, the populator generates
the IRS/state PDF package.

Phase 0 changes:
    * L4 (treaty) is now a hard prerequisite for assembly — previously it was
      excluded from ``required_layers`` and could silently skip.
    * Added :class:`OrchestrationError` and :meth:`check_dependencies` so the
      engine's DAG semantics are independently testable.
    * Exposed ``TaxReturnEngine`` as an alias for :class:`TaxEngine`.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from src.agents._llm_safety import ExtractionConfidenceError
from src.agents.l1_residency import ResidencyAgent
from src.agents.l3_income import IncomeAgent
from src.agents.l4_treaty import TreatyAgent
from src.agents.l6_tax_calc import TaxCalculationAgent
from src.agents.l7_credits import CreditsAgent
from src.agents.l8_fica import FicaAgent
from src.agents.l9_ny import NYAgent
from src.assembly.form_populator import FormPopulator
from src.database.tax_year import load_year, supported_years
from src.assembly.forms.schedule_oi import TRAVEL_ROWS
from src.functions import estimated_tax_penalty as etp_module
from src.functions import itin_eligibility as itin_module
from src.functions.amt_calculator import AMTCalculator
from src.functions.travel_days import stays_in_year
from src.functions.treaty_evaluator import has_treaty
from src.intake.document_extractor import OcrResult
from src.orchestrator import validators as validators_module
from src.orchestrator.audit import record as audit_record
from src.orchestrator.state import ReturnStateObject


class OrchestrationError(RuntimeError):
    """Raised when a layer's dependencies are not satisfied."""


class UnsupportedTaxYearError(OrchestrationError):
    """Raised when the filer's requested tax year has no vendored data yet.

    Distinct from the base :class:`OrchestrationError` (a real orchestration
    bug) so callers, notably the API layer, can surface a clean, actionable
    4xx response — "this tax year isn't supported yet, here's what is" —
    instead of letting the underlying :class:`FileNotFoundError` from
    :func:`src.database.tax_year.load_year` propagate untranslated into an
    opaque 500 deep inside a later layer (L6/L8 are the first layers that
    actually touch year-keyed data).
    """

    def __init__(self, tax_year: int, available_years: List[int]):
        self.tax_year = tax_year
        self.available_years = list(available_years)
        available = ", ".join(str(y) for y in self.available_years) or "none"
        super().__init__(
            f"Tax year {tax_year} is not yet supported by this engine. "
            f"Supported tax year(s): {available}."
        )


class HumanReviewRequiredError(OrchestrationError):
    """Raised when the human-in-loop gate blocks assembly.

    Distinct from the base :class:`OrchestrationError` (a real orchestration
    bug — dependencies violated) so callers, notably the API layer, can
    surface ``reasons`` to the user as an actionable response instead of an
    opaque failure.
    """

    def __init__(self, reasons: List[str]):
        self.reasons = list(reasons)
        super().__init__(
            "Human review required before assembly: " + " | ".join(reasons)
        )


# Layer dependency graph. Each key is a layer id; each value is the set of
# layers that must be marked complete before that layer may run.
LAYER_DEPENDENCIES: Dict[str, List[str]] = {
    "L1": [],
    "L3": ["L1"],
    "L4": ["L1", "L3"],
    "L6": ["L1", "L3", "L4"],
    "L7": ["L6"],
    "L8": ["L1", "L3"],
    "L9": ["L7", "L8"],
}

# Layers that must be present in ``completed_layers`` before the engine will
# advance to assembly. L4/L9 are treated as satisfied either by completing
# ("L4"/"L9") or by an explicit skip ("L4_Skipped"/"L9_Skipped"). Every entry
# here is required, so the "_Skipped" markers must NOT be listed: the gate in
# run_full_pipeline maps them onto "L4"/"L9".
REQUIRED_LAYERS_FOR_ASSEMBLY: List[str] = ["L1", "L3", "L4", "L6", "L7", "L8", "L9"]

# Track failed layers to detect silent failures
FAILED_LAYERS_FOR_REVIEW: List[str] = ["L4", "L9", "L6", "L7", "L8"]


class TaxEngine:
    """Drives the layered DAG from intake OCR text to a generated PDF package."""

    def __init__(
        self,
        llm_client: Any = None,
        secondary_llm_client: Any = None,
        force_assembly: bool = False,
    ) -> None:
        """Initialize the orchestrator.

        Args:
            llm_client: OpenAI-compatible client, needed only for the OCR text
                arguments below. The API passes ``documents`` and no client, so a
                filing cannot reach a model.
            secondary_llm_client: Optional second client for dual-extract
                cross-checking. Forwarded to each LLM agent.
            force_assembly: When True the engine bypasses the human-review
                gate. The API surfaces this as an explicit acknowledgement of
                every reason in ``state.requires_human_review``.
        """
        self.llm_client = llm_client
        self.secondary_llm_client = secondary_llm_client
        self.force_assembly = force_assembly

    def check_dependencies(self, layer: str, state: ReturnStateObject) -> bool:
        """Verify that all prerequisites of ``layer`` are marked complete.

        Args:
            layer: Identifier of the layer being checked (e.g. ``"L3"``).
            state: Current return state object.

        Returns:
            ``True`` when every dependency has been marked complete.

        Raises:
            OrchestrationError: If any dependency is missing from
                ``state.completed_layers``.
        """
        deps = LAYER_DEPENDENCIES.get(layer, [])
        completed = set(state.completed_layers)
        missing = [d for d in deps if d not in completed]
        if missing:
            raise OrchestrationError(
                f"Layer {layer} cannot run: missing dependencies {missing}. "
                f"Completed so far: {sorted(completed)}."
            )
        return True

    def _l4_satisfied(self, state: ReturnStateObject) -> bool:
        """L4 is satisfied if it completed normally or was explicitly skipped."""
        return "L4" in state.completed_layers or "L4_Skipped" in state.completed_layers

    def _l9_satisfied(self, state: ReturnStateObject) -> bool:
        """L9 is satisfied if it completed normally or was explicitly skipped."""
        return "L9" in state.completed_layers or "L9_Skipped" in state.completed_layers

    def _run_layer(
        self,
        *,
        layer_id: str,
        function_name: str,
        state: ReturnStateObject,
        rationale: str,
        executor,
    ) -> ReturnStateObject:
        """Execute a layer with audit logging, validator, and confidence-error catching.

        Args:
            layer_id: Layer identifier ("L1", "L3", ...).
            function_name: Human-readable function name for the audit log.
            state: Mutable return state.
            rationale: Plain-English reason for the audit entry.
            executor: Zero-arg callable that runs the layer and returns the
                mutated state.
        """
        inputs_snapshot = state.model_dump()
        try:
            state = executor()
        except ExtractionConfidenceError as exc:
            reason = f"{layer_id}: LLM extraction confidence error — {exc}"
            if reason not in state.requires_human_review:
                state.requires_human_review.append(reason)
            audit_record(
                state,
                layer=layer_id,
                function=function_name,
                inputs=inputs_snapshot,
                outputs={"error": str(exc)},
                rationale=f"Confidence error in {layer_id}; flagged for human review.",
            )
            # Issue #5: Track failed layers to detect silent failures
            if layer_id not in state.failed_layers:
                state.failed_layers.append(layer_id)
            # For L4 specifically: ensure treaty is not marked eligible on confidence error
            if layer_id == "L4":
                state.treaty.is_eligible = False
            return state

        audit_record(
            state,
            layer=layer_id,
            function=function_name,
            inputs=inputs_snapshot,
            outputs=state.model_dump(),
            rationale=rationale,
        )
        validators_module.run_validator(state, layer_id)
        # Issue #5: Track completion to ensure health-check consistency
        if layer_id not in state.completed_layers:
            state.completed_layers.append(layer_id)
        if layer_id in state.failed_layers:
            state.failed_layers.remove(layer_id)
        return state

    def _compute_phase3_addons(self, state: ReturnStateObject) -> None:
        """Run AMT, ITIN, and estimated-tax-penalty evaluations and mutate state."""
        # AMT input: use the authoritative Form 1040-NR line 15 taxable income
        # (computed by L6 and stored on state.tax) rather than approximating it.
        amt = AMTCalculator(tax_year=state.tax_year).compute(
            taxable_income=float(state.tax.taxable_income),
            regular_tax=float(state.tax.eci_tax_liability),
            filing_status=state.identity.filing_status,
        )
        state.amt = amt.to_dict_floats()
        if amt.binds and "6251" not in state.forms_required:
            state.forms_required.append("6251")

        # ITIN — drive Form W-7 when no SSN.
        ident = state.identity
        has_ssn = bool(ident.ssn)
        has_itin = bool(ident.itin)
        itin_result = itin_module.evaluate(
            has_ssn=has_ssn,
            has_existing_itin=has_itin,
            is_student=(state.residency.exempt_visa_type or "").upper()
            in {"F-1", "J-1", "M-1", "Q-1"},
            claiming_treaty_benefit=state.treaty.is_eligible,
            current_tax_year=state.tax_year,
        )
        state.itin_eligibility = itin_result.to_dict()
        ident.requires_w7_application = itin_result.needs_w7
        if itin_result.needs_w7 and "W-7" not in state.forms_required:
            state.forms_required.append("W-7")

        # Estimated tax penalty.
        wh_report = state.withholding_report or {}
        estimated_paid = float(wh_report.get("federal_estimated_payments", 0.0))
        penalty_result = etp_module.evaluate(
            current_year_total_tax=float(state.tax.total_tax_liability),
            total_withholding=float(state.tax.total_withholding_credits) - estimated_paid,
            estimated_payments=estimated_paid,
            tax_year=state.tax_year,
        )
        state.estimated_tax_penalty = penalty_result.to_dict_floats()
        # Form 2210, page 1: with no box in Part II checked, "Don't file Form 2210.
        # You aren't required to figure your penalty because the IRS will figure it
        # and send you a bill." So it is announced, never added to line 37.
        if penalty_result.penalty_amount > 0:
            state.notices.append(
                "Too little tax was withheld during the year. The IRS may send you a bill of up "
                f"to about ${penalty_result.penalty_amount:,.0f} for this. There is nothing to "
                "file or pay for it now."
            )
        state.tax.refund_or_owed += float(amt.amt_owed)  # Schedule 2

    @staticmethod
    def _add_filing_notices(state: ReturnStateObject) -> None:
        """Steps the filer must do by hand because a form is not vendored."""
        if state.tax.line_8_scholarship > 0:
            amount = f"{state.tax.line_8_scholarship:,.0f}"
            state.notices.append(
                "Add Schedule 1 (Form 1040) by hand: QuadTax does not have this form yet. "
                f"Write your name and SSN/ITIN, enter {amount} on lines 8r, 9 and 10, and place "
                "it right behind Form 1040-NR. Your 1040-NR line 8 already includes it."
            )

        # Schedule OI item G has room for eight trips.
        extra = stays_in_year(state.residency.travel, state.tax_year)[TRAVEL_ROWS:]
        if extra:
            trips = "; ".join(f"{s['entry_date']} to {s.get('exit_date') or 'now'}" for s in extra)
            state.notices.append(
                f"Schedule OI item G has room for {TRAVEL_ROWS} trips and you made more. Add a "
                f"page with your name and SSN/ITIN that lists the rest: {trips}."
            )

        first_year = state.tax_year - state.residency.years_in_exempt_status + 1
        earlier = [s for s in state.residency.travel if s["entry_date"][:4] < str(first_year)]
        if earlier and state.residency.is_exempt_individual:
            state.notices.append(
                f"Your trips start in {earlier[0]['entry_date'][:4]}, but you gave {first_year} as "
                "your first year on a student or exchange visa. That is right if you came on "
                "another visa before, for example as a tourist. If not, correct the year: it "
                "decides whether you are a nonresident."
            )

        flat = [k for k in ("interest", "royalties") if state.tax.net_fdap_by_type.get(k)]
        if flat and has_treaty(state.identity.country_of_tax_residence, state.tax_year):
            state.notices.append(
                f"Your {' and '.join(flat)} are taxed at the full 30%. Your tax treaty may set a "
                "lower rate, which QuadTax does not apply: it knows the treaty rates for dividends "
                "only. See IRS Tax Treaty Table 1."
            )

        gap = state.income.school_treaty_exempt - state.tax.line_1k_treaty_exempt
        if gap >= 1:
            state.notices.append(
                f"Your 1042-S treats ${state.income.school_treaty_exempt:,.0f} as tax-free under "
                f"a treaty. The treaty rules we have for you exempt "
                f"${state.tax.line_1k_treaty_exempt:,.0f}, so the rest is taxed here. Ask your "
                "school which treaty article it used before you mail this return."
            )

    def run_full_pipeline(
        self,
        i94_ocr_text: str,
        w2_ocr_texts: List[str],
        form_1042s_ocr_texts: List[str],
        mcq_answers: Dict[str, Any],
        initial_state: ReturnStateObject | None = None,
        documents: OcrResult | None = None,
        output_dir: str = "outputs",
    ) -> Tuple[List[str], ReturnStateObject]:
        """Execute the continuous tax generation DAG from OCR to generated forms.

        Args:
            i94_ocr_text: Raw text extracted from the I-94 travel history PDF.
            w2_ocr_texts: One raw text blob per uploaded W-2.
            form_1042s_ocr_texts: One raw text blob per uploaded 1042-S.
            mcq_answers: Intake answers (tax_year, visa_type, etc.).
            initial_state: Optional pre-populated ReturnStateObject (e.g. from
                :meth:`MCQRouter.populate_state`). Phase-3 add-ons (AMT, ITIN,
                Form 2210) read identity fields, so passing a seeded state
                yields more accurate W-7 / AMT detection. When omitted, the
                engine constructs a fresh state and the identity is empty
                until the API re-seeds it after the call.
            documents: Extracted documents the filer already reviewed. Income
                is taken from here without another LLM call.
            output_dir: Where the generated forms go. Must be private to this
                filing: forms carry SSNs.

        Returns:
            Tuple of ``(generated_pdf_paths, final_state)``.
        """
        state = initial_state if initial_state is not None else ReturnStateObject()
        state.tax_year = mcq_answers["tax_year"]

        tax_year = mcq_answers["tax_year"]

        # Fail fast on an unsupported tax year, before spending any LLM calls
        # on L1/L3/L4. Every year-keyed calculator downstream (TaxCalculator,
        # FicaCalculator, AMTCalculator, NYTaxCalculator, TreatyEvaluator) all
        # load the same per-year directory, so checking it once here catches
        # exactly the same condition they would hit deeper in the DAG —
        # just before any partial, wasted work happens and with a clear,
        # well-typed exception instead of a bare FileNotFoundError surfacing
        # from whichever layer happens to touch it first.
        try:
            load_year(tax_year)
        except FileNotFoundError as exc:
            raise UnsupportedTaxYearError(tax_year, supported_years()) from exc

        visa_type = mcq_answers["visa_type"]
        first_us_arrival_year = mcq_answers["first_us_arrival_year"]
        tax_residence_country = mcq_answers["tax_residence_country"]
        income_description = mcq_answers.get("income_description", "")
        requires_services = mcq_answers["requires_services"]
        is_qualified_expense = mcq_answers["is_qualified_expense"]

        # L1 — Residency
        residency_agent = ResidencyAgent(llm_client=self.llm_client, secondary_llm_client=self.secondary_llm_client)
        state = self._run_layer(
            layer_id="L1",
            function_name="ResidencyAgent.process_residency",
            state=state,
            rationale="Days in the US counted from the travel dates, then the presence test.",
            executor=lambda: residency_agent.process_residency(
                i94_ocr_text=i94_ocr_text,
                tax_year=tax_year,
                visa_type=visa_type,
                first_us_arrival_year=first_us_arrival_year,
                current_state=state,
            ),
        )

        # L3 — Income
        self.check_dependencies("L3", state)
        income_agent = IncomeAgent(llm_client=self.llm_client, secondary_llm_client=self.secondary_llm_client)
        state = self._run_layer(
            layer_id="L3",
            function_name="IncomeAgent.process_income",
            state=state,
            rationale="W-2 + 1042-S + 1099 OCR routed through code_mapper and withholding_reconciler.",
            executor=lambda: income_agent.process_income(
                w2_ocr_texts=w2_ocr_texts,
                form_1042s_ocr_texts=form_1042s_ocr_texts,
                requires_services=requires_services,
                is_qualified_expense=is_qualified_expense,
                current_state=state,
                documents=documents,
            ),
        )

        # L4 — Treaty
        self.check_dependencies("L4", state)
        treaty_agent = TreatyAgent(llm_client=self.llm_client, secondary_llm_client=self.secondary_llm_client)
        state = self._run_layer(
            layer_id="L4",
            function_name="TreatyAgent.process_treaties",
            state=state,
            rationale="Every treaty article of the country checked against the visa and each kind of income.",
            executor=lambda: treaty_agent.process_treaties(
                tax_residence_country=tax_residence_country,
                income_description=income_description,
                current_state=state,
            ),
        )

        # L6 — Tax Calculation (depends on L4 outcome, including the skip case)
        if not self._l4_satisfied(state):
            raise OrchestrationError(
                "L4 must complete or be explicitly skipped before L6 runs."
            )
        tax_calc_agent = TaxCalculationAgent()
        state = self._run_layer(
            layer_id="L6",
            function_name="TaxCalculationAgent.process_tax",
            state=state,
            rationale="ECI brackets applied to post-treaty income; FDAP at statutory or treaty rate.",
            executor=lambda: tax_calc_agent.process_tax(current_state=state),
        )

        # L7 — Credits
        self.check_dependencies("L7", state)
        credits_agent = CreditsAgent()
        state = self._run_layer(
            layer_id="L7",
            function_name="CreditsAgent.process_credits",
            state=state,
            rationale="Federal credits summed from the withholding reconciler.",
            executor=lambda: credits_agent.process_credits(current_state=state),
        )

        # L8 — FICA
        self.check_dependencies("L8", state)
        fica_agent = FicaAgent()
        state = self._run_layer(
            layer_id="L8",
            function_name="FicaAgent.process_fica",
            state=state,
            rationale="FICA exemption check and Form 843 trigger.",
            executor=lambda: fica_agent.process_fica(current_state=state),
        )

        # L9 — NY pipeline. Runs only when ny_intake is provided OR when the
        # filer's US address is in NY; otherwise marked as skipped so the
        # assembly gate is still satisfied for non-NY filers.
        ny_intake = mcq_answers.get("ny_intake")
        if ny_intake is not None or state.identity.us_state == "NY":
            self.check_dependencies("L9", state)
            ny_agent = NYAgent()
            state = ny_agent.process_ny(current_state=state, ny_intake=ny_intake)
        else:
            state.mark_layer_complete("L9_Skipped")

        # Phase 3 post-tax computations: AMT, ITIN, estimated-tax penalty.
        self._compute_phase3_addons(state)
        self._add_filing_notices(state)

        # Human-in-loop gate. Any populated reason blocks assembly until the
        # API caller passes ``force_assembly=True``.
        if state.requires_human_review and not self.force_assembly:
            raise HumanReviewRequiredError(state.requires_human_review)

        # Pre-assembly validation
        completed = set(state.completed_layers)
        # Treat L4 / L9 as satisfied by either of their two terminal markers.
        if self._l4_satisfied(state):
            completed.add("L4")
        if self._l9_satisfied(state):
            completed.add("L9")
        missing = [layer for layer in REQUIRED_LAYERS_FOR_ASSEMBLY if layer not in completed]
        if missing:
            raise OrchestrationError(
                f"DAG failed to complete. Missing layers: {missing}. "
                f"Completed: {sorted(state.completed_layers)}."
            )

        state.ready_for_assembly = True

        # L9 — Assembly
        populator = FormPopulator(tax_year=state.tax_year, outputs_dir=output_dir)
        generated_paths = populator.generate_filing_package(current_state=state)

        return generated_paths, state


# Backwards-compatible alias used in some tests and external code.
TaxReturnEngine = TaxEngine
