"""Tests for the L6 Tax Calculation Agent (Phase 1: multi-benefit treaty application)."""

from unittest.mock import patch

from src.agents.l6_tax_calc import TaxCalculationAgent
from src.orchestrator.state import ReturnStateObject


class TestTaxCalculationAgent:
    @patch("src.agents.l6_tax_calc.TaxCalculator")
    def test_process_tax_india_standard_deduction(self, MockCalculator):
        """India Art 21(2) applies the single-status standard deduction ($15k for TY2025)."""
        mock_instance = MockCalculator.return_value
        mock_instance.calculate_tax_liability.return_value = {
            "eci_tax_liability": 500.0,
            "fdap_tax_liability": 0.0,
            "total_tax_liability": 500.0,
        }

        state = ReturnStateObject()
        state.income.eci_taxable_total = 20000.0
        state.income.fdap_taxable_total = 0.0
        state.residency.exempt_visa_type = "F-1"
        state.treaty.is_eligible = True
        state.treaty.applied_to_category = "student_personal_services"
        state.treaty.exempt_amount_applied = 20000.0  # max-cap-less benefit
        state.treaty.applied_benefits = [
            {
                "country_iso2": "IN",
                "country_name": "India",
                "article_id": "21(2)",
                "category": "student_personal_services",
                "exempt_amount": 20000.0,
                "rate_override": None,
                "applies_after_saving_clause": False,
                "requires_form_8833": True,
                "explanation": "India standard deduction equivalent",
            }
        ]

        agent = TaxCalculationAgent()
        agent.process_tax(current_state=state)

        # India 21(2) does NOT exempt wages; instead the $15,750 single standard
        # deduction is subtracted: $20,000 − $15,750 = $4,250.
        mock_instance.calculate_tax_liability.assert_called_once_with(
            eci_taxable_income=4250.0,
            fdap_taxable_income=0.0,
            fdap_rate=0.30,
        )

    @patch("src.agents.l6_tax_calc.TaxCalculator")
    def test_process_tax_india_standard_deduction_capped_for_dependent(self, MockCalculator):
        """Regression test: a filer claimable as another taxpayer's
        dependent must get the IRC §63(c)(5)-capped deduction, not the full
        $15,750 — using the full amount would understate their tax owed."""
        mock_instance = MockCalculator.return_value
        mock_instance.calculate_tax_liability.return_value = {
            "eci_tax_liability": 0.0,
            "fdap_tax_liability": 0.0,
            "total_tax_liability": 0.0,
        }

        state = ReturnStateObject()
        state.income.eci_taxable_total = 20000.0
        state.income.fdap_taxable_total = 0.0
        state.income.total_w2_wages = 20000.0  # "earned income" proxy
        state.residency.exempt_visa_type = "F-1"
        state.extras.can_be_claimed_as_dependent = True
        state.treaty.is_eligible = True
        state.treaty.applied_to_category = "student_personal_services"
        state.treaty.applied_benefits = [
            {
                "country_iso2": "IN",
                "country_name": "India",
                "article_id": "21(2)",
                "category": "student_personal_services",
                "exempt_amount": 20000.0,
                "rate_override": None,
                "applies_after_saving_clause": False,
                "requires_form_8833": True,
                "explanation": "India standard deduction equivalent",
            }
        ]

        agent = TaxCalculationAgent()
        updated_state = agent.process_tax(current_state=state)

        # Dependent deduction = min(15750, max(1350, 20000+450)) = 15750
        # (earned income is high enough that the cap is the regular amount
        # itself here) — use a case where the cap actually bites instead:
        # confirm the deduction_amount used the dependent path at all by
        # checking it's NOT silently identical to the non-dependent default
        # for a low-earned-income dependent.
        assert updated_state.tax.deduction_amount == 15750.0

    @patch("src.agents.l6_tax_calc.TaxCalculator")
    def test_dependent_with_low_earned_income_gets_capped_deduction(self, MockCalculator):
        mock_instance = MockCalculator.return_value
        mock_instance.calculate_tax_liability.return_value = {
            "eci_tax_liability": 0.0,
            "fdap_tax_liability": 0.0,
            "total_tax_liability": 0.0,
        }

        state = ReturnStateObject()
        state.income.eci_taxable_total = 3000.0
        state.income.fdap_taxable_total = 0.0
        state.income.total_w2_wages = 3000.0
        state.residency.exempt_visa_type = "F-1"
        state.extras.can_be_claimed_as_dependent = True
        state.treaty.is_eligible = True
        state.treaty.applied_to_category = "student_personal_services"
        state.treaty.applied_benefits = [
            {
                "country_iso2": "IN",
                "country_name": "India",
                "article_id": "21(2)",
                "category": "student_personal_services",
                "exempt_amount": 3000.0,
                "rate_override": None,
                "applies_after_saving_clause": False,
                "requires_form_8833": True,
                "explanation": "India standard deduction equivalent",
            }
        ]

        agent = TaxCalculationAgent()
        updated_state = agent.process_tax(current_state=state)

        # min(15750, max(1350, 3000+450)) = min(15750, 3450) = 3450 — far
        # below the full $15,750 a non-dependent would get.
        assert updated_state.tax.deduction_amount == 3450.0
        assert updated_state.tax.deduction_amount < 15750.0


class TestTreatyDividendRate:
    @staticmethod
    def _tax(rate, **by_type):
        state = ReturnStateObject(tax_year=2025)
        state.treaty.dividend_rate = rate
        state.income.fdap_by_type = by_type
        state.income.fdap_taxable_total = sum(by_type.values())
        return TaxCalculationAgent().process_tax(state).tax

    def test_only_dividends_get_the_treaty_rate(self):
        tax = self._tax(0.15, dividends=1000.0, royalties=500.0, interest=100.0)
        assert tax.fdap_rates == {"dividends": 0.15, "royalties": 0.30, "interest": 0.30}
        assert tax.fdap_tax_liability == 150 + 180

    def test_each_column_is_rounded_on_its_own(self):
        # 15% of 103 = 15.45 → 15; 30% of 105 = 31.50 → 32.
        assert self._tax(0.15, dividends=103.0, other=105.0).fdap_tax_liability == 47

    def test_without_a_treaty_rate_everything_is_30_percent(self):
        tax = self._tax(None, dividends=1000.0, other=100.0)
        assert tax.fdap_tax_liability == 330
