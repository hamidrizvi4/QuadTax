"""L7 Credits Agent — Reconciles all federal withholding against tax liability.

Phase 2: this layer now consumes the full :class:`WithholdingReport`
produced by L3 instead of only summing W-2 + 1042-S withholding. The
report aggregates 1099-INT/DIV/B/MISC withholding and estimated tax
payments, both of which are common for NRAs with US investments.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.functions.tax_math import round_dollar

if TYPE_CHECKING:
    from src.orchestrator.state import ReturnStateObject


class CreditsAgent:
    """Deterministic federal-credit resolver (refund vs balance due)."""

    def process_credits(self, current_state: "ReturnStateObject") -> "ReturnStateObject":
        """Add every available federal credit and resolve the refund/owed line."""
        report = current_state.withholding_report
        if report:
            # Trust the reconciler if L3 produced one.
            # Round per 1040-NR line (25a/25b/25g/26) so line 33 equals the
            # printed sum rather than a separately rounded total.
            total_credits = sum(
                float(round_dollar(amount))
                for amount in (
                    report.get("federal_w2", 0.0),
                    report.get("federal_1099", 0.0),
                    float(report.get("federal_1042s_ch3", 0.0))
                    + float(report.get("federal_1042s_ch4", 0.0)),
                    report.get("federal_estimated_payments", 0.0),
                )
            )
        else:
            # Backward-compat: legacy callers may bypass the reconciler.
            total_credits = (
                current_state.income.total_w2_withholding
                + current_state.income.total_1042s_withholding
            )

        current_state.tax.total_withholding_credits = total_credits
        current_state.tax.refund_or_owed = (
            current_state.tax.total_tax_liability - total_credits
        )
        current_state.mark_layer_complete("L7")
        return current_state
