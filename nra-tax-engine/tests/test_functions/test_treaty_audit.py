"""Every country's treaty rules, pinned to the tables the IRS publishes.

Sources: IRS Publication 4011, "Countries With Treaty Benefits" for income codes 20 (pay
for work during study) and 16 (scholarships); IRS Tax Treaty Table 2; and the country text
of Publication 901 for treaties that exempt only money sent from abroad.
"""

from datetime import date

import pytest

from src.functions.treaty_evaluator import (
    TreatyEvaluator,
    teacher_countries,
    teaching_period_end,
    teaching_share,
)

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


# Income code 19. Articles and years as in the payroll tables of Kansas State and the
# University of Michigan; the three-year, teaching-only and "lost" rules as in Pub. 901.
TEACHERS = {
    "AM": "VI(1)", "AZ": "VI(1)", "BD": "21(1)", "BE": "19(2)", "BG": "19(2)", "BY": "VI(1)",
    "CN": "19", "CZ": "21(5)", "DE": "20(1)", "EG": "22", "FR": "20", "GB": "20A", "GE": "VI(1)",
    "GR": "XII", "ID": "20", "IL": "23", "IN": "22", "IT": "20", "JM": "22", "KG": "VI(1)",
    "KR": "20", "LU": "21(2)", "MD": "VI(1)", "NL": "21(1)", "NO": "15", "PH": "21", "PK": "XII",
    "PL": "17", "PT": "22", "RO": "19", "SI": "20(3)", "SK": "21(5)", "TH": "23", "TJ": "VI(1)",
    "TM": "VI(1)", "TT": "18", "UZ": "VI(1)", "VE": "21(3)",
}


def test_teacher_articles():
    teachers = teacher_countries(2025)
    assert {iso: a.article_id for iso, a in teachers.items()} == TEACHERS
    assert {iso for iso, a in teachers.items() if a.max_year_cap == 3} == {"CN", "GR"}
    assert {a.max_year_cap for a in teachers.values()} == {2, 3}
    assert {iso for iso, a in teachers.items() if a.lost_if_longer} == {"GB", "IN", "LU", "NL", "TH"}
    assert {iso for iso, a in teachers.items() if a.teaching_only} == {"GR", "PK"}


# IRS Tax Treaty Table 1 (Rev. May 2023), dividends paid by US corporations to individuals.
DIVIDENDS = {
    10: "BG CN JP MX RO",
    15: "AT AU BB BD BE CA CH CL CY CZ DE DK EE EG ES FI FR GB ID IE IS IT JM KR KZ LK LT LU LV "
        "MA MT NL NO NZ PL PT SE SI SK TH UA VE ZA",
    20: "TN TR",
    25: "IL IN PH",
    30: "AM AZ BY GE GR HU KG MD PK RU TJ TM TT UZ",
}


def test_dividend_rates():
    expected = {iso: rate for rate, isos in DIVIDENDS.items() for iso in isos.split()}
    assert {iso: round((doc.dividend_rate or 0.30) * 100) for iso, doc in COUNTRIES.items()} == expected


D = date.fromisoformat


@pytest.mark.parametrize("iso,start,end,share", [
    ("DE", "2025-01-10", "2026-05-20", 1),            # all of it inside two years
    ("DE", "2023-08-15", "2025-05-10", 1),            # third calendar year, still inside
    ("DE", "2023-08-15", "2026-08-14", 226 / 365),    # last free day is August 14, 2025
    ("IN", "2023-08-15", "2025-08-14", 1),            # exactly two years
    ("IN", "2023-08-15", "2025-08-15", 0),            # one day more loses everything
    ("DE", "2022-08-15", "2025-12-31", 0),            # over since August 2024
    ("CN", "2022-09-01", "2026-12-31", 243 / 365),    # three years, to August 31, 2025
    ("GR", "2023-02-01", "2025-12-31", 1),
    ("NO", "2024-02-29", "2027-01-01", 1),            # to February 28, 2026
    ("NO", "2025-07-01", "2025-12-31", 1),
])
def test_teacher_years_run_from_date_to_date(iso, start, end, share):
    article = teacher_countries(2025)[iso]
    assert teaching_share(article, D(start), D(end), 2025) == pytest.approx(share)


def test_leap_day_arrival():
    article = teacher_countries(2025)["NO"]
    assert teaching_period_end(article, D("2024-02-29")) == D("2026-02-28")
    assert teaching_period_end(article, D("2024-03-01")) == D("2026-02-28")


@pytest.mark.parametrize("pay,exempt", [(10_000, 10_000), (10_000.01, 0)])
def test_canada_exempts_all_or_nothing(pay, exempt):
    benefits = TreatyEvaluator(tax_year=2025).evaluate(
        country="CA", visa_type="F-1", residency_status="nonresident_alien",
        years_since_arrival=2, gross_by_category={"student_personal_services": pay},
    )
    assert sum(b.exempt_amount for b in benefits) == exempt
