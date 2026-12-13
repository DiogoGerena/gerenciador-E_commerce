import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import app.erp_modules as erp_modules
import app.margin_simulator_ui as margin_simulator_ui


class MarginSimulatorUiTests(unittest.TestCase):
    @staticmethod
    def _render():
        app = AppTest.from_string(
            "import app.margin_simulator_ui as simulator\n"
            "simulator.render_margin_simulator()"
        )
        app.session_state["auth_token"] = "mock-session-token"
        return app.run()

    @staticmethod
    def _costs(app):
        for element in app.dataframe:
            frame = element.value
            if {"Componente", "Valor"}.issubset(frame.columns):
                return dict(zip(frame["Componente"], frame["Valor"]))
        raise AssertionError("A tabela de custos não foi renderizada.")

    def test_initial_reference_scenario_renders_without_xano_requests(self):
        with patch.object(margin_simulator_ui, "consultar_produto") as lookup:
            app = self._render()

        self.assertEqual(app.exception, [])
        self.assertEqual(
            app.number_input(key="margin_merchandise_cost").label,
            "Custo de compra do produto (R$) *",
        )
        self.assertEqual(
            app.number_input(key="margin_sale_price").label,
            "Preço de venda pretendido (R$) *",
        )
        self.assertEqual(
            app.number_input(key="margin_commission_percent").value,
            12.0,
        )
        self.assertEqual(
            app.number_input(key="margin_tax_percent").value,
            10.0,
        )
        self.assertEqual(
            app.number_input(key="margin_shipping_amount").value,
            0.0,
        )
        self.assertTrue(
            any(
                item.label == "Lucro estimado por venda"
                and item.value == "R$ 11,08"
                for item in app.metric
            )
        )
        self.assertTrue(
            any(
                item.label == "Margem de lucro sobre a receita"
                and item.value == "50,59%"
                for item in app.metric
            )
        )
        self.assertEqual(
            self._costs(app),
            {
                "Mercadoria": 6.0,
                "Comissão": 2.63,
                "Envio": 0.0,
                "Imposto": 2.19,
            },
        )
        lookup.assert_not_called()

    def test_percentage_and_freight_edits_update_costs_and_profit_immediately(self):
        app = self._render()

        app.number_input(key="margin_commission_percent").set_value(20).run()
        self.assertEqual(self._costs(app)["Comissão"], 4.38)
        self.assertTrue(
            any(
                item.label == "Lucro estimado por venda"
                and item.value == "R$ 9,33"
                for item in app.metric
            )
        )

        app.number_input(key="margin_tax_percent").set_value(5).run()
        self.assertEqual(self._costs(app)["Imposto"], 1.10)
        self.assertTrue(
            any(
                item.label == "Total de custos por venda"
                and item.value == "R$ 11,48"
                for item in app.metric
            )
        )

        app.number_input(key="margin_shipping_amount").set_value(6.25).run()
        self.assertEqual(self._costs(app)["Envio"], 6.25)
        self.assertTrue(
            any(
                item.label == "Total de custos por venda"
                and item.value == "R$ 17,73"
                for item in app.metric
            )
        )
        self.assertTrue(
            any(
                item.label == "Lucro estimado por venda"
                and item.value == "R$ 4,17"
                for item in app.metric
            )
        )

    def test_product_prefill_uses_only_existing_read_lookup_and_is_editable(self):
        product = {
            "id": 42,
            "name": "Produto de teste",
            "sale_price": 31.5,
            "average_cost": 8.25,
        }
        with patch.object(
            margin_simulator_ui,
            "consultar_produto",
            return_value=product,
        ) as lookup:
            app = self._render()
            app.number_input(key="margin_product_lookup_id").set_value(42)
            app.form_submit_button(
                key="margin_product_lookup_submit"
            ).click().run()

        lookup.assert_called_once_with(
            token="mock-session-token",
            product_id=42,
        )
        self.assertEqual(app.exception, [])
        self.assertEqual(
            app.number_input(key="margin_sale_price").value,
            31.5,
        )
        self.assertEqual(
            app.number_input(key="margin_merchandise_cost").value,
            8.25,
        )
        self.assertEqual(
            app.text_input(key="margin_product_name").value,
            "Produto de teste",
        )

    def test_scenario_is_added_to_session_comparison_only_after_click(self):
        app = self._render()
        self.assertEqual(
            app.session_state["margin_simulator_comparison"],
            [],
        )

        app.text_input(key="margin_scenario_name").set_value("Teste A")
        app.button(key="margin_save_scenario").click().run()

        comparison = app.session_state["margin_simulator_comparison"]
        self.assertEqual(len(comparison), 1)
        self.assertEqual(comparison[0][0], "Teste A")
        self.assertEqual(app.exception, [])

    def test_inverse_mode_renders_and_calculates_without_network_calls(self):
        with patch.object(margin_simulator_ui, "consultar_produto") as lookup:
            app = self._render()
            app.radio(key="margin_mode").set_value(
                "Definir meta e descobrir o preço necessário"
            ).run()

        self.assertEqual(app.exception, [])
        self.assertTrue(
            any(
                "Preço considerado" in item.value
                for item in app.markdown
            )
        )
        lookup.assert_not_called()

    def test_router_exposes_the_new_page(self):
        with patch.object(erp_modules, "render_margin_simulator_page") as render:
            erp_modules.render_module("Simulador de margem")

        render.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
