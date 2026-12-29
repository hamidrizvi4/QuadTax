"""Intake payload schema.

Defines the full set of fields the client collects from the filer and posts
to the API. The same Pydantic model drives both:

    1. The FastAPI request body validation (and therefore the auto-generated
       OpenAPI schema the client codegens TypeScript from), and
    2. The :class:`MCQRouter` which projects the intake into the initial
       :class:`ReturnStateObject` before the L1-L9 pipeline runs.

Keeping these together kills the previous hand-rolled-interface drift between
``nra-tax-client/src/store/taxStore.ts`` and the engine.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

FilingStatus = Literal["single", "mfs", "qss"]


class IntakeIdentity(BaseModel):
    """Demographic, identifier, and address fields."""

    model_config = ConfigDict(extra="forbid")

    first_name: str = ""
    middle_initial: str = ""
    last_name: str = ""
    suffix: str = ""
    date_of_birth: Optional[str] = Field(
        default=None, description="ISO date (YYYY-MM-DD)."
    )

    ssn: str = Field(default="", description="9 digits, no dashes. Empty if no SSN.")
    itin: str = Field(default="", description="9 digits, no dashes. Empty if no ITIN.")

    @field_validator("ssn", "itin", "spouse_ssn_or_itin")
    @classmethod
    def _nine_digits(cls, value: str) -> str:
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) not in (0, 9):
            raise ValueError("An SSN or ITIN has 9 digits. Check the number.")
        return digits

    country_of_citizenship: str = Field(default="", description="ISO2 country code.")
    country_of_tax_residence: str = Field(default="", description="ISO2 country code.")
    passport_number: str = ""
    passport_country: str = Field(default="", description="ISO2 country code.")
    # Only printed on Form W-7 (filers without SSN and ITIN).
    country_of_birth: str = Field(default="", description="ISO2 country code.")
    sex: Literal["", "M", "F"] = ""
    passport_expiration: str = Field(default="", description="ISO date (YYYY-MM-DD).")
    visa_number: str = Field(default="", description="Number printed in red on the visa.")
    visa_expiration: str = Field(default="", description="ISO date (YYYY-MM-DD).")

    us_address_line1: str = ""
    us_address_line2: str = ""
    us_city: str = ""
    us_state: str = ""
    us_zip: str = ""

    foreign_address_line1: str = ""
    foreign_address_line2: str = ""
    foreign_city: str = ""
    foreign_state_province: str = ""
    foreign_country: str = ""
    foreign_postal_code: str = ""

    occupation: str = "Student"
    daytime_phone: str = ""
    email: str = ""

    filing_status: FilingStatus = "single"
    spouse_first_name: str = ""
    spouse_last_name: str = ""
    spouse_ssn_or_itin: str = ""


class IntakeStay(BaseModel):
    """One stay in the US."""

    model_config = ConfigDict(extra="forbid")

    entry_date: str = Field(description="ISO date the filer entered the US.")
    exit_date: Optional[str] = Field(
        default=None, description="ISO date the filer left; null while still in the US."
    )


class IntakeResidency(BaseModel):
    """Residency / visa context."""

    model_config = ConfigDict(extra="forbid")

    tax_year: int = Field(default=2025, ge=2024)
    visa_type: str = Field(default="F-1")
    visa_subtype: Literal["student", "teacher_researcher", "trainee", "other"] = "student"
    first_us_arrival_year: int = Field(default=2024, ge=1900)
    travel: List[IntakeStay] = Field(
        default_factory=list,
        description=(
            "US stays covering the tax year and the two years before it. When "
            "present, days are counted from these dates and no LLM is used."
        ),
    )
    prior_us_visa_history: List[str] = Field(
        default_factory=list,
        description=(
            "ISO date strings or 'YYYY' for each prior visa entry. Used to "
            "compute the cumulative 5-year exempt window."
        ),
    )
    prior_year_residency_status: Literal["nonresident_alien", "resident_alien", "none"] = "none"
    first_us_entry_date: Optional[str] = Field(
        default=None,
        description=(
            "ISO date of the filer's first-ever US entry. Only used for "
            "arrival-year dual-status detection when first_us_arrival_year "
            "== tax_year (i.e. this is genuinely their first year here)."
        ),
    )
    is_still_in_us: bool = Field(
        default=True,
        description="False if the filer left the US before the end of the tax year.",
    )
    intended_departure_date: Optional[str] = Field(
        default=None,
        description=(
            "ISO date the filer left (or intends to leave) the US, when "
            "is_still_in_us is False. Used for departure-year dual-status "
            "detection."
        ),
    )


class IntakeIncome(BaseModel):
    """Income context the LLM-OCR alone can't supply."""

    model_config = ConfigDict(extra="forbid")

    income_description: str = Field(
        default="",
        description=(
            "Free-text description of the filer's primary income source. "
            "Drives the L4 LLM treaty-category classifier."
        ),
    )
    requires_services: bool = Field(
        default=False,
        description="True if the filer's grant required services (drives Code 16 routing).",
    )
    is_qualified_expense: bool = Field(
        default=False,
        description="True if a scholarship is for tuition/fees only (§117 exclusion).",
    )
    prior_months_treaty_claimed: Optional[int] = Field(
        default=None,
        ge=0,
        description="Months in earlier years this treaty benefit was claimed (Schedule OI L(1)(c)).",
    )
    prior_year_treaty_claim_total: float = Field(
        default=0.0,
        ge=0.0,
        description=(
            "Display-only prior-year treaty exempt amount (Schedule OI's "
            "TY2025 Item L column (c) actually asks for a number of "
            "months, not a dollar figure — see TreatyState."
            "prior_year_treaty_claim_total for detail; this value never "
            "reaches the AcroForm)."
        ),
    )


class IntakeNYContext(BaseModel):
    """NY-specific MCQ answers (set to None to skip the NY pipeline)."""

    model_config = ConfigDict(extra="forbid")

    days_in_ny: int = Field(default=0, ge=0, le=366)
    has_permanent_abode_in_ny: bool = False
    abode_months_in_year: int = Field(default=0, ge=0, le=12)
    is_student_dorm: bool = True
    domiciled_in_ny: bool = False
    moved_into_ny_mid_year: bool = False
    moved_out_of_ny_mid_year: bool = False
    nyc_address: bool = False
    yonkers_address: bool = False
    ny_work_days: int = Field(default=0, ge=0, le=366)
    total_work_days: int = Field(default=0, ge=0, le=366)
    employer_in_ny: bool = True
    institution_1042s_in_ny: bool = True


class IntakeFICA(BaseModel):
    """FICA-refund-claim context (Form 843 path)."""

    model_config = ConfigDict(extra="forbid")

    employer_attempted_refund: bool = Field(
        default=False,
        description="True if the employer was asked to refund FICA and refused.",
    )
    has_form_8316: bool = Field(
        default=False,
        description="True if the employer-refusal Form 8316 is in hand.",
    )
    employer_name: str = ""
    employer_ein: str = ""


class IntakeBanking(BaseModel):
    """Direct-deposit routing info for federal refunds."""

    model_config = ConfigDict(extra="forbid")

    routing_number: str = Field(default="", description="9-digit routing number.")
    account_number: str = ""
    account_type: Literal["checking", "savings", ""] = ""

    @field_validator("routing_number")
    @classmethod
    def _aba_checksum(cls, value: str) -> str:
        """A typo here would send the refund to a stranger's bank."""
        digits = "".join(c for c in value if c.isdigit())
        if not digits:
            return ""
        weights = (3, 7, 1) * 3
        if len(digits) != 9 or sum(int(d) * w for d, w in zip(digits, weights)) % 10:
            raise ValueError("This is not a valid US routing number. Check the 9 digits.")
        return digits


class IntakeElections(BaseModel):
    """Tax elections / disclosures the user has previously made."""

    model_config = ConfigDict(extra="forbid")

    section_6013g_election: bool = Field(
        default=False,
        description="§6013(g): NRA spouse of US person elected to be treated as resident.",
    )
    section_6013h_election: bool = False
    section_871d_election: bool = Field(
        default=False,
        description="§871(d): real-property income treated as ECI.",
    )
    large_foreign_gifts_over_100k: bool = False
    closer_connection_exception_claimed: bool = False


class IntakeExtras(BaseModel):
    """Miscellaneous intake answers from the frontend's "extras" step."""

    model_config = ConfigDict(extra="forbid")

    is_full_time_student: bool = False
    is_degree_candidate: bool = False
    is_opt_cpt: bool = False
    had_digital_assets: bool = False
    can_be_claimed_as_dependent: bool = False
    charitable_cash_gifts: float = Field(default=0.0, ge=0.0)
    was_married_on_last_day: bool = False
    made_estimated_federal_payments: bool = False
    estimated_federal_payment_amount: float = Field(default=0.0, ge=0.0)
    made_estimated_state_payments: bool = False
    filed_federal_extension: bool = False
    filed_previous_federal_return: bool = Field(
        default=False,
        description="Schedule OI Item I — filed a 1040 in the prior tax year.",
    )
    previous_return_year: Optional[int] = None
    previous_return_type: str = ""


class IntakeSchool(BaseModel):
    """School or exchange program, as printed on the I-20 / DS-2019 (Form 8843)."""

    model_config = ConfigDict(extra="forbid")

    name: str = ""
    address: str = Field(default="", description="One line: street, city, state ZIP.")
    phone: str = ""
    director_name: str = ""
    director_address: str = Field(default="", description="Blank = same as the school's.")
    director_phone: str = ""
    is_undergraduate: bool = False
    length_of_stay: str = Field(default="", description="Program length, e.g. '24 months'.")


class IntakeDeclarations(BaseModel):
    """Yes/No statements printed on Schedule OI and Form 8843. Null = not asked."""

    model_config = ConfigDict(extra="forbid")

    ever_us_citizen: Optional[bool] = None
    ever_green_card_holder: Optional[bool] = None
    applied_for_green_card: Optional[bool] = None
    changed_visa_status: Optional[bool] = None
    visa_change_details: str = ""
    treaty_income_taxed_abroad: Optional[bool] = None
    foreign_financial_account: Optional[bool] = Field(
        default=None, description="Form IT-203 item D1: any financial account outside the US."
    )


class IntakePayload(BaseModel):
    """Top-level intake payload — POSTed to /api/v1/submit."""

    model_config = ConfigDict(extra="forbid")

    identity: IntakeIdentity
    residency: IntakeResidency
    income: IntakeIncome
    ny: Optional[IntakeNYContext] = Field(
        default=None,
        description="Set to a populated object when the filer has any NY footprint.",
    )
    fica: IntakeFICA = Field(default_factory=IntakeFICA)
    banking: IntakeBanking = Field(default_factory=IntakeBanking)
    elections: IntakeElections = Field(default_factory=IntakeElections)
    extras: IntakeExtras = Field(default_factory=IntakeExtras)
    school: IntakeSchool = Field(default_factory=IntakeSchool)
    declarations: IntakeDeclarations = Field(default_factory=IntakeDeclarations)
