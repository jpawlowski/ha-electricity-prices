"""The check of the price components a user entered."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.logic.price.components import (
    PERCENT_KINDS,
    ElectricityPricesComponent,
    ElectricityPricesComponentKind,
    find_overlap,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


# Per kWh in the main unit of the currency. No single item of a bill comes near it, while most amounts in cents do
_HIGH_AMOUNT = {"CZK": 12, "DKK": 5, "HUF": 200, "NOK": 5, "PLN": 2, "RON": 2.5, "SEK": 5}
_HIGH_AMOUNT_ELSEWHERE = 0.5


def find_high_amounts(components: Iterable[Mapping[str, Any]], currency: str) -> list[tuple[Mapping[str, Any], float]]:
    """
    Return the components with an amount too high for a bill, most likely entered in cents, each with that amount.

    Args:
        components: The stored components.
        currency: ISO 4217 code of their amounts.

    """
    limit = _HIGH_AMOUNT.get(currency, _HIGH_AMOUNT_ELSEWHERE)
    result = []
    for component in components:
        amounts = [component.get("threshold"), None if component["kind"] in PERCENT_KINDS else component.get("value")]
        highest = max((abs(float(amount)) for amount in amounts if amount is not None), default=0.0)
        if highest > limit:
            result.append((component, highest))
    return result


def has_empty_fixed_price(components: Iterable[Mapping[str, Any]]) -> bool:
    """Return whether one of the components is a fixed price without a value, which would count for nothing."""
    return any(
        component["kind"] == ElectricityPricesComponentKind.FIXED_ENERGY and component.get("value") is None
        for component in components
    )


def has_fixed_price(components: Iterable[Mapping[str, Any]]) -> bool:
    """Return whether one of the components is a fixed price with a value."""
    return any(
        component["kind"] == ElectricityPricesComponentKind.FIXED_ENERGY and component.get("value") is not None
        for component in components
    )


def validate_price_components(components: Iterable[Mapping[str, Any]]) -> str | None:
    """Return the key of the form error for the first mistake, or None."""
    try:
        parsed = [ElectricityPricesComponent.from_dict(component) for component in components]
    except ValueError:
        return "invalid_window"
    if any(part.valid_from and part.valid_to and part.valid_to < part.valid_from for part in parsed):
        return "invalid_validity"
    if any(part.kind == ElectricityPricesComponentKind.SUPPORT and part.threshold <= 0 for part in parsed):
        return "missing_threshold"
    return "overlapping_components" if find_overlap(parsed) else None
