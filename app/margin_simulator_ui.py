"""Streamlit page for configurable, non-persistent margin simulations."""

from dataclasses import replace
from decimal import Decimal

import altair as alt
import pandas as pd
import requests
import streamlit as st

try:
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
    from app.xano_client import consultar_produto
except ModuleNotFoundError:  # pragma: no cover - direct execution compatibility
    from margin_simulation import (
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
    from xano_client import consultar_produto


_COMPARISON_STATE_KEY = "margin_simulator_comparison"
_REFERENCE_PRICE = 21.90
_REFERENCE_MERCHANDISE_COST = 6.00
_REFERENCE_COMMISSION_PERCENT = 12.00
_REFERENCE_TAX_PERCENT = 10.00


def _currency(value):
    if value is None:
        return "—"
    formatted = f"{value:,.2f}"
    return "R$ " + formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def _percent(value):
    return "Não aplicável" if value is None else f"{value:.2f}%".replace(".", ",")


def _is_missing(value):
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _shipping_bands_from_frame(frame):
    bands = []
    for _, row in frame.iterrows():
        minimum = row.get("Preço mínimo")
        maximum = row.get("Preço máximo")
        amount = row.get("Envio por venda")
        if _is_missing(minimum) and _is_missing(maximum) and _is_missing(amount):
            continue
        if _is_missing(minimum) or _is_missing(amount):
            raise ValueError(
                "Cada faixa de envio precisa de preço mínimo e valor de envio."
            )
        bands.append(
            ShippingBand(
                minimum_price=minimum,
                maximum_price=None if _is_missing(maximum) else maximum,
                amount=amount,
            )
        )
    return tuple(bands)


def _additional_costs_from_frame(frame):
    costs = []
    kind_values = {"Valor fixo": "fixed", "Percentual": "percentage"}
    base_values = {
        "Preço de venda": "sale_price",
        "Receita após desconto": "net_revenue",
    }
    for _, row in frame.iterrows():
        name = row.get("Nome")
        value = row.get("Valor")
        kind = row.get("Tipo")
        base = row.get("Base percentual")
        name_is_blank = _is_missing(name) or not str(name).strip()
        if name_is_blank and (_is_missing(value) or value == 0):
            continue
        if name_is_blank:
            raise ValueError("Informe um nome para cada custo adicional.")
        if _is_missing(value):
            raise ValueError(f"Informe o valor do custo adicional '{name}'.")
        if kind not in kind_values:
            raise ValueError(f"Selecione o tipo do custo adicional '{name}'.")
        if base not in base_values:
            raise ValueError(f"Selecione a base percentual de '{name}'.")
        costs.append(
            AdditionalCost(
                name=str(name).strip(),
                value=value,
                kind=kind_values[kind],
                base=base_values[base],
            )
        )
    return tuple(costs)


def _lookup_product():
    token = st.session_state.get("auth_token")
    product_id = st.session_state.get("margin_product_lookup_id")
    if not isinstance(token, str) or not token.strip():
        st.session_state["margin_product_lookup_message"] = (
            "Sua sessão expirou. Entre novamente para consultar produtos."
        )
        st.session_state["margin_product_lookup_error"] = True
        return
    try:
        product = consultar_produto(token=token, product_id=int(product_id))
    except (requests.RequestException, RuntimeError, ValueError):
        st.session_state["margin_product_lookup_message"] = (
            "Não foi possível consultar o produto. Confira o ID e tente novamente."
        )
        st.session_state["margin_product_lookup_error"] = True
        return

    st.session_state["margin_product"] = {
        "id": product["id"],
        "name": product["name"],
        "sale_price": product["sale_price"],
        "average_cost": product["average_cost"],
    }
    st.session_state["margin_product_name"] = product["name"]
    st.session_state["margin_sale_price"] = float(product["sale_price"])
    st.session_state["margin_merchandise_cost"] = float(product["average_cost"])
    st.session_state["margin_product_lookup_message"] = (
        f"Valores carregados de {product['name']}. Eles podem ser editados "
        "nesta simulação; o cadastro original não foi alterado."
    )
    st.session_state["margin_product_lookup_error"] = False


def _ensure_widget_defaults():
    defaults = {
        "margin_sale_price": _REFERENCE_PRICE,
        "margin_merchandise_cost": _REFERENCE_MERCHANDISE_COST,
        "margin_commission_percent": _REFERENCE_COMMISSION_PERCENT,
        "margin_tax_percent": _REFERENCE_TAX_PERCENT,
        "margin_shipping_amount": 0.0,
        "margin_use_shipping_bands": False,
        "margin_discount_amount": 0.0,
        "margin_fixed_expenses": 0.0,
        "margin_projected_quantity": 1,
        "margin_allocate_fixed_expenses": False,
        "margin_mode": "Informar preço e descobrir o lucro",
        "margin_target_type": "Lucro desejado por unidade",
        "margin_target_profit": 6.14,
        "margin_target_percent": 28.0,
        "margin_marketplace": "Personalizado",
        "margin_ad_modality": "Não especificada",
        "margin_product_name": "",
        "margin_scenario_name": "Cenário base",
        "margin_product_lookup_id": 1,
        "margin_product_lookup_message": None,
        "margin_product_lookup_error": False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
    st.session_state.setdefault("margin_product", None)
    st.session_state.setdefault(_COMPARISON_STATE_KEY, [])


def _render_product_prefill():
    with st.expander("Pré-preencher com um produto cadastrado (opcional)"):
        st.caption(
            "Consulta somente leitura a GET /product/{id}. Os valores carregados "
            "são uma cópia editável para esta simulação."
        )
        with st.form("margin_product_lookup_form"):
            st.number_input(
                "ID do produto",
                min_value=1,
                step=1,
                key="margin_product_lookup_id",
            )
            st.form_submit_button(
                "Consultar produto",
                key="margin_product_lookup_submit",
                on_click=_lookup_product,
            )
        message = st.session_state.get("margin_product_lookup_message")
        if message:
            if st.session_state.get("margin_product_lookup_error"):
                st.error(message)
            else:
                st.success(message)
        product = st.session_state.get("margin_product")
        if product:
            st.caption(
                f"Produto de referência: {product['name']} · ID {product['id']}"
            )


def _render_shipping_editor(default_amount):
    frame = pd.DataFrame(
        [
            {
                "Preço mínimo": 0.0,
                "Preço máximo": None,
                "Envio por venda": float(default_amount),
            }
        ]
    )
    return st.data_editor(
        frame,
        key="margin_shipping_bands_editor",
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        column_config={
            "Preço mínimo": st.column_config.NumberColumn(
                min_value=0.0,
                step=0.01,
                format="%.2f",
            ),
            "Preço máximo": st.column_config.NumberColumn(
                min_value=0.0,
                step=0.01,
                format="%.2f",
                help="Deixe vazio para indicar a última faixa, sem limite.",
            ),
            "Envio por venda": st.column_config.NumberColumn(
                min_value=0.0,
                step=0.01,
                format="%.2f",
            ),
        },
    )


def _render_additional_cost_editor():
    frame = pd.DataFrame(
        [
            {
                "Nome": "",
                "Tipo": "Valor fixo",
                "Valor": 0.0,
                "Base percentual": "Preço de venda",
            }
        ]
    )
    return st.data_editor(
        frame,
        key="margin_additional_costs_editor",
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        column_config={
            "Nome": st.column_config.TextColumn(),
            "Tipo": st.column_config.SelectboxColumn(
                options=["Valor fixo", "Percentual"]
            ),
            "Valor": st.column_config.NumberColumn(
                min_value=0.0,
                step=0.01,
                format="%.2f",
            ),
            "Base percentual": st.column_config.SelectboxColumn(
                options=["Preço de venda", "Receita após desconto"],
                help="Aplicada somente quando o tipo for Percentual.",
            ),
        },
    )


def _build_inputs(shipping_frame, additional_cost_frame):
    shipping_bands = (
        _shipping_bands_from_frame(shipping_frame)
        if shipping_frame is not None
        else (
            ShippingBand(
                minimum_price="0.00",
                maximum_price=None,
                amount=st.session_state["margin_shipping_amount"],
            ),
        )
    )
    return SimulationInputs(
        sale_price=st.session_state["margin_sale_price"],
        merchandise_cost=st.session_state["margin_merchandise_cost"],
        commission_percent=st.session_state["margin_commission_percent"],
        tax_percent=st.session_state["margin_tax_percent"],
        shipping_bands=shipping_bands,
        discount_amount=st.session_state["margin_discount_amount"],
        additional_costs=_additional_costs_from_frame(additional_cost_frame),
        fixed_expenses=st.session_state["margin_fixed_expenses"],
        projected_quantity=st.session_state["margin_projected_quantity"],
        allocate_fixed_expenses=st.session_state[
            "margin_allocate_fixed_expenses"
        ],
        marketplace=st.session_state["margin_marketplace"],
        ad_modality=st.session_state["margin_ad_modality"],
    )


def _render_cost_distribution(result):
    rows = [
        {
            "Componente": line["name"],
            "Valor": float(line["amount"]),
            "% do preço de venda": _percent(
                line["percentage_of_sale_price"]
            ),
        }
        for line in result["cost_breakdown"]
    ]
    if result["fixed_expenses"] and not result["allocate_fixed_expenses"]:
        st.caption(
            "Despesas fixas mantidas fora do rateio unitário: "
            f"{_currency(result['fixed_expenses'])} no cenário."
        )
    display_frame = pd.DataFrame(rows)
    st.dataframe(display_frame, hide_index=True, width="stretch")
    if result["sale_price"] == 0:
        st.info(
            "Os percentuais sobre o preço não se aplicam quando o preço de venda é zero."
        )
        return
    chart_frame = pd.DataFrame(
        [
            {
                "Componente": line["name"],
                "Valor": float(line["amount"]),
                "Percentual do preço": (
                    None
                    if line["percentage_of_sale_price"] is None
                    else float(line["percentage_of_sale_price"])
                ),
            }
            for line in result["cost_breakdown"]
        ]
    )
    chart = (
        alt.Chart(chart_frame)
        .mark_bar(cornerRadiusEnd=4, color="#E5B72F")
        .encode(
            x=alt.X("Valor:Q", title="Valor (R$)"),
            y=alt.Y("Componente:N", sort="-x", title=None),
            tooltip=[
                alt.Tooltip("Componente:N", title="Componente"),
                alt.Tooltip("Valor:Q", title="Valor (R$)", format=".2f"),
                alt.Tooltip(
                    "Percentual do preço:Q",
                    title="% do preço",
                    format=".2f",
                ),
            ],
        )
        .properties(height=max(180, 34 * len(rows)))
        .configure_view(stroke=None)
        .configure_axis(
            labelColor="#4F4F49",
            titleColor="#4F4F49",
            gridColor="#E5E5DF",
        )
    )
    with st.expander("Visualizar gráfico da distribuição dos custos"):
        st.altair_chart(chart, width="stretch")


def _render_comparison():
    saved = st.session_state[_COMPARISON_STATE_KEY]
    st.caption(
        "Adicionar um cenário é uma ação explícita. A comparação existe somente "
        "na sessão atual; nada é gravado no Xano nem salvo permanentemente."
    )
    if not saved:
        st.info("Adicione um cenário para iniciar a comparação desta sessão.")
        return

    rows = []
    for result in compare_scenarios(saved):
        rows.append(
            {
                "Cenário": result["name"],
                "Marketplace": result.get("marketplace", ""),
                "Modalidade": result.get("ad_modality", ""),
                "Preço": _currency(result["sale_price"]),
                "Custos": _currency(result["total_costs"]),
                "Lucro/un.": _currency(result["profit_per_unit"]),
                "Margem/un.": _percent(result["margin_percent"]),
                "Lucro projetado": _currency(result["projected_profit"]),
            }
        )
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    if st.button("Limpar comparação desta sessão", key="margin_clear_comparison"):
        st.session_state[_COMPARISON_STATE_KEY] = []
        st.rerun()


def render_margin_simulator():
    _ensure_widget_defaults()
    st.markdown(
        "<div class='erp-breadcrumb'>CodBar / Análise</div>",
        unsafe_allow_html=True,
    )
    st.title("Simulador de margem e rentabilidade")
    st.caption(
        "Avalie preços e custos hipotéticos sem criar vendas ou movimentações de estoque."
    )
    st.info(
        "Comissão inicial de 12% e imposto de 10% são referências editáveis, "
        "não tarifas oficiais de marketplace nem apuração tributária definitiva. "
        "O frete começa em R$ 0,00; informe o valor aplicável à sua operação."
    )

    st.subheader("1. Simulação básica")
    with st.container(border=True):
        primary_columns = st.columns(2)
        with primary_columns[0]:
            st.number_input(
                "Custo de compra do produto (R$) *",
                min_value=0.0,
                step=0.01,
                format="%.2f",
                key="margin_merchandise_cost",
                help="Obrigatório para calcular a rentabilidade do produto.",
            )
        with primary_columns[1]:
            st.number_input(
                "Preço de venda pretendido (R$) *",
                min_value=0.0,
                step=0.01,
                format="%.2f",
                key="margin_sale_price",
                help="Obrigatório para calcular a rentabilidade do produto.",
            )
        fee_columns = st.columns(2)
        with fee_columns[0]:
            st.number_input(
                "Comissão do marketplace (%)",
                min_value=0.0,
                max_value=100.0,
                step=0.1,
                format="%.2f",
                key="margin_commission_percent",
                help="Percentual aplicado ao preço de venda.",
            )
            st.number_input(
                "Imposto (%)",
                min_value=0.0,
                max_value=100.0,
                step=0.1,
                format="%.2f",
                key="margin_tax_percent",
                help=(
                    "Percentual estimado aplicado ao preço de venda; não "
                    "substitui a apuração tributária."
                ),
            )
        with fee_columns[1]:
            st.number_input(
                "Frete / operação (R$)",
                min_value=0.0,
                step=0.01,
                format="%.2f",
                key="margin_shipping_amount",
                help="Opcional; pode ser zero e não tem tarifa padrão universal.",
            )

    _render_product_prefill()

    shipping_frame = None
    with st.expander("Configurações avançadas (opcionais)"):
        st.subheader("Marketplace e referência")
        marketplace_columns = st.columns(2)
        with marketplace_columns[0]:
            st.text_input("Marketplace", key="margin_marketplace")
        with marketplace_columns[1]:
            st.text_input("Modalidade do anúncio", key="margin_ad_modality")
        st.text_input("Produto (referência opcional)", key="margin_product_name")

        st.subheader("Projeção e descontos")
        advanced_columns = st.columns(2)
        with advanced_columns[0]:
            st.number_input(
                "Desconto por venda (R$)",
                min_value=0.0,
                step=0.01,
                format="%.2f",
                key="margin_discount_amount",
            )
            st.number_input(
                "Despesas fixas do cenário (R$)",
                min_value=0.0,
                step=0.01,
                format="%.2f",
                key="margin_fixed_expenses",
                help="São mantidas separadas das taxas variáveis.",
            )
        with advanced_columns[1]:
            st.number_input(
                "Quantidade projetada (vendas de uma unidade)",
                min_value=1,
                step=1,
                key="margin_projected_quantity",
            )
            st.checkbox(
                "Ratear despesas fixas pela quantidade projetada",
                key="margin_allocate_fixed_expenses",
            )

        st.radio(
            "Modo de cálculo",
            (
                "Informar preço e descobrir o lucro",
                "Definir meta e descobrir o preço necessário",
            ),
            key="margin_mode",
        )
        if st.session_state["margin_mode"] == "Definir meta e descobrir o preço necessário":
            target_columns = st.columns(2)
            with target_columns[0]:
                st.selectbox(
                    "Meta",
                    ("Lucro desejado por unidade", "Margem líquida desejada"),
                    key="margin_target_type",
                )
            with target_columns[1]:
                if st.session_state["margin_target_type"] == "Lucro desejado por unidade":
                    st.number_input(
                        "Lucro desejado por unidade (R$)",
                        min_value=0.0,
                        step=0.01,
                        format="%.2f",
                        key="margin_target_profit",
                    )
                else:
                    st.number_input(
                        "Margem líquida desejada (%)",
                        min_value=0.0,
                        max_value=100.0,
                        step=0.1,
                        format="%.2f",
                        key="margin_target_percent",
                    )

        st.markdown("**Frete avançado por faixa de preço**")
        use_shipping_bands = st.checkbox(
            "Usar faixas de envio por preço (substitui o frete fixo)",
            key="margin_use_shipping_bands",
        )
        if use_shipping_bands:
            st.caption(
                "As faixas usam limite mínimo inclusivo e máximo exclusivo; "
                "deixe o máximo vazio na faixa final."
            )
            shipping_frame = _render_shipping_editor(
                st.session_state["margin_shipping_amount"]
            )

        st.markdown("**Custos adicionais**")
        st.caption(
            "Cada percentual pode incidir sobre o preço de venda ou sobre a receita "
            "após desconto. Custos fixos são valores por venda."
        )
        additional_cost_frame = _render_additional_cost_editor()

    inputs = None
    result = None
    inverse_error = None
    try:
        inputs = _build_inputs(shipping_frame, additional_cost_frame)
        evaluated_inputs = inputs
        if st.session_state["margin_mode"] == "Definir meta e descobrir o preço necessário":
            if st.session_state["margin_target_type"] == "Lucro desejado por unidade":
                target_price = price_for_target_profit(
                    inputs,
                    st.session_state["margin_target_profit"],
                )
            else:
                target_price = price_for_target_margin(
                    inputs,
                    st.session_state["margin_target_percent"],
                )
            evaluated_inputs = replace(inputs, sale_price=target_price)
        result = simulate(evaluated_inputs)
    except NoPriceSolutionError as error:
        inverse_error = str(error)
        try:
            result = simulate(inputs)
        except (TypeError, ValueError):
            result = None
    except (TypeError, ValueError) as error:
        st.error(str(error))

    if inverse_error:
        st.warning(inverse_error)

    if result is not None:
        st.subheader("2. Resultado estimado")
        price_label = (
            "Preço de referência (meta indisponível)"
            if inverse_error
            else "Preço considerado"
        )
        st.markdown(
            f"**{price_label}:** {_currency(result['sale_price'])}"
        )
        profit_metrics = st.columns(3)
        profit_metrics[0].metric(
            "Lucro estimado por venda",
            _currency(result["profit_per_unit"]),
        )
        profit_metrics[1].metric(
            "Margem de lucro sobre a receita",
            _percent(result["margin_percent"]),
        )
        profit_metrics[2].metric(
            "Total de custos por venda",
            _currency(result["total_costs"]),
        )
        st.caption(
            "Lucro estimado com base nos dados informados. A margem é calculada "
            "sobre a receita da venda após desconto."
        )
        st.caption(
            "Custos incluem compra, comissão, imposto, frete e custos adicionais; "
            "despesas fixas avançadas são apresentadas separadamente."
        )
        st.caption(
            "Contribuição antes das despesas fixas: "
            f"{_currency(result['profit_before_fixed'])} por venda."
        )
        _render_cost_distribution(result)

        if result["fixed_expenses"] or result["projected_quantity"] > 1:
            projection_metrics = st.columns(2)
            projection_metrics[0].metric(
                "Despesas fixas do cenário",
                _currency(result["fixed_expenses"]),
            )
            projection_metrics[1].metric(
                "Lucro projetado total",
                _currency(result["projected_profit"]),
            )
            st.caption(
                "As metas unitárias incluem rateio fixo somente quando ativado; "
                "a projeção total sempre desconta as despesas fixas."
            )

        with st.expander("Preço mínimo, projeções e comparação (avançado)"):
            try:
                minimum_price = minimum_price_without_loss(inputs)
                st.metric(
                    "Preço mínimo para não gerar prejuízo",
                    _currency(minimum_price),
                )
            except NoPriceSolutionError as error:
                st.info(str(error))
            st.text_input(
                "Identificação do cenário para comparação",
                key="margin_scenario_name",
            )
            if st.button(
                "Adicionar cenário à comparação desta sessão",
                key="margin_save_scenario",
                disabled=bool(inverse_error),
            ):
                scenario_name = st.session_state["margin_scenario_name"].strip()
                if not scenario_name:
                    st.error("Informe um nome para o cenário.")
                elif inputs is not None:
                    saved_inputs = replace(inputs, sale_price=result["sale_price"])
                    st.session_state[_COMPARISON_STATE_KEY].append(
                        (scenario_name, saved_inputs)
                    )
                    st.success(
                        "Cenário adicionado somente à comparação desta sessão."
                    )
            _render_comparison()
    elif inputs is not None:
        st.info("Corrija os campos inválidos para calcular a simulação.")
