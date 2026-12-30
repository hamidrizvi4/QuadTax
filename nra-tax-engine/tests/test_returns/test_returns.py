"""Documents in, finished returns out, through the real API and without an LLM.

Every expected number was worked out by hand from the 2025 rate schedules and
the IRS / New York tax-table method, not copied from the engine's output.
"""

import json
from pathlib import Path

import pypdfium2
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from src.api.main import app
from src.assembly.form_populator import _template_stem
from tests.test_returns.filers import ANSWERS, DOCUMENTS

TEMPLATES = Path("assets/templates/2025")
AUTH = {"Authorization": "Bearer test-key-not-a-secret"}


def _overlay(base, changes):
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _overlay(base[key], value)
        else:
            base[key] = value


class Return:
    """A filed return: the API response plus what is printed on each form."""

    def __init__(self, filer, root):
        client = TestClient(app)
        draft = client.post(
            "/api/v1/draft", json={"documents": [DOCUMENTS[filer]]}, headers=AUTH
        ).json()
        self.draft = draft
        _overlay(draft["intake"], ANSWERS[filer])
        response = client.post(
            "/api/v1/submit",
            json={"intake": draft["intake"], "documents": draft["documents"]},
            headers=AUTH,
        )
        assert response.status_code == 200, response.text
        self.body = response.json()
        self.folder = root / self.body["filing_id"]
        self.packets = {p["id"]: p for p in self.body["packets"]}
        self.pdfs = {
            name: client.get(
                f"/api/v1/filings/{self.body['filing_id']}/packets/{name}", headers=AUTH
            ).content
            for name in self.packets
        }

    def copies(self, name):
        """Human field name -> printed value, for the filled boxes of every copy of a form."""
        remap = json.loads((TEMPLATES / f"{_template_stem(name)}_fields.json").read_text("utf-8"))
        for path in sorted(self.folder.glob(f"forms/*_{name}.pdf")):
            fields = PdfReader(str(path)).get_fields()
            yield {
                key: str(fields[target].get("/V", ""))
                for key, target in remap.items()
                if isinstance(target, str) and fields[target].get("/V") not in (None, "", "/Off")
            }

    def form(self, name):
        """The same for a form that is filed once."""
        (only,) = self.copies(name)
        return only


class _Returns(dict):
    """Files a return the first time a test asks for it."""

    def __init__(self, root):
        super().__init__()
        self.root = root

    def __missing__(self, filer):
        self[filer] = Return(filer, self.root)
        return self[filer]


@pytest.fixture(scope="module")
def returns(tmp_path_factory):
    root = tmp_path_factory.mktemp("filings")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("QUADTAX_FILINGS_DIR", str(root))
        yield _Returns(root)


FORMS = {
    "china_phd": {
        "federal": ["1040-NR", "Schedule-A", "Schedule-OI", "8843"],
        "ny": ["IT-203", "IT-203-B"],
    },
    "india_fica": {
        "federal": ["1040-NR", "Schedule-OI", "8843"],
        "ny": ["IT-203"],
        "fica_843": ["843", "8316"],
    },
    "germany_researcher": {
        "federal": ["1040-NR", "Schedule-NEC", "Schedule-OI", "8843"],
        "ny": ["IT-203", "IT-203-B"],
    },
    "india_long_stay": {
        "federal": ["1040-NR", "Schedule-A", "Schedule-NEC", "Schedule-OI", "8843"],
        "ny": ["IT-203", "IT-203-B"],
    },
    "france_left_in_may": {
        "federal": ["1040-NR", "Schedule-A", "Schedule-OI"],
        "ny": ["IT-203", "IT-203-B"],
    },
    "no_income": {"federal": ["8843"]},
    "korea_left_us": {"federal": ["1040-NR", "Schedule-OI", "8843"], "ny": ["IT-203"]},
    "two_states": {
        "federal": ["1040-NR", "Schedule-OI", "8843"],
        "ny": ["IT-203"],
        "fica_843": ["843", "8316"],
    },
    "hard_names": {
        "federal": ["1040-NR", "Schedule-OI", "8843"],
        "ny": ["IT-203"],
        "fica_843": ["843", "8316"],
    },
    # A treaty-exempt grant is no New York income either: nothing to file there.
    "germany_grant": {"federal": ["W-7", "1040-NR", "Schedule-NEC", "Schedule-OI", "8843"]},
}


@pytest.mark.parametrize("filer", FORMS)
def test_only_the_needed_forms(returns, filer):
    assert {k: p["forms"] for k, p in returns[filer].packets.items()} == FORMS[filer]


LINES = {
    # W-2 25,000 + 1042-S wages 5,000 (Art. 20(c)) + stipend 8,000 (Art. 20(b)).
    # 25,000 - 1,050 NY tax withheld = 23,950 → table row 23,950-24,000.
    ("china_phd", "1040-NR"): {
        "first_name_mi": "Ming",
        "last_name": "Chen",
        "identifying_number": "123456789",
        "line_1a_wages": "25000",
        "line_1k_treaty_exempt": "13000",
        "line_11_agi": "25000",
        "line_12_deduction": "1050",
        "line_15_taxable_income": "23950",
        "line_16_tax": "2639",
        "line_24_total_tax": "2639",
        "line_25a_w2_withholding": "2400",
        "line_37_owed": "239",
    },
    # 25,000 - 8,000 = 17,000 → 771, less the $40 household credit.
    ("china_phd", "IT-203"): {
        "your_ssn": "123456789",
        "line_36_dollars": "17000",
        "line_38_dollars": "771",
        "line_45_dollars": "1.0000",
        "line_50_dollars": "731",
        "line_62_dollars": "1050",
        "line_68_dollars": "319",
        "routing_number": "021000021",
        "account_number": "000123456789",
    },
    # W-2 18,000 + taxable stipend 6,000; Art. 21(2) standard deduction 15,750.
    ("india_fica", "1040-NR"): {
        "line_1a_wages": "18000",
        "line_8_additional_income": "6000",
        "line_11_agi": "24000",
        "line_12_deduction": "15750",
        "line_15_taxable_income": "8250",
        "line_16_tax": "828",
        "line_25a_w2_withholding": "1500",
        "line_25g_1042s_withholding": "840",
        "line_35a_direct_deposit_refund": "1512",
    },
    ("india_fica", "IT-203"): {
        "line_16_federal": "6000",
        "line_36_dollars": "16000",
        "line_38_dollars": "716",
        "line_50_dollars": "676",
        "line_62_dollars": "640",
        "line_70_dollars": "36",
    },
    ("india_fica", "843"): {
        "line_1_amount_to_refund": "1377",
        "period_from": "01/01/2025",
        "period_to": "12/31/2025",
        "address_state": "NJ",
        "address_zip": "07302",
        "line_7_none_of_the_above": "/4",
    },
    # Art. 20(1) exempts two years of research pay; dividends 900 × 15% = 135.
    ("germany_researcher", "1040-NR"): {
        "line_1a_wages": None,
        "line_1k_treaty_exempt": "62000",
        "line_16_tax": None,
        "line_23a_fdap_tax": "135",
        "line_24_total_tax": "135",
        "line_25a_w2_withholding": "6201",
        "line_35a_direct_deposit_refund": "6066",
        "signature_occupation": "Researcher",
    },
    ("germany_researcher", "Schedule-NEC"): {
        "line_1a_dividends_15": "900",
        "line_1a_dividends_30": None,
        "line_13_subtotal_15": "900",
        "line_14_tax_15": "135",
        "line_15_tax_total": "135",
        "header_other_rate": None,
    },
    # 62,000 - 2,900 = 59,100 → 7,922; dividends 900 × 25% = 225.
    ("india_long_stay", "1040-NR"): {
        "line_1a_wages": "62000",
        "line_1k_treaty_exempt": None,
        "line_12_deduction": "2900",
        "line_16_tax": "7922",
        "line_23a_fdap_tax": "225",
        "line_24_total_tax": "8147",
        "line_37_owed": "1946",
    },
    ("india_long_stay", "Schedule-NEC"): {
        "header_other_rate": "25",
        "line_1a_dividends_other": "900",
        "line_13_subtotal_other": "900",
        "line_14_tax_other": "225",
        "line_15_tax_total": "225",
    },
    # January 1 - February 28 is 59 of 151 days: 30,000 × 59 / 151 = 11,722 exempt.
    # 18,278 - 1,200 = 17,078 → table row 17,050-17,100: 1,192.50 + 12% × 5,150 = 1,810.50.
    ("france_left_in_may", "1040-NR"): {
        "line_1a_wages": "18278",
        "line_1k_treaty_exempt": "11722",
        "line_12_deduction": "1200",
        "line_16_tax": "1811",
        "line_25a_w2_withholding": "3000",
        "line_35a_direct_deposit_refund": "1189",
    },
    # Art. 20(3) exempts the whole grant; dividends 900 × 15%.
    ("germany_grant", "1040-NR"): {
        "line_1k_treaty_exempt": "12000",
        "line_24_total_tax": "135",
        "line_37_owed": "135",
    },
    ("germany_grant", "W-7"): {
        "reason_f": "/1",
        "treaty_country": "Germany",
        "treaty_article": "20(3)",
        "mailing_address_line1": "1200 Amsterdam Avenue Apartment 1407B",
        "foreign_city_country": "Sigmaringen, 72488, Germany",
        "country_of_birth": "Germany",
        "sex_male": "/1",
        "passport_number": "C01X00T47",
        "passport_expiration": "05022031",
        "visa_type": "J-1, 20254711, 06/30/2027",
        "us_entry_date": "01102025",
        "school_name": "Columbia University",
        "school_length_of_stay": "21 months",
    },
    ("india_long_stay", "IT-203"): {
        "spouse_first_name": "Annika",
        "line_38_dollars": "2806",
        "line_68_dollars": "94",
    },
    ("no_income", "8843"): {
        "part_I_address_foreign_line1": "14 Koregaon Park Road, Pune, Maharashtra 411001, India",
        "part_I_address_us_line1": "88 Montgomery St Apt 5B, Jersey City, NJ 07302",
    },
    # Art. 21(1): 2,000 of 48,000 exempt → 46,000 → 5,285; tuition scholarship is free.
    ("korea_left_us", "1040-NR"): {
        "us_address_line1": "12 Teheran-ro, Gangnam-gu",
        "us_city": "Seoul",
        "foreign_country_name": "South Korea",
        "foreign_postal_code": "06234",
        "line_1a_wages": "46000",
        "line_1k_treaty_exempt": "2000",
        "line_16_tax": "5285",
        "line_37_owed": "5285",
    },
    ("korea_left_us", "IT-203"): {
        "mailing_address": "12 Teheran-ro, Gangnam-gu",
        "city_1": "Seoul",
        "zip_1": "06234",
        "country_1": "South Korea",
        "third_party_designee": "/no",
        "line_38_dollars": "1926",
        "line_70_dollars": "1926",
    },
    # New York taxes only the 30,000 earned there: 50,000 - 8,000 = 42,000 → 2,146,
    # times 30,000 / 50,000 = 1,288, less the 1,200 New York withheld.
    ("two_states", "IT-203"): {
        "line_1_federal": "50000",
        "line_1_ny": "30000",
        "line_31_ny": "30000",
        "line_38_dollars": "2146",
        "line_45_dollars": "0.6000",
        "line_50_dollars": "1288",
        "line_62_dollars": "1200",
        "line_70_dollars": "88",
    },
    # The employer that withheld the tax, not the one that paid most.
    ("two_states", "843"): {"line_1_amount_to_refund": "1530", "line_5_employer_ein": "941234567"},
    ("two_states", "8316"): {
        "employer_name": "PACIFIC SOFTWARE INC, 1 Market Street, San Francisco, CA 94105",
    },
    # 12,345.67 + 8,000.50 + stipend 6,000 = 26,346 - 15,750 = 10,596 → row 10,550-10,600.
    ("hard_names", "1040-NR"): {
        "first_name_mi": "Venkatanarasimharajuvaripeta José-María",
        "last_name": "Srinivasan-O’Connor Walesa-Müller",
        "line_1a_wages": "20346",
        "line_11_agi": "26346",
        "line_16_tax": "1058",
        "line_25a_w2_withholding": "1388",
    },
    ("hard_names", "IT-203"): {"city_2": "Thiruvananthapuram, Kerala"},
}


@pytest.mark.parametrize("filer,form", LINES, ids=lambda v: v)
def test_printed_lines(returns, filer, form):
    printed = returns[filer].form(form)
    expected = LINES[filer, form]
    assert {key: printed.get(key) for key in expected} == expected


BLANK = {
    # A US mailing address leaves the foreign-address boxes empty.
    # Someone who owes gives no bank account to the IRS.
    ("china_phd", "1040-NR"): [
        "foreign_country_name", "line_8_additional_income",
        "line_35b_routing_number", "line_35d_account_number",
    ],
    ("china_phd", "8843"): ["part_I_address_us_line1", "part_I_address_foreign_line1"],
    ("korea_left_us", "1040-NR"): ["us_state", "us_zip", "line_34_overpaid"],
    ("india_fica", "1040-NR"): ["line_1k_treaty_exempt", "line_37_owed"],
}


@pytest.mark.parametrize("filer,form", BLANK, ids=lambda v: v)
def test_lines_that_must_stay_blank(returns, filer, form):
    printed = returns[filer].form(form)
    assert {key: printed[key] for key in BLANK[filer, form] if key in printed} == {}


@pytest.mark.parametrize("filer", DOCUMENTS)
def test_1040nr_adds_up(returns, filer):
    if "1040-NR" not in returns[filer].packets["federal"]["forms"]:
        return
    printed = returns[filer].form("1040-NR")

    def line(prefix):
        return sum(int(v) for k, v in printed.items() if k.startswith(f"line_{prefix}_"))

    assert line("9") == line("1z") + line("8")
    assert line("15") == max(0, line("11b") - line("14"))
    assert line("24") == line("22") + line("23d")
    assert line("33") == line("25d") + line("25g") + line("26")
    assert line("34") - line("37") == line("33") - line("24")


@pytest.mark.parametrize("filer", DOCUMENTS)
def test_packet_shows_every_value_without_a_form_viewer(returns, filer):
    """Chrome's PDF engine draws no form fields in a merged file: values must be page content."""
    filed = returns[filer]
    for packet, content in filed.pdfs.items():
        document = pypdfium2.PdfDocument(content)
        assert document.get_formtype() == 0
        text = "".join(
            "".join(document[i].get_textpage().get_text_range().split())
            for i in range(len(document))
        )
        for form in filed.packets[packet]["forms"]:
            for copy in filed.copies(form):
                for key, value in copy.items():
                    if not value.startswith("/"):
                        assert "".join(value.split()) in text, f"{form} {key}: {value!r} hidden"


def test_each_employer_gets_its_own_fica_claim(returns):
    """Form 843 and Form 8316 of one employer, then those of the next."""
    document = pypdfium2.PdfDocument(returns["hard_names"].pdfs["fica_843"])
    pages = [document[i].get_textpage().get_text_range() for i in range(len(document))]
    first, second = "MEMORIAL CANCER CENTER", "SECOND EMPLOYER LLC"
    assert [
        (first in text, second in text) for text in pages if first in text or second in text
    ] == [(True, False), (True, False), (False, True), (False, True)]
    amounts = [copy["line_1_amount_to_refund"] for copy in returns["hard_names"].copies("843")]
    assert amounts == ["944", "612"]
    assert returns["hard_names"].body["fica_refund_amount"] == pytest.approx(1556.48)


def test_the_explanation_fits_the_filer(returns):
    several, one = (returns[f].body["narrative_sections"] for f in ("hard_names", "india_fica"))
    assert several["Federal tax"].splitlines()[-1] == "The IRS owes you $1,170."
    assert several["Social Security and Medicare"].startswith("Your employers took $1,556")
    assert one["Social Security and Medicare"].startswith("Your employer took $1,377")
    assert "New York" not in returns["germany_grant"].body["narrative_sections"]


def test_an_employer_without_an_address_is_pointed_out(returns):
    def advice(filer):
        return " ".join(returns[filer].packets["fica_843"]["checklist"])

    assert "Write the address of NEW YORK UNIVERSITY in item 9" in advice("india_fica")
    assert "Write the address" not in advice("two_states")


def test_what_does_not_fit_or_agree_is_said(returns):
    notices = " ".join(returns["hard_names"].body["notices"])
    assert "2025-10-20 to now" in notices  # the ninth trip
    assert "Your trips start in 2023" in notices
    assert "do not need a New York return" in " ".join(returns["germany_grant"].body["notices"])
    assert "NY" not in {p for p in returns["germany_grant"].packets}


def test_questions_are_few(returns):
    """A student with every document answers at most six things before the review."""
    asked = [
        f["path"]
        for f in returns["india_fica"].draft["fields"]
        if f["needs_answer"] and not f["show_if"]
    ]
    assert asked == [
        "identity.foreign_address_line1",
        "identity.foreign_city",
        "income.is_qualified_expense",
        "extras.filed_previous_federal_return",
        "ny.is_student_dorm",
        "declarations.foreign_financial_account",
    ]


def _submit(filer, **teaching):
    client = TestClient(app)
    draft = client.post(
        "/api/v1/draft", json={"documents": [DOCUMENTS[filer]]}, headers=AUTH
    ).json()
    _overlay(draft["intake"], {**ANSWERS[filer], "teaching": teaching})
    return client.post(
        "/api/v1/submit",
        json={"intake": draft["intake"], "documents": draft["documents"]},
        headers=AUTH,
    )


def test_an_earlier_treaty_claim_stops_the_return():
    """Its effect differs by treaty, so a person has to look."""
    response = _submit(
        "germany_researcher", start_date="2025-01-10", qualifies=True, used_treaty_before=True
    )
    assert response.status_code == 422
    assert response.json()["detail"]["error"] == "human_review_required"


def test_a_professor_is_asked_what_the_treaty_depends_on(returns):
    response = _submit("germany_researcher")
    assert response.status_code == 422
    asked = [f["path"] for f in response.json()["detail"]["fields"]]
    assert asked == ["teaching.start_date", "teaching.qualifies", "teaching.used_treaty_before"]
    # First arrival and program start agree, so the papers settle the date.
    draft = returns["france_left_in_may"].draft["intake"]["teaching"]
    assert (draft["start_date"], draft["end_date"]) == ("2023-03-01", "2025-05-31")
