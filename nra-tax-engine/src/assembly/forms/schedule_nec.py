"""Schedule NEC (1040-NR) — FDAP / Not Effectively Connected income.

Lays out the per-rate columns the vendored TY2025 PDF actually has —
confirmed by dumping the real widget annotations (walking each field's
``/Parent`` chain for the fully-qualified AcroForm name) and cross-checking
against the printed "Nature of Income" table via a position-sorted text
extraction, then visually re-confirmed by rendering the page to an image:

    (a) 10%   (b) 15%   (c) 30%   (d) Other (specify) — two independent
    sub-columns, each with its own "___%" rate blank at the top of the
    column (``Header[0].f1_3[0]`` / ``f1_4[0]``) that the preparer fills in
    once and which then applies to every dollar entered in that sub-column
    all the way down the table.

Every line (1a-12) has 5 value boxes in that same left-to-right order
(confirmed field x-coordinates: ~396/468/540/612/684pt). Lines 10c/11
(gambling) grey out some of those boxes on the real PDF (verified via
pixel sampling of the rendered page, not just the field list) — this
module never writes to a shaded box.

Students' scholarships are NOT reported here: for F/J/M/Q filers they are
effectively connected income (IRC §871(c)) and go on 1040-NR line 8. The 14% on
a 1042-S is only a withholding rate. What lands here is dividends (at the filer's
treaty rate, if the treaty has one), royalties and other passive income at 30%.

A lower treaty rate needs no Form 8833 (Reg. §301.6114-1(c)(1)) and no row in
Schedule OI item L, which lists tax-free income only.

Key names match the line numbers printed on the vendored PDF and the suffix its
column: ``_10``, ``_15``, ``_30`` and ``_other`` (the first sub-column of (d)).

Not supported (blank): gambling (code 28 is listed under "Other"), Part II capital
gains, and more than one rate that has no column of its own.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.agents.l6_tax_calc import flat_rate_columns
from src.assembly.forms._common import full_name, money

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject

_PRINTED_RATES = {"10", "15", "30"}
_LINES = {
    "dividends": "line_1a_dividends",
    "interest": "line_2c_interest",
    "royalties": "line_5_royalties",
    "other": "line_12_other",
}


def compute_field_map(state: "ReturnStateObject") -> dict:
    ident, tax = state.identity, state.tax
    out = {
        "header_name": full_name(ident),
        "header_identifying_number": ident.primary_tin,
        "line_12_other_specify": (
            "Income reported on Form 1042-S" if tax.net_fdap_by_type.get("other") else ""
        ),
        # Line 15 also goes on 1040-NR line 23a.
        "line_15_tax_total": money(tax.fdap_tax_liability),
    }
    for column in flat_rate_columns(tax.net_fdap_by_type, tax.fdap_rates):
        percent = str(round(column.rate * 100))
        suffix = percent if percent in _PRINTED_RATES else "other"
        if suffix == "other":
            out["header_other_rate"] = percent
        for kind in column.kinds:
            out[f"{_LINES[kind]}_{suffix}"] = money(tax.net_fdap_by_type[kind])
        out[f"line_13_subtotal_{suffix}"] = money(column.amount)
        out[f"line_14_tax_{suffix}"] = money(column.tax)
    return out
