"""L4 Treaty Agent — maps income descriptions to treaty categories.

The agent has two responsibilities:

1. Use the LLM as a *classifier* — turn the filer's free-text income description
   (e.g. "PhD teaching assistant", "research stipend", "campus barista") into
   one of the closed-set treaty categories defined in
   :data:`~src.functions.treaty_schema.TreatyCategory`.
2. Hand the classification + income totals to the deterministic
   :class:`~src.functions.treaty_evaluator.TreatyEvaluator`, which iterates
   every applicable article for the country and returns a list of
   :class:`~src.functions.treaty_schema.AppliedTreatyBenefit` objects.

The agent does NOT decide which articles apply, which year caps bite, or
what amounts are exempt — those are deterministic.

The API never uses the LLM here: it takes no free-text description, and it gives the
agent no client. Which treaty category applies follows directly from facts the engine
already holds — scholarship vs. compensation dollars from L3 and the filer's visa
category. Only a caller in Python can pass both. Both kinds of income are
always evaluated: a Chinese PhD student with a fellowship AND campus wages gets
Article 20(b) on the first and 20(c) on the second.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Literal, Optional

from pydantic import BaseModel, Field

from src.agents._llm_cache import LLMExtractionCache
from src.agents._llm_safety import safe_parse
from src.database.countries import country_name
from src.functions.code_mapper import FJMQ_VISAS
from src.functions.tax_math import round_dollar
from src.functions.travel_days import parse_date
from src.functions.treaty_evaluator import (
    TreatyEvaluator,
    teaching_period_end,
    teaching_share,
)
from src.functions.treaty_schema import AppliedTreatyBenefit, TreatyCategory, TreatyDocument
from src.llm_config import PRIMARY_MODEL, SECONDARY_MODEL

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


# Process-lifetime cache for income-description -> treaty-category
# classification. The classifier prompt is static and the result depends
# only on the filer's free-text income description, so that text alone is
# the deterministic key.
_treaty_classification_cache = LLMExtractionCache()


# Category enum exposed to the LLM. Mirrors :data:`TreatyCategory` minus the
# states we never expect the model to produce (e.g. "pension_annuity" for a
# student-focused intake flow). Re-exported here so we can evolve the LLM
# enum independently of the database schema if needed.
LLMTreatyCategory = Literal[
    "scholarship_fellowship",
    "student_personal_services",
    "apprentice_trainee",
    "teaching_research",
    "independent_personal_services",
    "dependent_personal_services",
    "foreign_source_remittance",
    "none",
]


class TreatyCategoryMapping(BaseModel):
    """Schema forcing the LLM to emit a single valid treaty category."""

    mapped_category: LLMTreatyCategory = Field(
        description=(
            "The closed-set treaty category that best matches the filer's income "
            "description. Use 'student_personal_services' for student wages, "
            "'teaching_research' for visiting professors/researchers, "
            "'scholarship_fellowship' for fellowship/stipend grants, "
            "'foreign_source_remittance' when the support comes from outside the US, "
            "and 'none' when no treaty category fits."
        )
    )


class TreatyAgent:
    """LLM-powered classifier + deterministic treaty applicator."""

    def __init__(self, llm_client: Any = None, secondary_llm_client: Any = None):
        self.llm_client = llm_client
        self.secondary_llm_client = secondary_llm_client

    # ------------------------------------------------------------------
    # LLM classification
    # ------------------------------------------------------------------

    def _classify_income_description(self, income_description: str) -> LLMTreatyCategory:
        system_prompt = (
            "You are a tax-treaty classifier for the IRS Form 1040-NR. "
            "Pick exactly one category from the closed set. "
            "Use 'student_personal_services' for wages a student earns from US sources. "
            "Use 'teaching_research' for visiting professors/researchers. "
            "Use 'scholarship_fellowship' for fellowship or scholarship grant income. "
            "Use 'foreign_source_remittance' when the income comes from outside the US. "
            "Return 'none' if no treaty category fits."
        )
        cache_key = _treaty_classification_cache.make_key(income_description)

        def _call() -> LLMTreatyCategory:
            result = safe_parse(
                primary_client=self.llm_client,
                primary_model=PRIMARY_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Income description:\n{income_description}"},
                ],
                response_format=TreatyCategoryMapping,
                secondary_client=self.secondary_llm_client,
                secondary_model=SECONDARY_MODEL if self.secondary_llm_client else None,
            )
            return result.mapped_category

        return _treaty_classification_cache.get_or_call(cache_key, _call)

    # ------------------------------------------------------------------
    # State mutation
    # ------------------------------------------------------------------

    @staticmethod
    def _category_from_visa(state: "ReturnStateObject") -> LLMTreatyCategory:
        """Treaty category for the filer's compensation, from their visa alone."""
        subtype = state.residency.visa_subtype
        if subtype == "teacher_researcher":
            return "teaching_research"
        if subtype == "trainee":
            return "apprentice_trainee"
        if _visa(state) in FJMQ_VISAS:
            return "student_personal_services"
        return "none"

    @staticmethod
    def _gross_by_category(
        compensation_category: LLMTreatyCategory,
        iso2: str,
        state: "ReturnStateObject",
    ) -> Dict[TreatyCategory, float]:
        """Split the filer's income into the per-category gross the evaluator needs."""
        income = state.income
        scholarship = float(income.scholarship_eci_total)
        compensation = max(0.0, float(income.eci_taxable_total) - scholarship)

        gross: Dict[TreatyCategory, float] = {}
        if scholarship > 0:
            gross["scholarship_fellowship"] = scholarship
        elif compensation_category == "scholarship_fellowship":
            gross["scholarship_fellowship"] = float(income.fdap_taxable_total)

        if compensation_category == "foreign_source_remittance":
            gross["foreign_source_remittance"] = compensation + float(income.fdap_taxable_total)
        elif compensation_category not in {"none", "scholarship_fellowship"}:
            gross[compensation_category] = compensation  # type: ignore[index]

        # India Art. 21(2) is a deduction against ALL effectively connected
        # income, so a student with only a taxable scholarship qualifies too.
        if iso2 == "IN" and _visa(state) in FJMQ_VISAS and (
            compensation_category in {"student_personal_services", "scholarship_fellowship"}
        ):
            gross["student_personal_services"] = float(income.eci_taxable_total)
        return gross

    @staticmethod
    def _is_us_source_map(
        gross: Dict[TreatyCategory, float],
    ) -> Dict[TreatyCategory, Optional[bool]]:
        """Everything on a W-2 or 1042-S is US-source; only remittances are not.

        This matters for articles limited to foreign-source grants (India 21(1),
        Germany 20(2), Pakistan XIII(1)): a scholarship reported on a 1042-S must
        never be exempted by them.
        """
        return {category: category != "foreign_source_remittance" for category in gross}

    def process_treaties(
        self,
        tax_residence_country: str,
        income_description: str,
        current_state: "ReturnStateObject",
    ) -> "ReturnStateObject":
        """Classify the filer's income and apply every matching treaty article.

        Args:
            tax_residence_country: ISO2 code (preferred) or country name. Country
                names map to ISO2 via a hand-maintained alias map.
            income_description: Free-text description of the filer's primary income.
            current_state: Mutable :class:`ReturnStateObject`.

        Returns:
            ``current_state`` with ``TreatyState`` mutated and ``L4`` marked complete.
            Resident aliens short-circuit and the layer is marked ``L4_Skipped``
            unless an article carries the saving-clause exception (then the
            evaluator still runs).
        """
        evaluator = TreatyEvaluator(tax_year=current_state.tax_year)
        iso2 = _resolve_country_to_iso2(tax_residence_country)
        self._set_dividend_rate(evaluator.country(iso2) if iso2 else None, current_state)

        # Resident aliens: only run the evaluator when the country has at least
        # one saving-clause-exception article. Otherwise short-circuit.
        if current_state.residency.status == "resident_alien":
            country_doc = evaluator.country(iso2) if iso2 else None
            has_exception = bool(
                country_doc
                and any(a.saving_clause_exception for a in country_doc.articles)
            )
            if not has_exception:
                current_state.mark_layer_complete("L4_Skipped")
                return current_state

        if iso2 is None:
            current_state.mark_layer_complete("L4_Skipped")
            return current_state

        if income_description.strip():
            category = self._classify_income_description(income_description)
        else:
            category = self._category_from_visa(current_state)

        gross_by_category = self._gross_by_category(category, iso2, current_state)
        if gross_by_category.get("teaching_research"):
            gross_by_category["teaching_research"] = self._teacher_pay_in_treaty_period(
                evaluator, iso2, gross_by_category["teaching_research"], current_state
            )
        if _visa(current_state) == "H-1B" and evaluator.teaching_article(iso2):
            current_state.notices.append(
                f"Do you teach or do research at a university? The US-{country_name(iso2)} treaty "
                "may then make your pay tax-free for a limited time. QuadTax applies that rule "
                "only on a J-1 visa, so ask your payroll office."
            )
        if not any(gross_by_category.values()):
            current_state.mark_layer_complete("L4")
            return current_state

        benefits = evaluator.evaluate(
            country=iso2,
            visa_type=_visa(current_state) or "F-1",
            residency_status=current_state.residency.status,
            years_since_arrival=current_state.residency.years_in_exempt_status,
            gross_by_category=gross_by_category,
            is_us_source_by_category=self._is_us_source_map(gross_by_category),
        )

        self._mutate_state(current_state, iso2, benefits)
        current_state.mark_layer_complete("L4")
        return current_state

    @staticmethod
    def _set_dividend_rate(doc: Optional[TreatyDocument], state: "ReturnStateObject") -> None:
        """Treaty rate on dividends. Without one the 30% of IRC §871(a) stays."""
        state.treaty.dividend_rate = (
            doc.dividend_rate
            if doc and doc.treaty_in_force and state.residency.status == "nonresident_alien"
            else None
        )

    @staticmethod
    def _teacher_pay_in_treaty_period(
        evaluator: TreatyEvaluator, iso2: str, pay: float, state: "ReturnStateObject"
    ) -> float:
        """The part of a professor's or researcher's pay that the treaty article covers.

        Says in plain words why, whenever that is not all of it.
        """
        facts, say = state.teaching, state.notices.append
        article = evaluator.teaching_article(iso2)
        country = country_name(iso2)
        if article is None:
            if evaluator.country(iso2) is not None:
                say(
                    f"The US-{country} treaty has no tax-free rule for the pay of professors "
                    "and researchers, so your pay is taxed."
                )
            return 0.0
        rule = f"Article {article.article_id} of the US-{country} treaty"
        work = "teaching" if article.teaching_only else "teaching or research"
        if not facts.qualifies:
            say(
                f"{rule} makes pay tax-free only for {work} at a university, school or research "
                f"institute, by someone who lived in {country} right before the stay. You said "
                "that is not your case, so your pay is taxed."
            )
            return 0.0
        if facts.used_treaty_before:
            state.requires_human_review.append(
                f"You used a tax treaty on an earlier US stay. {rule} may then be shorter or not "
                "available at all, so we taxed your pay in full. Ask your payroll office or a tax "
                "professional before you mail this return: you may owe less."
            )
            return 0.0
        start, end = parse_date(facts.start_date), parse_date(facts.end_date)
        if start is None or end is None:
            return 0.0

        share = teaching_share(article, start, end, state.tax_year)
        last_day = teaching_period_end(article, start)
        ended = f"{last_day:%B} {last_day.day}, {last_day.year}"
        if share >= 1:
            return pay
        if end > last_day and article.lost_if_longer:
            say(
                f"You plan to stay longer than {article.max_year_cap} years. {rule} then gives "
                "no tax-free pay at all, from the first day, so your pay is taxed. Did an earlier "
                "return use this article? Then correct it with Form 1040-X."
            )
            return 0.0
        if share <= 0:
            say(
                f"{rule} makes {work} pay tax-free for {article.max_year_cap} years. Yours ended "
                f"on {ended}, so your pay is taxed."
            )
            return 0.0
        by_employer = float(state.income.school_treaty_exempt_pay)
        if 0 < by_employer < pay:
            exempt, how = by_employer, "as your Form 1042-S shows"
        else:
            exempt, how = pay * share, (
                "counting your pay evenly over the days. Compare that with your pay stubs"
            )
        say(
            f"Your {article.max_year_cap} tax-free years under {rule} ended on {ended}. "
            f"${round_dollar(exempt):,} of your ${round_dollar(pay):,} pay is tax-free, {how}."
        )
        return exempt

    @staticmethod
    def _mutate_state(
        state: "ReturnStateObject",
        iso2: str,
        benefits: list[AppliedTreatyBenefit],
    ) -> None:
        state.treaty.applied_benefits = [b.model_dump() for b in benefits]
        state.treaty.country = iso2
        if not benefits:
            state.treaty.is_eligible = False
            state.treaty.article_number = None
            state.treaty.exempt_amount_applied = 0.0
            state.treaty.applied_to_category = None
            state.treaty.requires_form_8833 = False
            return

        primary = max(benefits, key=lambda b: b.exempt_amount)
        any_8833 = any(b.requires_form_8833 for b in benefits)

        # ``exempt_amount_applied`` is the total income EXEMPTED by treaty (drives
        # 1040-NR line 1k and Schedule OI Item L). India Article 21(2) is a
        # standard-DEDUCTION equivalent, not an income exemption — it must NOT
        # be summed here or it would wrongly appear as exempt wages on the form.
        total = sum(
            b.exempt_amount
            for b in benefits
            if not _is_india_standard_deduction(b)
        )

        state.treaty.is_eligible = True
        state.treaty.article_number = primary.article_id
        state.treaty.exempt_amount_applied = total
        state.treaty.applied_to_category = primary.category
        state.treaty.requires_form_8833 = any_8833

        if any_8833 and "8833" not in state.forms_required:
            state.forms_required.append("8833")


def _visa(state: "ReturnStateObject") -> str:
    """The filer's real visa. L1 clears ``exempt_visa_type`` once the exempt window ends."""
    return state.residency.visa_type or state.residency.exempt_visa_type or ""


def _is_india_standard_deduction(benefit: AppliedTreatyBenefit) -> bool:
    """True for the India Art 21(2) benefit — a deduction, not an income exemption."""
    return benefit.country_iso2 == "IN" and benefit.article_id == "21(2)"


# ---------------------------------------------------------------------------
# Country name → ISO2 alias resolver
# ---------------------------------------------------------------------------

# A pragmatic hand-maintained map. The Pub-901-derived treaties database keys
# on ISO2. The intake form may emit either a name or an ISO2. We accept either.
_NAME_TO_ISO2: Dict[str, str] = {
    "china": "CN",
    "china (people's republic of)": "CN",
    "prc": "CN",
    "india": "IN",
    "korea": "KR",
    "korea, republic of": "KR",
    "south korea": "KR",
    "germany": "DE",
    "united kingdom": "GB",
    "uk": "GB",
    "great britain": "GB",
    "canada": "CA",
    "pakistan": "PK",
    "japan": "JP",
    "mexico": "MX",
    "spain": "ES",
    "france": "FR",
    "indonesia": "ID",
    "netherlands": "NL",
    "bangladesh": "BD",
    "belgium": "BE",
    "bulgaria": "BG",
    "cyprus": "CY",
    "czech republic": "CZ",
    "czechia": "CZ",
    "denmark": "DK",
    "egypt": "EG",
    "estonia": "EE",
    "greece": "GR",
    "iceland": "IS",
    "israel": "IL",
    "jamaica": "JM",
    "kazakhstan": "KZ",
    "latvia": "LV",
    "lithuania": "LT",
    "morocco": "MA",
    "malta": "MT",
    "norway": "NO",
    "philippines": "PH",
    "poland": "PL",
    "portugal": "PT",
    "romania": "RO",
    "slovakia": "SK",
    "slovak republic": "SK",
    "slovenia": "SI",
    "sri lanka": "LK",
    "thailand": "TH",
    "trinidad and tobago": "TT",
    "trinidad": "TT",
    "tunisia": "TN",
    "ukraine": "UA",
    "venezuela": "VE",
    "australia": "AU",
    "austria": "AT",
    "switzerland": "CH",
    "finland": "FI",
    "ireland": "IE",
    "italy": "IT",
    "luxembourg": "LU",
    "new zealand": "NZ",
    "sweden": "SE",
    "turkey": "TR",
    "south africa": "ZA",
    "barbados": "BB",
    "armenia": "AM",
    "azerbaijan": "AZ",
    "belarus": "BY",
    "georgia": "GE",
    "kyrgyzstan": "KG",
    "moldova": "MD",
    "tajikistan": "TJ",
    "turkmenistan": "TM",
    "uzbekistan": "UZ",
    "hungary": "HU",
    "russia": "RU",
    "russian federation": "RU",
}


def _resolve_country_to_iso2(country: str) -> Optional[str]:
    """Return an ISO2 code for ``country`` or None if unknown."""
    if not country:
        return None
    if len(country) == 2 and country.isalpha():
        return country.upper()
    return _NAME_TO_ISO2.get(country.strip().lower())
