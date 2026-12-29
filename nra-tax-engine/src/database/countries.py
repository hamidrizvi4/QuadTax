"""Country code conversions.

Three code systems meet in this engine and they collide: ``CH`` is Switzerland
in ISO 3166 but **China** on an IRS form, ``AU`` is Australia vs. Austria.

    * ISO2 — what the engine, the treaty files and the API use.
    * ISO3 — what a passport's machine-readable zone uses.
    * IRS  — what Form 1042-S boxes 12f/13b use.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict

_PATH = Path(__file__).with_name("countries.json")
# Issuing-state codes that ICAO 9303 allows but ISO 3166 does not define.
_MRZ_EXTRA = {"D": "DE", "GBD": "GB", "GBN": "GB", "GBO": "GB", "GBP": "GB", "GBS": "GB", "RKS": "XK"}
_NAME_ALIASES = {
    "korea": "KR",
    "republic of korea": "KR",
    "korea, south": "KR",
    "south korea": "KR",
    "people's republic of china": "CN",
    "peoples republic of china": "CN",
    "china, people's republic of": "CN",
    "p.r. china": "CN",
    "republic of india": "IN",
    "russian federation": "RU",
    "viet nam": "VN",
    "türkiye": "TR",
    "turkiye": "TR",
    "czechia": "CZ",
    "uk": "GB",
    "great britain": "GB",
    "taiwan, province of china": "TW",
}


@lru_cache(maxsize=1)
def _table() -> Dict[str, dict]:
    return json.loads(_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _index(field: str) -> Dict[str, str]:
    return {row[field].upper(): iso2 for iso2, row in _table().items() if row[field]}


def country_name(iso2: str) -> str:
    """Full English name; unknown codes are returned unchanged."""
    row = _table().get((iso2 or "").upper())
    return row["name"] if row else (iso2 or "")


def from_iso3(code: str) -> str:
    code = (code or "").replace("<", "").strip().upper()
    return _MRZ_EXTRA.get(code) or _index("iso3").get(code, "")


def from_irs_code(code: str) -> str:
    """ISO2 for an IRS (1042-S) country code. Empty when unknown."""
    return _index("irs").get((code or "").strip().upper(), "")


def from_name(name: str) -> str:
    """ISO2 for a country name as printed on an I-20, DS-2019 or passport."""
    key = " ".join((name or "").strip().lower().split())
    if not key:
        return ""
    return _NAME_ALIASES.get(key) or _index("name").get(key.upper(), "")


def to_iso2(value: str) -> str:
    """Best effort for free text that may be a name, an ISO2 or an ISO3 code."""
    value = (value or "").strip()
    if len(value) == 2 and value.upper() in _table():
        return value.upper()
    if len(value) == 3 and from_iso3(value):
        return from_iso3(value)
    return from_name(value)


def all_countries() -> Dict[str, str]:
    """ISO2 → name, sorted by name."""
    return dict(sorted(((k, v["name"]) for k, v in _table().items()), key=lambda kv: kv[1]))
