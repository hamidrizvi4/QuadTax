"""Every country's student rules, pinned to the tables the IRS publishes.

Sources: IRS Publication 4011, "Countries With Treaty Benefits" for income codes 20 (pay
for work during study) and 16 (scholarships); IRS Tax Treaty Table 2; and the country text
of Publication 901 for treaties that exempt only money sent from abroad.
"""

import pytest

from src.functions.treaty_evaluator import TreatyEvaluator

COUNTRIES = TreatyEvaluator(tax_year=2025).countries

# country: article, dollars a year, last year in the US that counts (None = no limit)
PAY = {
    "BD": ("21(2)", 8000, None), "BE": ("19(1)(b)", 9000, None), "BG": ("19(1)(b)", 9000, None),
    "CN": ("20(c)", 5000, None), "CY": ("21(1)", 2000, 5), "CZ": ("21(1)", 5000, 5),
    "DE": ("20(4)", 9000, 4), "EE": ("20(1)", 5000, 5), "EG": ("23(1)", 3000, 5),
    "ES": ("22(1)", 5000, 5), "FR": ("21(1)", 5000, 5), "ID": ("19(1)", 2000, 5),
    "IL": ("24(1)", 3000, 5), "IS": ("19(1)", 9000, 5), "KR": ("21(1)", 2000, 5),
    "LT": ("20(1)", 5000, 5), "LV": ("20(1)", 5000, 5), "MA": ("18", 2000, 5),
    "MT": ("20", 9000, 5), "NL": ("22(2)", 2000, 3), "NO": ("16(1)", 2000, 5),
    "PH": ("22(1)", 3000, 5), "PK": ("XIII(1)", 5000, None), "PL": ("18(1)", 2000, 5),
    "PT": ("23(1)", 5000, 5), "RO": ("20(1)", 2000, 5), "SI": ("20(1)", 5000, 5),
    "SK": ("21(1)", 5000, 5), "TH": ("22(1)", 3000, 5), "TN": ("20", 4000, 5),
    "TT": ("19(1)", 2000, 5), "VE": ("21(1)", 5000, 5),
    "CA": ("XV", 10000, None),  # any employee, and only when the whole pay is no more
    "IN": ("21(2)", None, None),  # not exempt pay: the standard deduction
}
SCHOLARSHIP = {
    "BD": ("21(2)", None, None), "CN": ("20(b)", None, None), "CY": ("21(1)", None, 5),
    "CZ": ("21(1)", None, 5), "DE": ("20(3)", None, None), "EE": ("20(1)", None, 5),
    "EG": ("23(1)", None, 5), "ES": ("22(1)", None, 5), "FR": ("21(1)", None, 5),
    "ID": ("19(1)", None, 5), "IL": ("24(1)", None, 5), "IS": ("19(1)", None, 5),
    "KR": ("21(1)", None, 5), "KZ": ("19", None, 5), "LT": ("20(1)", None, 5),
    "LV": ("20(1)", None, 5), "MA": ("18", None, 5), "NL": ("22(2)", None, 3),
    "NO": ("16(1)", None, 5), "PH": ("22(1)", None, 5), "PL": ("18(1)", None, 5),
    "PT": ("23(1)", None, 5), "RO": ("20(1)", None, 5), "SI": ("20(1)", None, 5),
    "SK": ("21(1)", None, 5), "TH": ("22(1)", None, 5), "TN": ("20", None, 5),
    "TT": ("19(1)", None, 5), "UA": ("20", None, 5), "VE": ("21(1)", None, 5),
    # The 1973 treaty with the Soviet Union: stipends below $10,000, never wages.
    **{iso: ("VI(1)", 10000, 5) for iso in ("AM", "AZ", "BY", "GE", "KG", "MD", "TJ", "TM", "UZ")},
}


@pytest.mark.parametrize("iso", COUNTRIES)
@pytest.mark.parametrize(
    "category,published",
    [("student_personal_services", PAY), ("scholarship_fellowship", SCHOLARSHIP)],
    ids=["pay", "scholarship"],
)
def test_matches_the_irs_table(iso, category, published):
    """Money from abroad is not on a W-2 or 1042-S, so those articles are left out."""
    known = [
        (a.article_id, a.max_dollar_cap, a.max_year_cap)
        for a in COUNTRIES[iso].articles
        if a.category == category and a.source_restriction != "foreign_source_only"
    ]
    assert known == ([published[iso]] if iso in published else [])


def test_no_country_of_the_tables_is_missing():
    assert set(PAY) | set(SCHOLARSHIP) <= set(COUNTRIES)
    assert all(doc.verified_against_pub901 for doc in COUNTRIES.values())


def test_terminated_and_suspended_treaties():
    for iso in ("HU", "RU"):
        assert COUNTRIES[iso].treaty_in_force is False
        assert COUNTRIES[iso].articles == []


def test_only_china_keeps_the_teacher_article():
    """Other countries' teachers stop for review until their articles are added."""
    teachers = {
        iso: a.max_year_cap
        for iso, doc in COUNTRIES.items()
        for a in doc.articles
        if a.category == "teaching_research"
    }
    assert teachers == {"CN": 3}


@pytest.mark.parametrize("pay,exempt", [(10_000, 10_000), (10_000.01, 0)])
def test_canada_exempts_all_or_nothing(pay, exempt):
    benefits = TreatyEvaluator(tax_year=2025).evaluate(
        country="CA", visa_type="F-1", residency_status="nonresident_alien",
        years_since_arrival=2, gross_by_category={"student_personal_services": pay},
    )
    assert sum(b.exempt_amount for b in benefits) == exempt
