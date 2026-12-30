"""Fictional filers: what their documents say, and what they answer.

``documents.json`` holds the extraction result of synthetic W-2s, 1042-Ss,
passports, I-94s and I-20s; the answers are what the app asks because no
document contains it.
"""

import copy
import json
from pathlib import Path

DOCUMENTS = json.loads((Path(__file__).parent / "documents.json").read_text("utf-8"))

_PUNE = {
    "foreign_address_line1": "14 Koregaon Park Road",
    "foreign_city": "Pune",
    "foreign_state_province": "Maharashtra",
    "foreign_postal_code": "411001",
    "daytime_phone": "2015550177",
}

ANSWERS = {
    "china_phd": {
        "identity": {
            "foreign_address_line1": "18 Zhongshan Road, Unit 902",
            "foreign_city": "Nanjing",
            "foreign_state_province": "Jiangsu",
            "foreign_postal_code": "210008",
            "daytime_phone": "9175550142",
        },
        "extras": {"filed_previous_federal_return": True},
        "ny": {
            "is_student_dorm": True,
            "has_permanent_abode_in_ny": True,
            "abode_months_in_year": 12,
        },
        "declarations": {"foreign_financial_account": True},
        "banking": {"routing_number": "021000021", "account_number": "000123456789"},
    },
    "india_fica": {
        "identity": _PUNE,
        "ny": {"has_permanent_abode_in_ny": False},
        "declarations": {"foreign_financial_account": True},
    },
    "germany_researcher": {
        "identity": {
            "foreign_address_line1": "Fuerst-Leopold-Karl-Anton-Promenade 118, Hinterhaus",
            "foreign_city": "Sigmaringen",
            "foreign_postal_code": "72488",
            "spouse_first_name": "Annika",
            "spouse_last_name": "von Hohenzollern-Sigmaringen",
            "ssn": "123456789",
        },
        "extras": {"was_married_on_last_day": True},
        "ny": {"has_permanent_abode_in_ny": True, "abode_months_in_year": 9},
        "declarations": {"foreign_financial_account": True},
        "teaching": {"start_date": "2025-01-10", "qualifies": True, "used_treaty_before": False},
    },
    "no_income": {
        "identity": {
            **_PUNE,
            "us_address_line1": "88 Montgomery St",
            "us_address_line2": "Apt 5B",
            "us_city": "Jersey City",
            "us_state": "NJ",
            "us_zip": "07302",
        },
    },
    "korea_left_us": {
        "identity": {
            "foreign_address_line1": "12 Teheran-ro, Gangnam-gu",
            "foreign_city": "Seoul",
            "foreign_postal_code": "06234",
            "us_address_line1": "",
            "us_address_line2": "",
            "us_city": "",
            "us_state": "",
            "us_zip": "",
        },
        "income": {"is_qualified_expense": True},
        "ny": {"has_permanent_abode_in_ny": False},
        "declarations": {"foreign_financial_account": True},
    },
}



def _like(filer, documents, answers):
    """Another filer's papers and answers with some of them replaced."""
    identity = {**ANSWERS[filer]["identity"], **answers.pop("identity", {})}
    return (
        {**copy.deepcopy(DOCUMENTS[filer]), **documents},
        {**copy.deepcopy(ANSWERS[filer]), **answers, "identity": identity},
    )


_W2 = DOCUMENTS["india_fica"]["w2s"][0]
_GRANT = DOCUMENTS["india_fica"]["form_1042s"][0]
_NO_FICA = {"box_3_ss_wages": 0, "box_4_ss_withheld": 0,
            "box_5_medicare_wages": 0, "box_6_medicare_withheld": 0}

# Campus job in New York, summer job in California. Only the second employer withheld
# Social Security and Medicare tax.
DOCUMENTS["two_states"], ANSWERS["two_states"] = _like("india_fica", {
    "form_1042s": [],
    "w2s": [
        {**_W2, **_NO_FICA, "employer_name": "NEW YORK UNIVERSITY", "employer_ein": "135562308",
         "box_1_wages": 30000, "box_2_fed_withholding": 2000, "box_17_state_income_tax": 1200},
        {**_W2, "employer_name": "PACIFIC SOFTWARE INC", "employer_ein": "941234567",
         "employer_address": "1 Market Street, San Francisco, CA 94105", "employer_state": "CA",
         "box_1_wages": 20000, "box_2_fed_withholding": 1500,
         "box_4_ss_withheld": 1240, "box_6_medicare_withheld": 290,
         "box_15_state": "CA", "box_17_state_income_tax": 700},
    ],
}, {})

# Letters the form fonts lack, two employers that withheld FICA, more trips than fit.
DOCUMENTS["hard_names"], ANSWERS["hard_names"] = _like("india_fica", {
    "w2s": [
        {**_W2, "employer_name": "MEMORIAL CANCER CENTER FOR ADVANCED BIOMEDICAL RESEARCH",
         "box_1_wages": 12345.67, "box_2_fed_withholding": 987.65,
         "box_4_ss_withheld": 765.43, "box_6_medicare_withheld": 179.01,
         "box_17_state_income_tax": 456.78},
        {**_W2, "employer_name": "SECOND EMPLOYER LLC", "employer_ein": "222333444",
         "box_1_wages": 8000.5, "box_2_fed_withholding": 400.49,
         "box_4_ss_withheld": 496.03, "box_6_medicare_withheld": 116.01,
         "box_17_state_income_tax": 200.5},
    ],
}, {
    "identity": {
        "first_name": "Venkatanarasimharajuvaripeta José-María",
        "last_name": "Śrīnivāsan-O’Connor Wałęsa-Müller",
        "foreign_city": "Thiruvananthapuram",
        "foreign_state_province": "Kerala",
    },
    "residency": {"travel": [
        {"entry_date": entry, "exit_date": exit_}
        for entry, exit_ in (
            ("2023-08-10", "2024-12-18"), ("2025-01-04", "2025-02-10"),
            ("2025-02-16", "2025-03-14"), ("2025-03-22", "2025-04-18"),
            ("2025-04-25", "2025-05-16"), ("2025-06-08", "2025-07-03"),
            ("2025-07-10", "2025-08-01"), ("2025-08-20", "2025-09-10"),
            ("2025-09-20", "2025-10-10"), ("2025-10-20", None),
        )
    ]},
})

# No job, so no SSN: a tax-free research grant and some dividends.
DOCUMENTS["germany_grant"], ANSWERS["germany_grant"] = _like("germany_researcher", {
    "w2s": [],
    "form_1042s": [
        {**_GRANT, "income_code": 16, "gross_income": 12000, "exemption_code": "04",
         "fed_withheld": 0, "total_withholding_credit": 0, "withholding_agent_state": "NY",
         "recipient_name": "", "recipient_us_tin": "", "recipient_country_code": "DE"},
    ],
}, {
    "identity": {
        "ssn": "",
        "us_address_line1": "1200 Amsterdam Avenue",
        "us_address_line2": "Apartment 1407B",
        "us_city": "New York",
        "us_state": "NY",
        "us_zip": "10027",
        "visa_number": "20254711",
        "visa_expiration": "2027-06-30",
    },
})

_SCHOLAR = DOCUMENTS["germany_researcher"]


def _scholar(country, w2=None, **papers):
    """The German researcher's papers for someone from another country."""
    documents = {
        "passport": {**_SCHOLAR["passport"], "nationality": country, "issuing_country": country},
        "school": {**_SCHOLAR["school"], "country_of_citizenship": country},
        "w2s": [{**_SCHOLAR["w2s"][0], **(w2 or {})}],
    }
    for name, changes in papers.items():
        documents[name] = {**documents.get(name, _SCHOLAR.get(name)), **changes}
    return documents


# Stays longer than the two years of Article 22, which cancels it from the first day.
DOCUMENTS["india_long_stay"], ANSWERS["india_long_stay"] = _like(
    "germany_researcher", _scholar("IN"),
    {"teaching": {"start_date": "2025-01-10", "end_date": "2027-06-30", "qualifies": True,
                  "used_treaty_before": False}},
)

# The two years of Article 20 ended on February 28, 2025; left the US on May 31.
DOCUMENTS["france_left_in_may"], ANSWERS["france_left_in_may"] = _like(
    "germany_researcher",
    {
        **_scholar(
            "FR",
            {"box_1_wages": 30000, "box_2_fed_withholding": 3000, "box_17_state_income_tax": 1200},
            school={"program_start_date": "2023-03-06", "program_end_date": "2025-05-31"},
            i94={
                "travel_events": [
                    {"date": "2023-03-01", "kind": "arrival"},
                    {"date": "2025-05-31", "kind": "departure"},
                ],
                "latest_entry_date": "2023-03-01", "days_current_year": 151,
            },
        ),
        "form_1099s": [],
    },
    {"extras": {"filed_previous_federal_return": True},
     "teaching": {"qualifies": True, "used_treaty_before": False}},
)
