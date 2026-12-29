# DETERMINISTIC ZONE: NO LLM CALLS ALLOWED IN THIS FILE.
"""Turns I-94 arrivals and departures into US stays and day counts.

The LLM only transcribes the rows of the I-94 travel history. Counting — the
part language models get wrong — happens here. Under the substantial presence
test any part of a day in the US is a day of presence, so both the arrival and
the departure day count.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, List, Optional


def parse_date(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat((value or "").strip()[:10])
    except ValueError:
        return None


def stays_from_events(events: Iterable[dict]) -> List[dict]:
    """Pair ``{"date", "kind"}`` rows into ``{"entry_date", "exit_date"}`` stays.

    CBP data has gaps (land-border exits are often missing). An arrival with no
    departure before the next arrival keeps ``exit_date=None`` and is reported by
    :func:`gaps` so the filer can supply the missing date.
    """
    rows = sorted(
        {(parse_date(e.get("date")), str(e.get("kind", "")).lower()) for e in events
         if parse_date(e.get("date"))},
        # Same-day exit and re-entry: the departure belongs to the earlier stay.
        key=lambda r: (r[0], r[1].startswith("arr")),
    )
    stays: List[dict] = []
    open_entry: Optional[date] = None
    for day, kind in rows:
        if kind.startswith("arr"):
            if open_entry is not None:
                stays.append({"entry_date": open_entry.isoformat(), "exit_date": None})
            open_entry = day
        elif open_entry is not None:
            stays.append({"entry_date": open_entry.isoformat(), "exit_date": day.isoformat()})
            open_entry = None
    if open_entry is not None:
        stays.append({"entry_date": open_entry.isoformat(), "exit_date": None})
    return stays


def _intervals(stays: Iterable[dict]) -> List[tuple]:
    parsed = sorted(
        (
            (entry, parse_date(s.get("exit_date")))
            for s in stays
            if (entry := parse_date(s.get("entry_date")))
        ),
        key=lambda r: r[0],
    )
    out = []
    for i, (entry, exit_) in enumerate(parsed):
        if exit_ is None and i + 1 < len(parsed):
            # Unknown departure: count up to the day before the next arrival,
            # never past it.
            exit_ = parsed[i + 1][0] - timedelta(days=1)
        out.append((entry, exit_ or date.max))
    return out


def days_in_year(stays: Iterable[dict], year: int) -> int:
    """Distinct days with any US presence in ``year``."""
    start, end = date(year, 1, 1), date(year, 12, 31)
    days = set()
    for entry, exit_ in _intervals(stays):
        lo, hi = max(entry, start), min(exit_, end)
        days.update(lo.toordinal() + i for i in range((hi - lo).days + 1))
    return len(days)


def stays_in_year(stays: Iterable[dict], year: int) -> List[dict]:
    """Stays overlapping ``year`` — Schedule OI item G and Form 8843."""
    start, end = date(year, 1, 1), date(year, 12, 31)
    keep = []
    for s in sorted(stays, key=lambda s: s.get("entry_date") or ""):
        entry, exit_ = parse_date(s.get("entry_date")), parse_date(s.get("exit_date"))
        if entry and entry <= end and (exit_ is None or exit_ >= start):
            keep.append(s)
    return keep


def gaps(stays: List[dict]) -> List[str]:
    """Entry dates whose departure is missing although a later entry exists."""
    ordered = sorted(stays, key=lambda s: s.get("entry_date") or "")
    return [s["entry_date"] for s in ordered[:-1] if not s.get("exit_date")]
