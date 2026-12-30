"""L3 Income Agent — Classifies and categorizes income sources.

Extracts strict box values from W-2, 1042-S, and 1099-* documents via an LLM
operating in structured-output mode, then hands those typed values to the
deterministic :class:`IncomeCodeMapper` and :class:`WithholdingReconciler`.

Normal flow: the caller passes ``documents`` — the extraction the filer already
reviewed on screen — and no LLM runs here. The ``*_ocr_texts`` arguments serve
callers that only have raw text.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from src.agents._llm_cache import LLMExtractionCache
from src.agents._llm_safety import safe_parse
from src.functions.code_mapper import IncomeCodeMapper
from src.functions.withholding_reconciler import (
    Form1042SEntry,
    Form1099Entry,
    W2Entry,
    reconcile,
)
from src.llm_config import PRIMARY_MODEL, SECONDARY_MODEL
from src.orchestrator.state import FicaEmployer

if TYPE_CHECKING:
    from src.intake.document_extractor import (
        Form1042SExtracted,
        OcrResult,
        W2Extracted,
    )
    from src.orchestrator.state import ReturnStateObject


# Process-lifetime cache shared by every document-extraction call this agent
# makes (W-2, 1042-S, 1099-*). None of these extractions depend on tax_year
# or any other agent parameter -- box values on a given document are the
# same regardless of which return they're being filed for -- so the cache
# key is the schema name (to keep W-2/1042-S/1099 calls from colliding with
# each other even if two OCR blobs coincidentally matched) plus the exact
# system prompt and OCR text.
_extraction_cache = LLMExtractionCache()


# Form 1042-S box 3a: 02 exempt under the Code, 03 not from US sources, 05 portfolio interest.
_EXEMPT_BY_LAW = frozenset({"2", "3", "5"})


class W2Data(BaseModel):
    """W-2 box values used by the engine."""

    box_1_wages: float = Field(description="Box 1: Wages, tips, other compensation")
    box_2_fed_withholding: float = Field(description="Box 2: Federal income tax withheld")
    box_3_ss_wages: float = Field(default=0.0, description="Box 3: Social Security wages")
    box_4_ss_withheld: float = Field(description="Box 4: Social Security tax withheld")
    box_5_medicare_wages: float = Field(default=0.0, description="Box 5: Medicare wages and tips")
    box_6_medicare_withheld: float = Field(description="Box 6: Medicare tax withheld")
    box_17_state_income_tax: float = Field(default=0.0, description="Box 17: State income tax")
    box_18_local_wages: float = Field(default=0.0, description="Box 18: Local wages, tips, etc.")
    box_19_local_income_tax: float = Field(default=0.0, description="Box 19: Local income tax")
    box_20_locality_name: str = Field(default="", description="Box 20: Locality name (e.g., NYC)")
    box_15_state: str = Field(default="", description="Box 15: two-letter state code")
    employer_state: str = Field(default="", description="Box c: state of the employer's address")
    box_16_state_wages: float = Field(default=0.0, description="Box 16: State wages")
    other_states: List[str] = Field(
        default_factory=list, description="States on further lines of boxes 15 to 20"
    )
    other_states_wages: float = Field(default=0.0, description="Box 16 of those lines")
    other_states_tax: float = Field(
        default=0.0, description="State and local tax withheld on those lines"
    )


class Form1042SData(BaseModel):
    """1042-S box values used by the engine."""

    box_1_income_code: int = Field(description="Box 1: Income code (2-digit integer)")
    box_2_gross_income: float = Field(description="Box 2: Gross income")
    box_3a_exemption_code: str = Field(default="", description="Box 3a: Chapter 3 exemption code")
    box_3b_tax_rate: float = Field(default=0.0, description="Box 3b: Chapter 3 tax rate")
    box_7a_fed_withheld: float = Field(description="Box 7a: Federal tax withheld")
    chapter_indicator: int = Field(
        default=3,
        description="Box 3 chapter indicator: 3 = NRA withholding, 4 = FATCA.",
    )
    payer_state: str = Field(default="", description="State of the withholding agent's address")
    box_17a_state_tax: float = Field(default=0.0, description="Box 17a: State income tax withheld")


class Form1099Data(BaseModel):
    """Generic 1099-{INT,DIV,B,MISC} extraction."""

    form_kind: str = Field(description="INT, DIV, B, MISC, NEC, ...")
    gross_amount: float = Field(default=0.0)
    fed_withholding: float = Field(default=0.0, description="Federal income tax withheld (box 4).")


_NO_INCOME_TAX_STATES = {"AK", "FL", "NV", "NH", "SD", "TN", "TX", "WA", "WY"}


def _w2_from_document(w: "W2Extracted") -> W2Data:
    return W2Data(
        other_states=[line.state for line in w.more_states],
        other_states_wages=sum(line.wages for line in w.more_states),
        other_states_tax=sum(line.tax + line.local_tax for line in w.more_states),
        **{name: getattr(w, name) for name in W2Data.model_fields if hasattr(w, name)},
    )


def _ny_wages(w: W2Data) -> float:
    """New York's share of box 1.

    Employers print the whole pay on the New York line even when a second state taxes the
    same pay again. Only when the lines together do not exceed box 1 is it a split.
    """
    if not _in_new_york(w.box_15_state, w.employer_state):
        return 0.0
    others = w.other_states_wages
    if others and w.box_16_state_wages and w.box_16_state_wages + others <= w.box_1_wages + 1:
        return w.box_16_state_wages
    return w.box_1_wages


def _1042s_from_document(f: "Form1042SExtracted") -> Form1042SData:
    return Form1042SData(
        box_1_income_code=f.income_code,
        box_2_gross_income=f.gross_income,
        box_3a_exemption_code=f.exemption_code,
        box_3b_tax_rate=f.exemption_rate,
        # Box 10 is the credit the filer may claim: 7a plus tax withheld by other
        # agents, minus overwithheld tax already repaid.
        box_7a_fed_withheld=f.total_withholding_credit or f.fed_withheld,
        chapter_indicator=f.chapter_indicator,
        payer_state=f.withholding_agent_state,
        box_17a_state_tax=f.state_tax_withheld,
    )


def _in_new_york(*states: str) -> bool:
    """Whether a paper's first named state is New York. One that names no state counts
    as New York: the only state return QuadTax prepares is for people who were there."""
    return next((s for s in (state.strip().upper() for state in states) if s), "NY") == "NY"


def _fica_employers(w2s: List["W2Extracted"]) -> List[FicaEmployer]:
    """Employers that withheld Social Security or Medicare tax, two W-2s of one added up."""
    found: Dict[Tuple[str, str], FicaEmployer] = {}
    for w in w2s:
        if w.box_4_ss_withheld + w.box_6_medicare_withheld <= 0:
            continue
        key = (w.employer_ein, "" if w.employer_ein else w.employer_name.upper())
        job = found.setdefault(
            key, FicaEmployer(name=w.employer_name, ein=w.employer_ein, address=w.employer_address)
        )
        job.ss_withheld += w.box_4_ss_withheld
        job.medicare_withheld += w.box_6_medicare_withheld
    return list(found.values())


class IncomeAgent:
    """LLM-powered agent for income classification."""

    def __init__(self, llm_client: Any = None, secondary_llm_client: Any = None):
        self.llm_client = llm_client
        self.secondary_llm_client = secondary_llm_client

    def _parse(self, schema, system_prompt: str, user_text: str):
        cache_key = _extraction_cache.make_key(schema.__name__, system_prompt, user_text)
        return _extraction_cache.get_or_call(
            cache_key,
            lambda: safe_parse(
                primary_client=self.llm_client,
                primary_model=PRIMARY_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_text},
                ],
                response_format=schema,
                secondary_client=self.secondary_llm_client,
                secondary_model=SECONDARY_MODEL if self.secondary_llm_client else None,
            ),
        )

    def _parse_many(self, schema, system_prompt: str, texts: List[str]) -> List[Any]:
        """Run :meth:`_parse` for every document in ``texts`` concurrently.

        Each document's extraction is independent (no document's LLM call
        depends on another's result), so this fans the per-document
        ``self._parse`` calls out across a thread pool instead of the
        original strictly-sequential ``for`` loop. The underlying OpenAI
        client is synchronous, so threads (not asyncio) are the fit here.

        Behavior is preserved exactly relative to the old sequential loop:

        * Return order always matches ``texts`` order (``executor.map``
          yields results in submission order regardless of completion
          order), so callers that zip results back against their source
          documents by index see no change.
        * Fail-fast semantics are preserved: if any document's extraction
          raises (e.g. ``ExtractionConfidenceError`` from the dual-extract
          cross-check in ``_llm_safety.safe_parse``), that exception
          propagates out of this call and no result list is returned --
          the caller never sees a partial/mixed set of successes, exactly
          as the old loop would abort on the first failing iteration
          rather than continuing with what succeeded. The one difference
          from the old loop is that, on failure, extraction for the
          *other* documents in the same batch may already have been
          kicked off (since they run concurrently rather than not being
          reached yet) -- the externally visible outcome ("fail the whole
          request") is identical.
        """
        if not texts:
            return []
        if len(texts) == 1:
            # Skip the thread-pool overhead; also keeps single-document
            # behavior byte-for-byte identical to before this change.
            return [self._parse(schema, system_prompt, texts[0])]
        with ThreadPoolExecutor(max_workers=len(texts)) as executor:
            return list(
                executor.map(lambda t: self._parse(schema, system_prompt, t), texts)
            )

    def process_income(
        self,
        w2_ocr_texts: List[str],
        form_1042s_ocr_texts: List[str],
        requires_services: bool,
        is_qualified_expense: bool,
        current_state: "ReturnStateObject",
        form_1099_ocr_texts: Optional[List[str]] = None,
        documents: Optional["OcrResult"] = None,
    ) -> "ReturnStateObject":
        """Parse documents, route 1042-S to ECI/FDAP/EXCLUDED, reconcile withholding."""
        form_1099_ocr_texts = form_1099_ocr_texts or []

        # Each of these three extraction passes loops over N independent
        # documents of the same kind (N W-2s, N 1042-S's, N 1099s). No
        # document's LLM extraction depends on another's result, so
        # _parse_many fans the per-document calls out across a thread pool
        # rather than making them one-at-a-time. The three passes themselves
        # still run in sequence (W-2s, then 1042-S's, then 1099s) since that
        # ordering was never the bottleneck and preserving it keeps this
        # change minimal.
        parsed_w2s: List[W2Data] = self._parse_many(
            W2Data,
            "You are a precise W-2 OCR parser. Extract the requested fields.",
            [f"W-2 OCR Text:\n{w2_text}" for w2_text in w2_ocr_texts],
        )

        parsed_1042s: List[Form1042SData] = self._parse_many(
            Form1042SData,
            "You are a precise 1042-S OCR parser. Extract the requested fields. "
            "Chapter indicator: return 3 for standard NRA withholding, 4 for FATCA.",
            [f"1042-S OCR Text:\n{f_text}" for f_text in form_1042s_ocr_texts],
        )

        parsed_1099s: List[Form1099Data] = self._parse_many(
            Form1099Data,
            "You are a precise 1099 OCR parser. Identify the form kind "
            "(INT/DIV/B/MISC) and extract the gross amount and box 4 "
            "federal income tax withheld.",
            [f"1099 OCR Text:\n{f_text}" for f_text in form_1099_ocr_texts],
        )

        if documents is not None:
            parsed_w2s.extend(_w2_from_document(w) for w in documents.w2s)
            parsed_1042s.extend(_1042s_from_document(f) for f in documents.form_1042s)
            parsed_1099s.extend(
                Form1099Data(
                    form_kind=f.form_kind,
                    gross_amount=f.gross_amount,
                    fed_withholding=f.fed_withholding,
                )
                for f in documents.form_1099s
            )

        # --- W-2 aggregation ----------------------------------------------
        total_w2_wages = sum(w2.box_1_wages for w2 in parsed_w2s)

        # --- 1042-S routing -----------------------------------------------
        mapper = IncomeCodeMapper()
        total_1042s_gross = 0.0
        routed_eci = 0.0
        routed_fdap = 0.0
        routed_excluded = 0.0
        scholarship_eci = ny_scholarship = 0.0
        pay_1042s = ny_pay_1042s = school_treaty_exempt = school_treaty_exempt_pay = 0.0
        exempt_interest = 0.0
        fdap_by_type = {"dividends": 0.0, "interest": 0.0, "royalties": 0.0, "other": 0.0}

        for entry in parsed_1042s:
            total_1042s_gross += entry.box_2_gross_income
            try:
                result = mapper.route_1042s_income(
                    income_code=entry.box_1_income_code,
                    gross_amount=entry.box_2_gross_income,
                    requires_services=requires_services,
                    is_qualified_expense=is_qualified_expense,
                    visa_type=current_state.residency.visa_type or "F-1",
                )
            except ValueError:
                current_state.requires_human_review.append(
                    "We could not read the income code (box 1) of a Form 1042-S for "
                    f"${entry.box_2_gross_income:,.2f}, or do not know it. Go back and correct it "
                    "from your paper. If you go on, we tax this income at 30%, which may be too much."
                )
                result = {
                    "category": "FDAP", "bucket": "other", "taxable_amount": entry.box_2_gross_income
                }
            amount = result["taxable_amount"]
            exemption = entry.box_3a_exemption_code.lstrip("0")
            if exemption == "4":
                school_treaty_exempt += amount
                if result["bucket"] == "compensation":
                    school_treaty_exempt_pay += amount
            if result["category"] == "FDAP" and exemption in _EXEMPT_BY_LAW:
                # The payer reports it, but the law itself makes it tax-free for nonresidents.
                if result["bucket"] == "interest":
                    exempt_interest += amount
                continue
            if result["category"] == "ECI":
                routed_eci += amount
                ny_amount = amount if _in_new_york(entry.payer_state) else 0.0
                if result["bucket"] == "scholarship":
                    scholarship_eci += amount
                    ny_scholarship += ny_amount
                else:
                    pay_1042s += amount
                    ny_pay_1042s += ny_amount
            elif result["category"] == "FDAP":
                routed_fdap += amount
                fdap_by_type[result["bucket"]] += amount
            elif entry.box_1_income_code in (22, 29):
                exempt_interest += entry.box_2_gross_income
            elif entry.box_1_income_code == 16:
                routed_excluded += entry.box_2_gross_income

        # --- 1099 routing -------------------------------------------------
        for entry_1099 in parsed_1099s:
            kind, amount = entry_1099.form_kind.upper(), entry_1099.gross_amount
            if kind == "INT":
                # Bank interest: exempt for nonresidents, §871(i)(2)(A).
                exempt_interest += amount
            elif kind == "DIV":
                routed_fdap += amount
                fdap_by_type["dividends"] += amount
            elif amount > 0:
                current_state.requires_human_review.append(
                    f"Form 1099-{kind or '?'} income of ${amount:,.2f} (stock sales, freelance "
                    "or other income) is not supported by QuadTax. A tax professional should "
                    "add it to this return."
                )
        if exempt_interest > 0:
            current_state.notices.append(
                f"US bank interest of ${exempt_interest:,.2f} is tax-free for nonresidents "
                "(IRC §871(i)), so it does not appear on your return."
            )

        # --- Withholding reconciliation -----------------------------------
        report = reconcile(
            w2s=[
                W2Entry(
                    box_1_wages=w.box_1_wages,
                    box_2_fed_withholding=w.box_2_fed_withholding,
                    box_4_ss_withheld=w.box_4_ss_withheld,
                    box_6_medicare_withheld=w.box_6_medicare_withheld,
                    box_17_state_income_tax=w.box_17_state_income_tax,
                    box_19_local_income_tax=w.box_19_local_income_tax,
                    box_18_local_wages=w.box_18_local_wages,
                    box_20_locality_name=w.box_20_locality_name,
                    box_15_state=w.box_15_state,
                    other_states_tax=w.other_states_tax,
                )
                for w in parsed_w2s
            ],
            f1042s=[
                Form1042SEntry(
                    box_1_income_code=e.box_1_income_code,
                    box_2_gross_income=e.box_2_gross_income,
                    box_7a_fed_withheld=e.box_7a_fed_withheld,
                    chapter_indicator=e.chapter_indicator,
                    box_17a_state_tax=e.box_17a_state_tax,
                    ny_payer=_in_new_york(e.payer_state),
                )
                for e in parsed_1042s
            ],
            f1099s=[
                Form1099Entry(
                    form_kind=e.form_kind,
                    gross_amount=e.gross_amount,
                    fed_withholding=e.fed_withholding,
                )
                for e in parsed_1099s
            ],
            estimated_payments=(
                [current_state.extras.estimated_federal_payment_amount]
                if current_state.extras.made_estimated_federal_payments
                else []
            ),
        )

        # --- State mutation ----------------------------------------------
        current_state.income.total_w2_wages = total_w2_wages
        current_state.income.total_1042s_gross = total_1042s_gross
        current_state.income.eci_taxable_total = total_w2_wages + routed_eci
        current_state.income.fdap_taxable_total = routed_fdap
        current_state.income.exempt_scholarship_total = routed_excluded
        current_state.income.scholarship_eci_total = scholarship_eci
        current_state.income.school_treaty_exempt = school_treaty_exempt
        current_state.income.school_treaty_exempt_pay = school_treaty_exempt_pay
        current_state.income.pay_1042s_total = pay_1042s
        current_state.income.ny_pay_1042s = ny_pay_1042s
        current_state.income.ny_scholarship = ny_scholarship
        current_state.income.ny_w2_wages = sum(map(_ny_wages, parsed_w2s))
        current_state.income.fdap_by_type = fdap_by_type
        current_state.income.exempt_interest_total = exempt_interest
        if documents is not None and documents.w2s:
            main_job = max(documents.w2s, key=lambda w: w.box_1_wages)
            current_state.income.employer_name = (
                current_state.income.employer_name or main_job.employer_name
            )
            current_state.income.employer_ein = (
                current_state.income.employer_ein or main_job.employer_ein
            )
            current_state.income.employer_address = main_job.employer_address
            current_state.income.fica_employers = _fica_employers(documents.w2s)
        states = {state.strip().upper() for w in parsed_w2s for state in (w.box_15_state, *w.other_states)}
        for code in sorted(states - {"", "NY"}):
            if code not in _NO_INCOME_TAX_STATES:
                current_state.notices.append(
                    f"Your W-2 shows wages in {code}. You may also need a {code} state return, "
                    "which QuadTax does not prepare."
                )

        current_state.income.total_w2_withholding = float(report.federal_w2)
        current_state.income.total_1042s_withholding = float(
            report.federal_1042s_ch3 + report.federal_1042s_ch4
        )
        current_state.income.raw_ss_withheld = float(report.ss_withheld_w2)
        current_state.income.raw_medicare_withheld = float(report.medicare_withheld_w2)

        # Expose the full reconciliation report on the state for later layers.
        current_state.withholding_report = report.to_dict_floats()

        current_state.mark_layer_complete("L3")
        return current_state
