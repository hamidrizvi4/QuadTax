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
a 1042-S is only a withholding rate. What lands here is dividends, royalties and
other passive income, all in the 30% column.

Key names below match the line numbers actually printed on the vendored
PDF (confirmed against assets/templates/2025/f1040nrn_fields.json's
AcroForm hierarchy, e.g. "...Line11[0]..." for gambling) — NOT a generic
guess at Schedule NEC's layout. Earlier revisions of this file used
different line numbers for several of these (dividends/interest/royalties/
gambling/totals) that didn't match this year's actual form; if the IRS
reflows the form in a future year, re-verify against the new PDF's own
field-name hierarchy rather than trusting these numbers to still be right.

Not supported (blank): the 10%/15%/treaty-rate columns, gambling (code 28 is
listed under "Other"), and Part II capital gains.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.assembly.forms._common import full_name, money

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


def compute_field_map(state: "ReturnStateObject") -> dict:
    ident = state.identity
    by_type = state.tax.net_fdap_by_type
    other = by_type.get("other", 0.0)
    fdap_tax = state.tax.fdap_tax_liability

    return {
        "header_name": full_name(ident),
        "header_identifying_number": ident.primary_tin,
        "line_1a_dividends_30": money(by_type.get("dividends", 0.0)),
        "line_2c_interest_30": money(by_type.get("interest", 0.0)),
        "line_5_royalties_30": money(by_type.get("royalties", 0.0)),
        "line_12_other_specify": "Income reported on Form 1042-S" if other else "",
        "line_12_other_30": money(other),
        "line_13_subtotal_30": money(state.tax.net_fdap),
        # Line 14 is the tax on line 13; the single 30% column makes it equal to
        # line 15, which also goes on 1040-NR line 23a.
        "line_14_tax_30": money(fdap_tax),
        "line_15_tax_total": money(fdap_tax),
    }
