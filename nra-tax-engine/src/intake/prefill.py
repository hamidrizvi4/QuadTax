"""Turns extracted documents into a filled intake — and the short list of gaps.

This is where the filer's time is saved. Everything a document already says is
copied, with its source, and only what no document can tell us becomes a
question. The client renders :class:`DraftField` generically, so adding a
question here needs no client change.

No LLM is used: every value is a direct copy or a deterministic conversion.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple, Type, TypeVar

from pydantic import BaseModel, Field, ValidationError

from src.functions.code_mapper import FJMQ_VISAS, IncomeCodeMapper
from src.functions.letters import lost_letters
from src.functions.travel_days import gaps, parse_date, stays_from_events
from src.functions.treaty_evaluator import has_treaty, teacher_countries
from src.intake.document_extractor import I94Extracted, OcrResult
from src.intake.intake_schema import (
    IntakeIdentity,
    IntakeIncome,
    IntakeNYContext,
    IntakePayload,
    IntakeResidency,
    IntakeSchool,
    IntakeTeaching,
)

M = TypeVar("M", bound=BaseModel)

FieldKind = Literal[
    "text", "date", "country", "state", "tin", "year", "number", "yesno", "choice", "travel"
]


class Choice(BaseModel):
    label: str
    hint: str = ""
    sets: Dict[str, Any] = Field(description="Intake paths this answer writes.")


class DraftField(BaseModel):
    """One editable value."""

    path: str = Field(description="Dotted path into IntakePayload, e.g. 'identity.last_name'.")
    label: str
    kind: FieldKind = "text"
    group: str
    value: Any = None
    source: str = Field(default="", description="Document it was read from; empty = not found.")
    required: bool = False
    needs_answer: bool = Field(
        default=False,
        description="True when no document settles this: ask it before anything else.",
    )
    show_if: Dict[str, List[Any]] = Field(
        default_factory=dict,
        description="Only relevant when every path here holds one of the listed values.",
    )
    help: str = ""
    choices: List[Choice] = Field(default_factory=list)


class Statement(BaseModel):
    """A yes/no line on the forms that is "no" for almost everyone."""

    path: str
    label: str


class Draft(BaseModel):
    documents: OcrResult
    intake: IntakePayload
    fields: List[DraftField]
    statements: List[Statement]
    warnings: List[str] = Field(default_factory=list)


_YOU, _HOME, _STAY, _MONEY, _NY = "You", "Home address abroad", "Your US stay", "Income", "New York"

_CLASS_TO_VISA = {
    "F1": "F-1", "F2": "F-2", "J1": "J-1", "J2": "J-2", "M1": "M-1", "Q1": "Q-1",
    "H1B": "H-1B", "H4": "H-4", "L1A": "L-1", "L1B": "L-1", "O1": "O-1", "TN": "TN",
}


def visa_from_class(admission_class: str) -> str:
    code = re.sub(r"[^A-Z0-9]", "", (admission_class or "").upper())
    return _CLASS_TO_VISA.get(code, "")


def visa_subtype(exchange_category: str) -> str:
    """DS-2019 item 4 → treaty / exempt-window category."""
    text = (exchange_category or "").lower()
    if not text or "student" in text:
        return "student"
    if any(word in text for word in ("professor", "research", "teacher", "scholar")):
        return "teacher_researcher"
    if "trainee" in text or "intern" in text:
        return "trainee"
    return "other"


_OCCUPATION = {"student": "Student", "teacher_researcher": "Researcher", "trainee": "Trainee"}


def _split_name(name: str) -> Tuple[str, str]:
    """('First Middle', 'Last') from a W-2 / 1042-S name line."""
    name = " ".join(name.split())
    if "," in name:
        last, first = (p.strip() for p in name.split(",", 1))
        return first.title(), last.title()
    first, _, last = name.rpartition(" ")
    return first.title(), last.title()


_CITY_STATE_ZIP = re.compile(r"^(.*?)[,\s]+([A-Z]{2})\s+(\d{5}(?:-\d{4})?)")
_NYC = {"new york", "brooklyn", "bronx", "staten island", "queens", "flushing", "jamaica",
        "astoria", "long island city", "new york city", "manhattan"}


class _Values:
    """Collects path → (value, source), first document wins."""

    def __init__(self) -> None:
        self.data: Dict[str, Tuple[Any, str]] = {}

    def offer(self, path: str, value: Any, source: str) -> None:
        if value in (None, "", [], 0) or path in self.data:
            return
        if isinstance(value, str) and lost_letters(value):
            return  # a name in its own script; another paper may have it in Latin letters
        self.data[path] = (value, source)

    def section(self, name: str) -> Dict[str, Any]:
        prefix = name + "."
        return {k[len(prefix):]: v for k, (v, _) in self.data.items() if k.startswith(prefix)}

    def fill(self, model: Type[M], name: str, **more: Any) -> M:
        """The section as ``model``. A misread value it refuses is dropped, so the filer
        is asked for it."""
        try:
            return model(**self.section(name), **more)
        except ValidationError as exc:
            for error in exc.errors():
                self.data.pop(f"{name}.{error['loc'][0]}", None)
            return model(**self.section(name), **more)

    def source(self, path: str) -> str:
        return self.data.get(path, (None, ""))[1]


def _read_documents(docs: OcrResult, tax_year: int) -> _Values:
    v = _Values()
    passport, school, i94 = docs.passport, docs.school, docs.i94
    w2 = max(docs.w2s, key=lambda w: w.box_1_wages, default=None)

    if passport:
        src = "Passport"
        v.offer("identity.first_name", passport.first_name, src)
        v.offer("identity.last_name", passport.last_name, src)
        v.offer("identity.date_of_birth", passport.date_of_birth, src)
        v.offer("identity.passport_number", passport.passport_number, src)
        v.offer("identity.passport_country", passport.issuing_country, src)
        v.offer("identity.passport_expiration", passport.expiration_date, src)
        v.offer("identity.sex", passport.sex if passport.sex in ("M", "F") else "", src)
        v.offer("identity.country_of_birth", passport.nationality, src)
        v.offer("identity.country_of_citizenship", passport.nationality, src)
        v.offer("identity.foreign_address_line1", passport.home_address, src)
    if school:
        src = school.form_type or "I-20 / DS-2019"
        v.offer("identity.first_name", school.first_name.title(), src)
        v.offer("identity.last_name", school.last_name.title(), src)
        v.offer("identity.date_of_birth", school.date_of_birth, src)
        v.offer("identity.country_of_citizenship", school.country_of_citizenship, src)
        v.offer("school.name", school.school_name, src)
        v.offer("school.address", school.school_address, src)
        v.offer("school.director_name", school.official_name, src)
        v.offer("school.director_phone", school.official_phone, src)
        v.offer("school.phone", school.official_phone, src)
        v.offer(
            "school.is_undergraduate",
            bool(re.search(r"bachelor|associate|undergraduate", school.education_level, re.I)),
            src,
        )
        subtype = visa_subtype(school.exchange_category)
        v.offer("residency.visa_subtype", subtype, src)
        v.offer("identity.occupation", _OCCUPATION.get(subtype, ""), src)
        start, end = parse_date(school.program_start_date), parse_date(school.program_end_date)
        if start and end and end > start:
            v.offer("school.length_of_stay", f"{round((end - start).days / 30.4)} months", src)
            if subtype == "teacher_researcher":
                v.offer("teaching.start_date", _arrival_for(start, i94), "I-94")
                v.offer("teaching.end_date", end.isoformat(), src)
    if w2:
        src = "W-2"
        first, last = _split_name(w2.employee_name)
        v.offer("identity.first_name", first, src)
        v.offer("identity.last_name", last, src)
        tin = w2.employee_ssn_or_itin
        v.offer("identity.itin" if tin.startswith("9") else "identity.ssn", tin, src)
        if w2.employee_address and w2.employee_city:
            v.offer("identity.us_address_line1", w2.employee_address, src)
            v.offer("identity.us_address_line2", w2.employee_apt, src)
            v.offer("identity.us_city", w2.employee_city, src)
            v.offer("identity.us_state", w2.employee_state.upper(), src)
            v.offer("identity.us_zip", w2.employee_zip, src)
    for f in docs.form_1042s:
        src = "1042-S"
        first, last = _split_name(f.recipient_name)
        v.offer("identity.first_name", first, src)
        v.offer("identity.last_name", last, src)
        if "identity.ssn" not in v.data:
            tin = f.recipient_us_tin
            v.offer("identity.itin" if tin.startswith("9") else "identity.ssn", tin, src)
        # Box 13b is the recipient's country of residence for tax purposes.
        v.offer("identity.country_of_tax_residence", f.recipient_country_code, src)
        place = _CITY_STATE_ZIP.match(f.recipient_city_state_zip.upper().strip())
        if place and f.recipient_address:
            v.offer("identity.us_address_line1", f.recipient_address, src)
            v.offer("identity.us_city", place[1].title(), src)
            v.offer("identity.us_state", place[2], src)
            v.offer("identity.us_zip", place[3], src)

    if "identity.country_of_citizenship" in v.data:
        value, src = v.data["identity.country_of_citizenship"]
        v.offer("identity.country_of_tax_residence", value, src)
    if "identity.country_of_tax_residence" in v.data:
        value, src = v.data["identity.country_of_tax_residence"]
        v.offer("identity.foreign_country", value, src)

    if i94:
        stays = stays_from_events([e.model_dump() for e in i94.travel_events])
        if not stays and parse_date(i94.latest_entry_date):
            stays = [{"entry_date": i94.latest_entry_date, "exit_date": None}]
        v.offer("residency.visa_type", visa_from_class(i94.latest_class_of_admission), "I-94")
        v.offer("residency.travel", stays, "I-94")
        entries = [s["entry_date"] for s in stays]
        if entries and i94.travel_events:
            v.offer("residency.first_us_arrival_year", int(min(entries)[:4]), "I-94")
            v.offer("residency.first_us_entry_date", min(entries), "I-94")
    if school and "residency.visa_type" not in v.data:
        is_ds2019 = "2019" in school.form_type
        v.offer("residency.visa_type", "J-1" if is_ds2019 else "F-1", school.form_type)
    if school and parse_date(school.program_start_date):
        v.offer(
            "residency.first_us_arrival_year", int(school.program_start_date[:4]),
            school.form_type,
        )
    return v


def _arrival_for(program_start: date, i94: Optional[I94Extracted]) -> str:
    """The day this program's holder came to the US, or "" when the I-94 leaves a doubt.

    A renewed DS-2019 starts in the middle of a stay, and the treaty years count from the
    arrival: so only a first arrival close to the start of the program settles it.
    """
    arrivals = [parse_date(e.date) for e in i94.travel_events if e.kind == "arrival"] if i94 else []
    first = min((d for d in arrivals if d), default=None)
    return first.isoformat() if first and abs((first - program_start).days) <= 60 else ""


def _in_new_york(docs: OcrResult, us_state: str) -> bool:
    return (
        us_state == "NY"
        or any(w.box_15_state.strip().upper() == "NY" for w in docs.w2s)
        or bool(docs.school and docs.school.school_state.strip().upper() == "NY")
    )


def _new_york(docs: OcrResult, identity: IntakeIdentity) -> Optional[IntakeNYContext]:
    if not (docs.w2s or docs.form_1042s) or not _in_new_york(docs, identity.us_state):
        return None
    lives_here = identity.us_state == "NY"
    days = min(docs.i94.days_current_year, 366) if docs.i94 else 0
    city = identity.us_city.lower()
    return IntakeNYContext(
        days_in_ny=days if lives_here else 0,
        has_permanent_abode_in_ny=lives_here,
        is_student_dorm=False,
        nyc_address=lives_here and city in _NYC,
        yonkers_address=lives_here and city == "yonkers",
    )


def build_draft(documents: OcrResult, tax_year: int = 2025) -> Draft:
    """Prefilled intake plus everything still missing."""
    values = _read_documents(documents, tax_year)
    identity = values.fill(IntakeIdentity, "identity")
    intake = IntakePayload(
        identity=identity,
        residency=values.fill(IntakeResidency, "residency", tax_year=tax_year),
        income=IntakeIncome(),
        ny=_new_york(documents, identity),
        school=values.fill(IntakeSchool, "school"),
        teaching=values.fill(IntakeTeaching, "teaching"),
    )
    if values.source("residency.first_us_arrival_year") == "":
        intake.residency.first_us_arrival_year = tax_year
    for path, _ in STATEMENTS:
        _set(intake, path, False)
    # Only shown, and only used, after "Yes, I filed before". Right for most people.
    intake.extras.previous_return_year = tax_year - 1
    intake.extras.previous_return_type = "1040-NR"
    if documents.i94:
        intake.income.prior_months_treaty_claimed = _months_before(documents, tax_year)
    fields = build_fields(documents, intake, values)
    return Draft(
        documents=documents,
        intake=intake,
        fields=fields,
        statements=[Statement(path=p, label=text) for p, text in STATEMENTS],
        warnings=_warnings(documents, intake),
    )


def _months_before(documents: OcrResult, tax_year: int) -> int:
    """Calendar months from the first arrival to the end of the previous year."""
    arrivals = [
        parse_date(e.date) for e in documents.i94.travel_events if e.kind == "arrival"
    ]
    first = min((d for d in arrivals if d), default=None)
    if first is None or first.year >= tax_year:
        return 0
    return (tax_year - first.year) * 12 - first.month + 1


# Lines on Schedule OI, Form 8843 and Form 1040-NR that are "No" unless the
# filer says otherwise. Shown together, answered with one tap.
STATEMENTS: List[Tuple[str, str]] = [
    ("declarations.applied_for_green_card", "I have applied for a US green card"),
    ("declarations.ever_green_card_holder", "I have held a US green card"),
    ("declarations.ever_us_citizen", "I have been a US citizen"),
    ("declarations.changed_visa_status", "I changed my US visa status (for example F-1 to H-1B)"),
    ("extras.had_digital_assets", "I sold, received or used crypto or other digital assets"),
    ("extras.can_be_claimed_as_dependent", "Someone can claim me as a dependent on their US return"),
    ("extras.was_married_on_last_day", "I was married on December 31"),
    ("declarations.treaty_income_taxed_abroad", "I paid tax in my home country on my US income"),
    ("elections.large_foreign_gifts_over_100k", "I got over $100,000 in gifts from abroad"),
]


def _get(model: Any, path: str) -> Any:
    for part in path.split("."):
        if model is None:
            return None
        model = getattr(model, part)
    return model


def _set(model: Any, path: str, value: Any) -> None:
    *parents, last = path.split(".")
    for part in parents:
        model = getattr(model, part)
    setattr(model, last, value)


def build_fields(
    documents: OcrResult, intake: IntakePayload, values: Optional[_Values] = None
) -> List[DraftField]:
    """Every field that applies to this filer, in the order they are shown."""
    values = values or _Values()
    out: List[DraftField] = []
    has_income = bool(documents.w2s or documents.form_1042s or documents.form_1099s)

    def add(path: str, label: str, group: str, kind: FieldKind = "text", **kw: Any) -> None:
        value = _get(intake, path)
        # ``ask``: worth asking when no document has it, but the filer may leave it empty.
        kw["needs_answer"] = kw.pop("ask", kw.get("required", False)) and (
            _blank(path, value) or (path in _CONFIRM and not values.source(path))
        )
        if isinstance(value, list):
            value = [v.model_dump() if isinstance(v, BaseModel) else v for v in value]
        out.append(
            DraftField(
                path=path, label=label, group=group, kind=kind, value=value,
                source=values.source(path), **kw,
            )
        )

    add("identity.first_name", "First and middle name", _YOU, required=True)
    add("identity.last_name", "Last name", _YOU, required=True)
    add("identity.date_of_birth", "Date of birth", _YOU, "date", required=True)
    if intake.identity.itin and not intake.identity.ssn:
        add("identity.itin", "ITIN", _YOU, "tin")
    else:
        add("identity.ssn", "Social Security number", _YOU, "tin", required=bool(documents.w2s),
            help="Box a of your W-2. Not there yet? Apply for a number with Form SS-5 first: "
            "people who work in the US cannot use an ITIN."
            if documents.w2s
            else "No SSN or ITIN? Leave it empty and we add Form W-7 to apply for an ITIN."
            if has_income
            else "Leave it empty if you have none.")
    add("identity.country_of_citizenship", "Citizenship", _YOU, "country", required=True)
    add("identity.country_of_tax_residence", "Country where you pay tax outside the US", _YOU,
        "country", required=True, help="Decides your tax treaty. Usually your home country.")
    add("identity.passport_number", "Passport number", _YOU, required=True)
    add("identity.passport_country", "Passport issued by", _YOU, "country", required=True)
    add("identity.occupation", "Occupation", _YOU, required=True)
    if has_income and not documents.w2s:  # Form W-7; Form 8843 alone needs no tax number
        no_tin = {"identity.ssn": [""], "identity.itin": [""]}
        add("identity.country_of_birth", "Country of birth", _YOU, "country", required=True,
            show_if=no_tin)
        add("identity.sex", "Sex, as in your passport", _YOU, "choice", required=True, show_if=no_tin,
            choices=[Choice(label="Female", sets={"identity.sex": "F"}),
                     Choice(label="Male", sets={"identity.sex": "M"})])
        add("identity.passport_expiration", "Passport expires on", _YOU, "date", required=True,
            show_if=no_tin)
        add("identity.visa_number", "Visa number", _YOU, ask=True, show_if=no_tin,
            help="The red number on the visa in your passport.")
        add("identity.visa_expiration", "Visa expires on", _YOU, "date", ask=True, show_if=no_tin)
    add("identity.daytime_phone", "Phone", _YOU, help="Printed next to your signature.")
    add("identity.us_address_line1", "US street address", _YOU, ask=True,
        help="Moved away from the US? Leave it empty, then mail goes to your home address.")
    add("identity.us_address_line2", "Apartment", _YOU)
    add("identity.us_city", "City", _YOU, ask=True)
    add("identity.us_state", "State", _YOU, "state", ask=True)
    add("identity.us_zip", "ZIP code", _YOU, ask=True)

    add("identity.foreign_address_line1", "Street address", _HOME, required=True)
    add("identity.foreign_city", "City", _HOME, required=True)
    add("identity.foreign_state_province", "State or province", _HOME)
    add("identity.foreign_postal_code", "Postal code", _HOME)
    add("identity.foreign_country", "Country", _HOME, "country", required=True)

    visa_choices = [
        Choice(label=label, sets={"residency.visa_type": visa, "residency.visa_subtype": sub})
        for label, visa, sub in (
            ("F-1 student", "F-1", "student"),
            ("J-1 student", "J-1", "student"),
            ("J-1 professor or researcher", "J-1", "teacher_researcher"),
            ("J-1 trainee or intern", "J-1", "trainee"),
            ("M-1 student", "M-1", "student"),
            ("H-1B worker", "H-1B", "other"),
        )
    ]
    add("residency.visa_type", "Visa on December 31", _STAY, "choice", required=True,
        choices=visa_choices)
    add("residency.first_us_arrival_year", "First year in the US on any student or exchange visa",
        _STAY, "year", required=True, help="Decides whether you are a nonresident.")
    add("residency.travel", "Every entry to and exit from the US", _STAY, "travel", required=True,
        help=f"From {intake.residency.tax_year - 2} on. Copied from your I-94.")

    add("declarations.visa_change_details", "Date and nature of the change", _STAY, required=True,
        show_if={"declarations.changed_visa_status": [True]}, help="For example: F-1 to H-1B on 10/01/2025.")

    student = {"residency.visa_type": sorted(FJMQ_VISAS)}
    add("school.name", "School or program", _STAY, required=True, show_if=student)
    add("school.address", "School address", _STAY, required=True, show_if=student)
    add("school.director_name", "International student adviser (DSO)", _STAY, required=True,
        show_if=student, help="Printed on your I-20 or DS-2019.")
    add("school.phone", "Adviser or school phone", _STAY, show_if=student)

    if any(f.income_code == 16 for f in documents.form_1042s):
        grant = "income.is_qualified_expense"
        work = "income.requires_services"
        add(grant, "What was the scholarship on your 1042-S for?", _MONEY, "choice", required=True,
            choices=[
                Choice(label="Living costs", hint="Rent, food, stipend. Taxable.",
                       sets={grant: False, work: False}),
                Choice(label="Tuition, fees, books", hint="Tax-free for degree students.",
                       sets={grant: True, work: False}),
                Choice(label="Pay for teaching or research", hint="Taxed as wages.",
                       sets={grant: False, work: True}),
            ])
    codes = {f.income_code for f in documents.form_1042s}
    if documents.w2s or codes & IncomeCodeMapper.ECI_CODES:
        _ask_teachers(add, intake.residency.tax_year)
    elif 16 in codes:  # a grant is pay only if it was for work
        _ask_teachers(add, intake.residency.tax_year, {"income.requires_services": [True]})
    if _fica_was_withheld(documents, intake):
        add("fica.employer_attempted_refund",
            "Did you ask your employer to refund Social Security and Medicare tax?",
            _MONEY, "yesno",
            help="You were exempt from it. The employer must be asked before the IRS.")
    married = {"extras.was_married_on_last_day": [True]}
    add("identity.spouse_first_name", "Spouse's first name", _YOU, required=True, show_if=married)
    add("identity.spouse_last_name", "Spouse's last name", _YOU, required=True, show_if=married)
    add("identity.spouse_ssn_or_itin", "Spouse's SSN or ITIN", _YOU, "tin", show_if=married,
        help="Leave empty if your spouse has none.")
    if not has_income:  # Form 8843 alone: nothing below is on it
        return out

    before = "extras.filed_previous_federal_return"
    add(before, "Did you file a US tax return for an earlier year?", _MONEY, "yesno",
        required=True)
    add("extras.previous_return_year", "Latest year you filed for", _MONEY, "year",
        required=True, show_if={before: [True]})
    add("extras.previous_return_type", "Form you filed", _MONEY, required=True,
        show_if={before: [True]}, help="Usually 1040-NR.")
    if has_treaty(intake.identity.country_of_tax_residence):
        add("income.prior_months_treaty_claimed",
            "Months before this year in which you used your tax treaty", _MONEY, "number",
            show_if={before: [True]},
            help="We counted from your first arrival. Lower it if you started later.")
    add("extras.charitable_cash_gifts", "Cash gifts to US charities", _MONEY, "number")

    if intake.ny is not None:
        def housing(label: str, abode: bool, dorm: bool) -> Choice:
            return Choice(label=label, sets={
                "ny.has_permanent_abode_in_ny": abode, "ny.is_student_dorm": dorm,
            })

        add("ny.is_student_dorm", "Where did you live?", _NY, "choice", required=True, choices=[
            housing("University dorm in New York", True, True),
            housing("Apartment or house in New York", True, False),
            housing("Outside New York State", False, False),
        ])
        add("ny.abode_months_in_year", "Months of the year you had that home", _NY, "number",
            required=True, help="Count the whole lease, also months you were travelling.",
            show_if={"ny.has_permanent_abode_in_ny": [True]})
        add("ny.days_in_ny", "Days in New York State", _NY, "number", required=True)
        add("declarations.foreign_financial_account",
            "Do you have a bank account outside the US?", _NY, "yesno", required=True,
            help="New York asks this on Form IT-203, item D1.")

    add("banking.routing_number", "Routing number", "Refund by direct deposit",
        help="Optional. Without it the IRS mails a check.")
    add("banking.account_number", "Account number", "Refund by direct deposit")
    add("banking.account_type", "Account type", "Refund by direct deposit", "choice", choices=[
        Choice(label="Checking", sets={"banking.account_type": "checking"}),
        Choice(label="Savings", sets={"banking.account_type": "savings"}),
    ])
    return out


def _ask_teachers(
    add: Callable[..., None], tax_year: int, only_if: Optional[Dict[str, List[Any]]] = None
) -> None:
    """What a treaty's article for professors and researchers depends on."""
    articles = teacher_countries(tax_year)

    def who(countries: List[str]) -> Dict[str, List[Any]]:
        return {
            "residency.visa_subtype": ["teacher_researcher"],
            "identity.country_of_tax_residence": sorted(countries),
            **(only_if or {}),
        }

    everyone = who(list(articles))
    add("teaching.start_date", "First day of this US stay", _MONEY, "date", required=True,
        show_if=everyone, help="Your treaty makes your pay tax-free for 2 or 3 years from this day.")
    add("teaching.end_date", "Last day you plan to stay", _MONEY, "date", required=True,
        show_if=everyone, help="Some treaties take the benefit back if you stay longer.")
    for only_teaching, work in ((False, "teach or do research"), (True, "teach")):
        add("teaching.qualifies",
            f"Do you {work} at a university, school or research institute, and did you live in "
            "your home country right before this stay?",
            _MONEY, "yesno", required=True,
            show_if=who([c for c, a in articles.items() if a.teaching_only is only_teaching]),
            help="Your treaty covers teaching, not research." if only_teaching
            else "Answer no if the research is mainly for a private company.")
    add("teaching.used_treaty_before",
        "On an earlier US stay, did you use a tax treaty as a student, teacher or researcher?",
        _MONEY, "yesno", required=True, show_if=everyone,
        help="Not this stay. If you were never here before, the answer is no.")


def _fica_was_withheld(documents: OcrResult, intake: IntakePayload) -> bool:
    return intake.residency.visa_type in FJMQ_VISAS and any(
        w.box_4_ss_withheld + w.box_6_medicare_withheld > 0 for w in documents.w2s
    )


def _blank(path: str, value: Any) -> bool:
    if path == "ny.abode_months_in_year":  # only shown to someone who had a home there
        return not value
    return value in (None, "", [])


# These have a technical default, but a wrong one changes the tax or the forms, so
# the filer must confirm them unless a document already says so.
_CONFIRM = {
    "residency.visa_type",
    "residency.first_us_arrival_year",
    "income.is_qualified_expense",
    "ny.is_student_dorm",
    "extras.filed_previous_federal_return",
}


def missing_fields(documents: OcrResult, intake: IntakePayload) -> List[DraftField]:
    """Fields that apply to this filer, are required, and are still empty."""
    return [
        f for f in build_fields(documents, intake)
        if f.required
        and _blank(f.path, f.value)
        and all(_get(intake, path) in allowed for path, allowed in f.show_if.items())
    ]


def _warnings(documents: OcrResult, intake: IntakePayload) -> List[str]:
    notes: List[str] = []
    if not documents.w2s and not documents.form_1042s and not documents.form_1099s:
        notes.append(
            "No W-2 or 1042-S yet. If you had no US income, continue: you only need Form 8843."
        )
    for entry in gaps([s.model_dump() for s in intake.residency.travel]):
        notes.append(f"Your I-94 has no exit date for the entry on {entry}. Please add it.")
    names = {
        " ".join(n.lower().split())
        for n in (
            [w.employee_name for w in documents.w2s]
            + [f.recipient_name for f in documents.form_1042s]
        )
        if n
    }
    family = intake.identity.last_name.lower()
    if family and any(family.split()[-1] not in n.replace(",", " ").split() for n in names):
        notes.append(
            "The name on one of your documents differs from your passport. "
            "Check that every document is yours."
        )
    return notes

