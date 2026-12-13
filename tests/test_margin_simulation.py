import unittest
from decimal import Decimal

from app.margin_simulation import (
    AdditionalCost,
    NoPriceSolutionError,
    ShippingBand,
    SimulationInputs,
    compare_scenarios,
    minimum_price_without_loss,
    price_for_target_margin,
    price_for_target_profit,
    simulate,
)


class MarginSimulationTests(unittest.TestCase):
    def reference_inputs(self, **overrides):
        values = {
            "sale_price": "21.90",
            "merchandise_cost": "6.00",
            "commission_percent": "12",
            "tax_percent": "4",
            "shipping_bands": (
                ShippingBand("0.00", None, "6.25"),
            ),
        }
        values.update(overrides)
        return SimulationInputs(**values)

    def test_reference_scenario_matches_user_values(self):
        result = simulate(self.reference_inputs())

        self.assertEqual(result["commission"], Decimal("2.63"))
        self.assertEqual(result["tax"], Decimal("0.88"))
        self.assertEqual(result["total_costs"], Decimal("15.76"))
        self.assertEqual(result["profit_per_unit"], Decimal("6.14"))
        self.assertEqual(result["margin_percent"], Decimal("28.04"))

    def test_default_assumptions_use_editable_tax_and_no_assumed_shipping(self):
        result = simulate(SimulationInputs())

        self.assertEqual(result["commission"], Decimal("2.63"))
        self.assertEqual(result["tax"], Decimal("2.19"))
        self.assertEqual(result["shipping"], Decimal("0.00"))
        self.assertEqual(result["total_costs"], Decimal("10.82"))
        self.assertEqual(result["profit_per_unit"], Decimal("11.08"))
        self.assertEqual(result["margin_percent"], Decimal("50.59"))

    def test_positive_zero_and_negative_profit(self):
        zero_shipping = (ShippingBand("0", None, "0"),)
        positive = simulate(
            self.reference_inputs(
                sale_price="10",
                merchandise_cost="6",
                commission_percent="0",
                tax_percent="0",
                shipping_bands=zero_shipping,
            )
        )
        zero = simulate(
            self.reference_inputs(
                sale_price="10",
                merchandise_cost="10",
                commission_percent="0",
                tax_percent="0",
                shipping_bands=zero_shipping,
            )
        )
        negative = simulate(
            self.reference_inputs(
                sale_price="10",
                merchandise_cost="11",
                commission_percent="0",
                tax_percent="0",
                shipping_bands=zero_shipping,
            )
        )

        self.assertEqual(positive["profit_per_unit"], Decimal("4.00"))
        self.assertEqual(zero["profit_per_unit"], Decimal("0.00"))
        self.assertEqual(negative["profit_per_unit"], Decimal("-1.00"))

    def test_zero_revenue_has_no_margin(self):
        result = simulate(
            self.reference_inputs(
                sale_price="0",
                merchandise_cost="0",
                commission_percent="0",
                tax_percent="0",
                shipping_bands=(ShippingBand("0", None, "0"),),
            )
        )

        self.assertEqual(result["net_revenue"], Decimal("0.00"))
        self.assertIsNone(result["margin_percent"])
        self.assertIsNone(result["projected_margin_percent"])

    def test_rejects_negative_and_invalid_inputs(self):
        invalid_inputs = (
            self.reference_inputs(sale_price="-1"),
            self.reference_inputs(merchandise_cost="-0.001"),
            self.reference_inputs(merchandise_cost="-0.01"),
            self.reference_inputs(discount_amount="-1"),
            self.reference_inputs(commission_percent="-1"),
            self.reference_inputs(tax_percent="100.01"),
            self.reference_inputs(sale_price="not-a-number"),
            self.reference_inputs(commission_percent="NaN"),
            self.reference_inputs(projected_quantity=0),
        )
        for inputs in invalid_inputs:
            with self.subTest(inputs=inputs):
                with self.assertRaises(ValueError):
                    simulate(inputs)

    def test_rounding_is_applied_to_each_fee_before_summing(self):
        result = simulate(self.reference_inputs())

        self.assertEqual(
            result["total_costs"],
            sum(
                (
                    result["merchandise_cost"],
                    result["commission"],
                    result["shipping"],
                    result["tax"],
                ),
                Decimal("0.00"),
            ),
        )
        self.assertEqual(result["profit_per_unit"], Decimal("6.14"))

    def test_minimum_and_target_prices_account_for_shipping_bands(self):
        inputs = self.reference_inputs(
            sale_price="10",
            merchandise_cost="5",
            commission_percent="0",
            tax_percent="0",
            shipping_bands=(
                ShippingBand("0", "20", "1"),
                ShippingBand("20", None, "10"),
            ),
        )

        self.assertEqual(
            minimum_price_without_loss(inputs),
            Decimal("6.00"),
        )
        self.assertEqual(
            price_for_target_profit(inputs, "15"),
            Decimal("30.00"),
        )

    def test_target_price_functions_respect_fee_rounding(self):
        inputs = self.reference_inputs()

        self.assertEqual(
            price_for_target_profit(inputs, "6.14"),
            Decimal("21.90"),
        )
        self.assertEqual(
            price_for_target_margin(inputs, "28"),
            Decimal("21.89"),
        )

    def test_no_price_solution_is_reported_for_prohibitive_variable_rates(self):
        inputs = self.reference_inputs(
            commission_percent="80",
            tax_percent="30",
        )

        with self.assertRaises(NoPriceSolutionError):
            minimum_price_without_loss(inputs)

    def test_additional_costs_cannot_duplicate_a_separate_component(self):
        inputs = self.reference_inputs(
            additional_costs=(
                AdditionalCost("Comissão", "1"),
            )
        )

        with self.assertRaisesRegex(ValueError, "componente separado"):
            simulate(inputs)

    def test_additional_costs_support_fixed_and_explicit_percentage_bases(self):
        result = simulate(
            self.reference_inputs(
                sale_price="20",
                discount_amount="2",
                merchandise_cost="5",
                commission_percent="0",
                tax_percent="0",
                shipping_bands=(ShippingBand("0", None, "0"),),
                additional_costs=(
                    AdditionalCost("Separação", "0.75"),
                    AdditionalCost(
                        "Tarifa sobre preço",
                        "10",
                        kind="percentage",
                        base="sale_price",
                    ),
                    AdditionalCost(
                        "Tarifa sobre receita",
                        "10",
                        kind="percentage",
                        base="net_revenue",
                    ),
                ),
            )
        )

        self.assertEqual(result["additional_costs"], Decimal("4.55"))
        self.assertEqual(result["total_costs"], Decimal("9.55"))
        self.assertEqual(result["profit_per_unit"], Decimal("8.45"))
        self.assertEqual(
            result["cost_breakdown"][-1]["percentage_of_sale_price"],
            Decimal("9.00"),
        )

    def test_fixed_expenses_can_be_allocated_and_are_deducted_in_projection(self):
        result = simulate(
            self.reference_inputs(
                sale_price="10",
                merchandise_cost="6",
                commission_percent="0",
                tax_percent="0",
                shipping_bands=(ShippingBand("0", None, "0"),),
                fixed_expenses="10",
                projected_quantity=3,
                allocate_fixed_expenses=True,
            )
        )

        self.assertEqual(
            result["fixed_expense_per_unit"],
            Decimal("3.33"),
        )
        self.assertEqual(result["profit_before_fixed"], Decimal("4.00"))
        self.assertEqual(result["profit_per_unit"], Decimal("0.67"))
        self.assertEqual(result["projected_profit"], Decimal("2.00"))

    def test_fixed_expenses_change_the_minimum_projected_break_even_price(self):
        inputs = self.reference_inputs(
            sale_price="10",
            merchandise_cost="6",
            commission_percent="0",
            tax_percent="0",
            shipping_bands=(ShippingBand("0", None, "0"),),
            fixed_expenses="12",
            projected_quantity=3,
        )

        self.assertEqual(
            minimum_price_without_loss(inputs),
            Decimal("10.00"),
        )

    def test_inverse_unit_targets_do_not_conflict_with_fixed_cost_projection(self):
        inputs = self.reference_inputs(
            sale_price="10",
            merchandise_cost="6",
            commission_percent="0",
            tax_percent="0",
            shipping_bands=(ShippingBand("0", None, "0"),),
            fixed_expenses="10",
            projected_quantity=3,
            allocate_fixed_expenses=True,
        )

        self.assertEqual(
            simulate(inputs, sale_price="9.33")["profit_per_unit"],
            Decimal("0.00"),
        )
        self.assertEqual(
            simulate(inputs, sale_price="9.33")["projected_profit"],
            Decimal("-0.01"),
        )
        self.assertEqual(minimum_price_without_loss(inputs), Decimal("9.34"))
        self.assertEqual(price_for_target_profit(inputs, "0"), Decimal("9.34"))
        self.assertEqual(price_for_target_margin(inputs, "0"), Decimal("9.34"))
        self.assertEqual(price_for_target_profit(inputs, "0.01"), Decimal("9.35"))
        self.assertEqual(price_for_target_margin(inputs, "0.1"), Decimal("9.35"))

    def test_shipping_bands_reject_overlaps_and_invalid_ranges(self):
        for bands in (
            (
                ShippingBand("0", "20", "1"),
                ShippingBand("19", None, "2"),
            ),
            (ShippingBand("20", "10", "1"),),
            (
                ShippingBand("0", None, "1"),
                ShippingBand("20", None, "2"),
            ),
        ):
            with self.subTest(bands=bands):
                with self.assertRaises(ValueError):
                    simulate(self.reference_inputs(shipping_bands=bands))

    def test_scenarios_can_be_compared_without_persisting_them(self):
        scenarios = [
            ("Referência", self.reference_inputs()),
            (
                "Preço maior",
                self.reference_inputs(sale_price="24.90"),
            ),
        ]

        result = compare_scenarios(scenarios)

        self.assertEqual([item["name"] for item in result], ["Referência", "Preço maior"])
        self.assertEqual(result[0]["profit_per_unit"], Decimal("6.14"))
        self.assertGreater(
            result[1]["profit_per_unit"],
            result[0]["profit_per_unit"],
        )


if __name__ == "__main__":
    unittest.main()
