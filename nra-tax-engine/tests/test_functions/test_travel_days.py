"""Days of presence: the number that decides who is a nonresident."""

from src.functions.travel_days import days_in_year, gaps, stays_from_events, stays_in_year


def stays(*events):
    return stays_from_events([{"date": d, "kind": k} for d, k in events])


TRAVEL = stays(
    ("2025-08-24", "arrival"),
    ("2025-06-02", "departure"),
    ("2024-08-15", "arrival"),
)


def test_arrival_and_departure_days_both_count():
    assert days_in_year([{"entry_date": "2025-03-01", "exit_date": "2025-03-03"}], 2025) == 3


def test_stay_across_new_year_is_split():
    # Aug 15 - Dec 31 = 139 days; Jan 1 - Jun 2 = 153 and Aug 24 - Dec 31 = 130.
    assert days_in_year(TRAVEL, 2024) == 139
    assert days_in_year(TRAVEL, 2025) == 153 + 130
    assert days_in_year(TRAVEL, 2023) == 0


def test_leaving_and_returning_the_same_day_counts_once():
    same_day = [
        {"entry_date": "2025-01-01", "exit_date": "2025-01-10"},
        {"entry_date": "2025-01-10", "exit_date": "2025-01-20"},
    ]
    assert days_in_year(same_day, 2025) == 20


def test_events_in_any_order_become_stays():
    assert [(s["entry_date"], s["exit_date"]) for s in TRAVEL] == [
        ("2024-08-15", "2025-06-02"),
        ("2025-08-24", None),
    ]
    assert len(stays_in_year(TRAVEL, 2024)) == 1


def test_missing_departure_is_reported():
    assert gaps(stays(("2024-08-15", "arrival"), ("2025-08-24", "arrival"))) == ["2024-08-15"]
