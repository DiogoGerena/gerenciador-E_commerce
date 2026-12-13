"""Pure calculations for hypothetical e-commerce margin scenarios."""

import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from typing import Mapping, Sequence


_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")
_MAX_PRICE_CENTS = 10**14


@dataclass(frozen=True)
class ShippingBand:
    minimum_price: object
    maximum_price: object = None
    amount: object = Decimal("0.00")


@dataclass(frozen=True)
class AdditionalCost:
    name: str
    value: object
    kind: str = "fixed"
    base: str = "sale_price"


DEFAULT_SHIPPING_BANDS = (
    ShippingBand(
        minimum_price=Decimal("0.00"),
        maximum_price=None,
        amount=Decimal("0.00"),
    ),
)


@dataclass(frozen=True)
class SimulationInputs:
    sale_price: object = Decimal("21.90")
    merchandise_cost: object = Decimal("6.00")
    commission_percent: object = Decimal("12")
    tax_percent: object = Decimal("10")
    shipping_bands: Sequence[ShippingBand] = field(
        default_factory=lambda: DEFAULT_SHIPPING_BANDS
    )
    discount_amount: object = Decimal("0.00")
    additional_costs: Sequence[AdditionalCost] = field(default_factory=tuple)
    fixed_expenses: object = Decimal("0.00")
    projected_quantity: int = 1
    allocate_fixed_expenses: bool = False
    marketplace: str = "Personalizado"
    ad_modality: str = "Não especificada"


class NoPriceSolutionError(ValueError):
    """Raised when no configured shipping band can meet a price target."""


def _decimal(value, label):
    if value is None or isinstance(value, bool):
        raise ValueError(f"{label} deve ser um valor numérico válido.")
    try:
        result = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError, AttributeError):
        raise ValueError(f"{label} deve ser um valor numérico válido.") from None
    if not result.is_finite():
        raise ValueError(f"{label} deve ser um valor finito.")
    return result


def _money(value):
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _nonnegative_money(value, label):
    decimal_value = _decimal(value, label)
    if decimal_value < 0:
        raise ValueError(f"{label} não pode ser negativo.")
    return _money(decimal_value)


def _percentage(value, label):
    result = _decimal(value, label)
    if result < 0 or result > _HUNDRED:
        raise ValueError(f"{label} deve estar entre 0% e 100%.")
    return result


def _normalize_shipping_bands(bands):
    if not isinstance(bands, (list, tuple)) or not bands:
        raise ValueError("Configure ao menos uma faixa de envio.")

    normalized = []
    for band in bands:
        if not isinstance(band, ShippingBand):
            raise ValueError("Cada faixa de envio deve ser válida.")
        minimum = _nonnegative_money(band.minimum_price, "Preço mínimo da faixa")
        maximum = (
            None
            if band.maximum_price is None
            else _nonnegative_money(band.maximum_price, "Preço máximo da faixa")
        )
        amount = _nonnegative_money(band.amount, "Valor do envio")
        if maximum is not None and maximum <= minimum:
            raise ValueError(
                "O preço máximo da faixa deve ser maior que o preço mínimo."
            )
        normalized.append(ShippingBand(minimum, maximum, amount))

    normalized.sort(key=lambda item: item.minimum_price)
    for previous, current in zip(normalized, normalized[1:]):
        if previous.maximum_price is None:
            raise ValueError("Uma faixa sem limite máximo deve ser a última.")
        if current.minimum_price < previous.maximum_price:
            raise ValueError("As faixas de envio não podem se sobrepor.")
    return tuple(normalized)


def _normalize_additional_costs(costs):
    if not isinstance(costs, (list, tuple)):
        raise ValueError("Os custos adicionais devem ser uma lista.")

    reserved_names = {
        "mercadoria",
        "custodamercadoria",
        "comissao",
        "comissaomarketplace",
        "imposto",
        "tributo",
        "envio",
        "frete",
    }
    normalized = []
    seen_names = set()
    for cost in costs:
        if not isinstance(cost, AdditionalCost):
            raise ValueError("Cada custo adicional deve ser válido.")
        name = cost.name.strip() if isinstance(cost.name, str) else ""
        if not name:
            raise ValueError("Informe o nome de cada custo adicional.")
        name_key = "".join(
            character
            for character in unicodedata.normalize("NFKD", name).casefold()
            if character.isalnum()
        )
        if name_key in reserved_names:
            raise ValueError(
                f"'{name}' já é calculado em um componente separado."
            )
        if name_key in seen_names:
            raise ValueError(f"O custo adicional '{name}' está duplicado.")
        seen_names.add(name_key)
        if cost.kind not in {"fixed", "percentage"}:
            raise ValueError(
                f"O tipo do custo adicional '{name}' é inválido."
            )
        if cost.base not in {"sale_price", "net_revenue"}:
            raise ValueError(f"A base do custo adicional '{name}' é inválida.")
        if cost.kind == "fixed":
            value = _nonnegative_money(cost.value, f"Custo adicional {name}")
        else:
            value = _percentage(cost.value, f"Percentual de {name}")
        normalized.append(AdditionalCost(name, value, cost.kind, cost.base))
    return tuple(normalized)


def _normalize_inputs(inputs, sale_price=None):
    if not isinstance(inputs, SimulationInputs):
        raise ValueError("Os dados da simulação são inválidos.")

    price = _nonnegative_money(
        inputs.sale_price if sale_price is None else sale_price,
        "Preço de venda",
    )
    merchandise = _nonnegative_money(
        inputs.merchandise_cost,
        "Custo da mercadoria",
    )
    discount = _nonnegative_money(inputs.discount_amount, "Desconto")
    if discount > price:
        raise ValueError("O desconto não pode superar o preço de venda.")

    commission = _percentage(inputs.commission_percent, "Comissão")
    tax = _percentage(inputs.tax_percent, "Imposto")
    fixed_expenses = _nonnegative_money(
        inputs.fixed_expenses,
        "Despesas fixas",
    )
    quantity = inputs.projected_quantity
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        raise ValueError("A quantidade projetada deve ser um inteiro positivo.")
    if not isinstance(inputs.allocate_fixed_expenses, bool):
        raise ValueError("A opção de rateio das despesas fixas é inválida.")

    return {
        "sale_price": price,
        "merchandise_cost": merchandise,
        "commission_percent": commission,
        "tax_percent": tax,
        "shipping_bands": _normalize_shipping_bands(inputs.shipping_bands),
        "discount_amount": discount,
        "additional_costs": _normalize_additional_costs(
            inputs.additional_costs
        ),
        "fixed_expenses": fixed_expenses,
        "projected_quantity": quantity,
        "allocate_fixed_expenses": inputs.allocate_fixed_expenses,
    }


def _shipping_for_price(price, bands):
    for band in bands:
        if (
            price >= band.minimum_price
            and (
                band.maximum_price is None
                or price < band.maximum_price
            )
        ):
            return band.amount
    raise ValueError("O preço não pertence a nenhuma faixa de envio configurada.")


def _percent_cost(base, percent):
    return _money(base * percent / _HUNDRED)


def _percentage_of_price(amount, sale_price):
    if sale_price == 0:
        return None
    return _money(amount / sale_price * _HUNDRED)


def simulate(inputs, *, sale_price=None):
    """Calculate unit economics and projected profit for one-item sales."""
    data = _normalize_inputs(inputs, sale_price=sale_price)
    price = data["sale_price"]
    net_revenue = _money(price - data["discount_amount"])
    shipping = _shipping_for_price(price, data["shipping_bands"])
    commission = _percent_cost(price, data["commission_percent"])
    tax = _percent_cost(price, data["tax_percent"])

    cost_lines = [
        {"name": "Mercadoria", "amount": data["merchandise_cost"]},
        {"name": "Comissão", "amount": commission},
        {"name": "Envio", "amount": shipping},
        {"name": "Imposto", "amount": tax},
    ]
    additional_cost_total = Decimal("0.00")
    for cost in data["additional_costs"]:
        base_amount = (
            price if cost.base == "sale_price" else net_revenue
        )
        amount = (
            cost.value
            if cost.kind == "fixed"
            else _percent_cost(base_amount, cost.value)
        )
        amount = _money(amount)
        additional_cost_total += amount
        cost_lines.append({"name": cost.name, "amount": amount})

    total_costs = _money(
        sum((line["amount"] for line in cost_lines), Decimal("0.00"))
    )
    contribution = _money(net_revenue - total_costs)
    fixed_expense_per_unit = (
        _money(data["fixed_expenses"] / data["projected_quantity"])
        if data["allocate_fixed_expenses"]
        else Decimal("0.00")
    )
    unit_profit = _money(contribution - fixed_expense_per_unit)
    margin_percent = (
        None
        if net_revenue == 0
        else _money(unit_profit / net_revenue * _HUNDRED)
    )
    projected_revenue = _money(net_revenue * data["projected_quantity"])
    projected_profit = _money(
        contribution * data["projected_quantity"] - data["fixed_expenses"]
    )
    projected_margin = (
        None
        if projected_revenue == 0
        else _money(projected_profit / projected_revenue * _HUNDRED)
    )

    for line in cost_lines:
        line["percentage_of_sale_price"] = _percentage_of_price(
            line["amount"],
            price,
        )
    if data["allocate_fixed_expenses"] and data["fixed_expenses"]:
        cost_lines.append(
            {
                "name": "Despesa fixa rateada",
                "amount": fixed_expense_per_unit,
                "percentage_of_sale_price": _percentage_of_price(
                    fixed_expense_per_unit,
                    price,
                ),
            }
        )

    return {
        "sale_price": price,
        "discount_amount": data["discount_amount"],
        "net_revenue": net_revenue,
        "merchandise_cost": data["merchandise_cost"],
        "commission": commission,
        "tax": tax,
        "shipping": shipping,
        "additional_costs": _money(additional_cost_total),
        "total_costs": total_costs,
        "fixed_expenses": data["fixed_expenses"],
        "fixed_expense_per_unit": fixed_expense_per_unit,
        "allocate_fixed_expenses": data["allocate_fixed_expenses"],
        "costs_with_allocated_fixed_per_unit": _money(
            total_costs + fixed_expense_per_unit
        ),
        "profit_before_fixed": contribution,
        "profit_per_unit": unit_profit,
        "margin_percent": margin_percent,
        "projected_quantity": data["projected_quantity"],
        "projected_revenue": projected_revenue,
        "projected_profit": projected_profit,
        "projected_margin_percent": projected_margin,
        "cost_breakdown": cost_lines,
        "marketplace": inputs.marketplace,
        "ad_modality": inputs.ad_modality,
    }


def _price_in_band(price_cents, band):
    price = Decimal(price_cents) / _HUNDRED
    return (
        price >= band.minimum_price
        and (band.maximum_price is None or price < band.maximum_price)
    )


def _target_met(result, target_kind, target):
    if target_kind == "profit":
        if result["profit_per_unit"] < target:
            return False
        if result["allocate_fixed_expenses"]:
            projected_target = target * result["projected_quantity"]
            return result["projected_profit"] >= projected_target
        return True
    if target_kind == "projected_profit":
        return result["projected_profit"] >= target
    if result["margin_percent"] is None or result["margin_percent"] < target:
        return False
    if result["allocate_fixed_expenses"]:
        return (
            result["projected_margin_percent"] is not None
            and result["projected_margin_percent"] >= target
        )
    return True


def _solve_price(inputs, target_kind, target):
    data = _normalize_inputs(inputs)
    percent_cost_on_price = data["commission_percent"] + data["tax_percent"]
    percent_cost_on_net = Decimal("0")
    for cost in data["additional_costs"]:
        if cost.kind == "percentage":
            if cost.base == "sale_price":
                percent_cost_on_price += cost.value
            else:
                percent_cost_on_net += cost.value

    target_rate = (
        target / _HUNDRED if target_kind == "margin" else Decimal("0")
    )
    contribution_slope = (
        Decimal("1")
        - percent_cost_on_price / _HUNDRED
        - percent_cost_on_net / _HUNDRED
        - target_rate
    )
    discount_cents = int(
        (data["discount_amount"] * _HUNDRED).to_integral_value(
            rounding=ROUND_CEILING
        )
    )
    candidates = []

    for band in data["shipping_bands"]:
        minimum_cents = int(
            (band.minimum_price * _HUNDRED).to_integral_value(
                rounding=ROUND_CEILING
            )
        )
        minimum_cents = max(minimum_cents, discount_cents)
        maximum_cents = (
            None
            if band.maximum_price is None
            else int(
                (band.maximum_price * _HUNDRED).to_integral_value(
                    rounding=ROUND_CEILING
                )
            )
            - 1
        )
        if maximum_cents is not None and minimum_cents > maximum_cents:
            continue

        def result_at(price_cents):
            if not _price_in_band(price_cents, band):
                return None
            try:
                return simulate(
                    inputs,
                    sale_price=Decimal(price_cents) / _HUNDRED,
                )
            except ValueError:
                return None

        def meets(price_cents):
            result = result_at(price_cents)
            return result is not None and _target_met(
                result,
                target_kind,
                target,
            )

        if meets(minimum_cents):
            candidates.append(minimum_cents)
            continue

        if contribution_slope <= 0:
            continue

        if maximum_cents is None:
            high_cents = max(minimum_cents + 1, 1)
            while high_cents < _MAX_PRICE_CENTS and not meets(high_cents):
                high_cents = min(
                    max(high_cents + 1, high_cents * 2),
                    _MAX_PRICE_CENTS,
                )
            if not meets(high_cents):
                continue
        else:
            high_cents = maximum_cents
            if not meets(high_cents):
                continue

        low_cents = minimum_cents
        while high_cents - low_cents > 1:
            middle_cents = (low_cents + high_cents) // 2
            if meets(middle_cents):
                high_cents = middle_cents
            else:
                low_cents = middle_cents

        candidate = high_cents
        for _ in range(1000):
            previous = candidate - 1
            if previous < minimum_cents or not meets(previous):
                break
            candidate = previous
        candidates.append(candidate)

    if not candidates:
        raise NoPriceSolutionError(
            "Não há preço nas faixas de envio configuradas que atinja a meta."
        )
    return _money(Decimal(min(candidates)) / _HUNDRED)


def minimum_price_without_loss(inputs):
    """Find the lowest price with non-negative projected profit."""
    return _solve_price(inputs, "projected_profit", Decimal("0.00"))


def price_for_target_profit(inputs, desired_profit):
    target = _nonnegative_money(desired_profit, "Lucro desejado")
    return _solve_price(inputs, "profit", target)


def price_for_target_margin(inputs, desired_margin_percent):
    target = _percentage(desired_margin_percent, "Margem desejada")
    return _solve_price(inputs, "margin", target)


def compare_scenarios(scenarios):
    """Return calculated results for named scenarios without storing them."""
    entries = scenarios.items() if isinstance(scenarios, Mapping) else scenarios
    results = []
    for name, inputs in entries:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Cada cenário comparado deve ter um nome.")
        results.append(
            {
                "name": name.strip(),
                **simulate(inputs),
            }
        )
    return results
