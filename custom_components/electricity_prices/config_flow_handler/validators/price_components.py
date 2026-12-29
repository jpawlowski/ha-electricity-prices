"""The check of the price components a user entered."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesComponentKind,
    find_overlap,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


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
