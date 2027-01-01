"""What a household pays, from the settings of its home: the lists of the user and the official taxes and levies."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import (
    CONF_AUTOMATIC_TAXES,
    CONF_FEES_ANSWER,
    CONF_GRID_COMPONENTS,
    CONF_SUPPLIER_COMPONENTS,
    CONF_TAX_COMPONENTS,
    FEES_BARE,
    FEES_BARE_WITH_VAT,
)
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesComponentArea as Area,
    ElectricityPricesComponentKind as Kind,
    ElectricityPricesPriceModel,
)
from custom_components.electricity_prices.logic.price.templates import (
    get_area_template,
    get_official_components,
    get_official_vat,
    has_official_amounts,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesPriceBasis

AREA_KEYS = {
    Area.SUPPLIER: CONF_SUPPLIER_COMPONENTS,
    Area.GRID: CONF_GRID_COMPONENTS,
    Area.TAXES: CONF_TAX_COMPONENTS,
}
"""The setting with the list of each area."""


@dataclass(frozen=True, slots=True)
class ElectricityPricesFeesPlace:
    """
    Where a household pays its fees.

    Attributes:
        country: ISO 3166-1 alpha-2 code, or None if unknown.
        zone: The code of its price zone, or None if unknown.
        currency: ISO 4217 code of its prices.

    """

    country: str | None
    zone: str | None
    currency: str

    @property
    def has_official_amounts(self) -> bool:
        """Return whether the integration knows its taxes and levies, in the currency of its prices."""
        return has_official_amounts(self.country, self.currency)


def lacks_fees(basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether the prices of a source come without any fee or tax, so the household has to enter them."""
    return not basis.includes


def wants_bare_price(options: Mapping[str, Any], basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether the user wants the price at the exchange without fees, with or without VAT."""
    return lacks_fees(basis) and options.get(CONF_FEES_ANSWER) in (FEES_BARE, FEES_BARE_WITH_VAT)


def uses_automatic_taxes(options: Mapping[str, Any], place: ElectricityPricesFeesPlace) -> bool:
    """Return whether the official amounts count instead of the list of taxes."""
    return bool(options.get(CONF_AUTOMATIC_TAXES)) and place.has_official_amounts


def area_entries(
    options: Mapping[str, Any], area: Area, basis: ElectricityPricesPriceBasis, place: ElectricityPricesFeesPlace
) -> list[dict[str, Any]]:
    """Return the list of an area, or what it starts with as long as it was never saved."""
    saved = options.get(AREA_KEYS[area])
    if saved is None:
        return get_area_template(area, place.country, place.zone, place.currency, basis.includes)
    return list(saved)


def vat_components(
    options: Mapping[str, Any], place: ElectricityPricesFeesPlace
) -> tuple[ElectricityPricesComponent, ...]:
    """Return the VAT of a household, the official one before its own, or nothing where neither is known."""
    return get_official_vat(place.country, place.zone) or tuple(
        part
        for area in Area
        for part in _saved_components(options, area)
        if part.kind == Kind.VAT and part.value is not None
    )


def price_model_of(
    options: Mapping[str, Any], basis: ElectricityPricesPriceBasis, place: ElectricityPricesFeesPlace
) -> ElectricityPricesPriceModel:
    """
    Return how the price to pay follows from the one of the source.

    Args:
        options: The settings of the home.
        basis: What the prices of its source contain.
        place: Where the household pays its fees.

    """
    included = frozenset(basis.includes)
    if wants_bare_price(options, basis):
        with_vat = options[CONF_FEES_ANSWER] == FEES_BARE_WITH_VAT
        return ElectricityPricesPriceModel(components=vat_components(options, place) if with_vat else ())
    if uses_automatic_taxes(options, place):
        taxes = get_official_components(place.country, place.zone, place.currency, included)
    else:
        taxes = _saved_components(options, Area.TAXES)
    return ElectricityPricesPriceModel(
        components=(*_saved_components(options, Area.SUPPLIER), *_saved_components(options, Area.GRID), *taxes),
        included=included,
    )


def fees_missing(options: Mapping[str, Any], basis: ElectricityPricesPriceBasis) -> bool:
    """
    Return whether prices are too low with these settings, which was not meant.

    That is as long as no amount of the supplier or the grid is entered: taxes alone make no price.
    """
    return (
        lacks_fees(basis)
        and not wants_bare_price(options, basis)
        and all(
            part.value is None or part.kind == Kind.VAT
            for area in (Area.SUPPLIER, Area.GRID)
            for part in _saved_components(options, area)
        )
    )


def needs_fees(options: Mapping[str, Any], basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether to ask for fees before a home gets its prices from a source with these: some are not settled."""
    if not lacks_fees(basis) or wants_bare_price(options, basis):
        return False
    taxes_settled = options.get(CONF_AUTOMATIC_TAXES) or options.get(CONF_TAX_COMPONENTS)
    return not taxes_settled or fees_missing(options, basis)


def _saved_components(options: Mapping[str, Any], area: Area) -> tuple[ElectricityPricesComponent, ...]:
    """Return the saved components of an area."""
    return tuple(ElectricityPricesComponent.from_dict(entry, area) for entry in options.get(AREA_KEYS[area]) or ())
