"""Five fictional filers: what their documents say, and what they answer.

``documents.json`` holds the extraction result of synthetic W-2s, 1042-Ss,
passports, I-94s and I-20s; the answers are what the app asks because no
document contains it.
"""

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
            "visa_number": "20254711",
            "visa_expiration": "2027-06-30",
        },
        "extras": {"was_married_on_last_day": True},
        "ny": {"has_permanent_abode_in_ny": True, "abode_months_in_year": 9},
        "declarations": {"foreign_financial_account": True},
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

# The engine does not know Germany's teacher/researcher article and stops; the
# test overrides that to check the forms of a filer without SSN.
FORCED = {"germany_researcher"}
