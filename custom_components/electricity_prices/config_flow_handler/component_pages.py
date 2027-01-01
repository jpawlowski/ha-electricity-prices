"""The pages that take price components, for the setup and for the menu of a home."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import probatio

from custom_components.electricity_prices.const import CONF_AUTOMATIC_TAXES, CONF_HOURLY_BILLING
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponentArea as Area,
    ElectricityPricesComponentKind as Kind,
)
from custom_components.electricity_prices.logic.price.templates import get_area_template
from custom_components.electricity_prices.logic.price.value_change import (
    change_from,
    get_entries_after,
    get_entries_from,
    put_ended_last,
)
from custom_components.electricity_prices.utils.price_settings import AREA_KEYS, area_entries, fees_missing
from homeassistant.util import dt as dt_util

from .fee_texts import fees_text, unit_placeholders
from .schemas.price_components import from_form, get_price_components_schema, to_form
from .validators import validate_price_components

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from datetime import date

    from custom_components.electricity_prices.api import ElectricityPricesPriceBasis
    from custom_components.electricity_prices.utils.price_settings import ElectricityPricesFeesPlace


@dataclass(frozen=True, slots=True)
class ElectricityPricesComponentsPage:
    """What a page with price components shows, or what it saves once the input is right."""

    saved: dict[str, Any] | None
    """The settings to put into the options of the home, None while the page has to be shown."""
    schema: probatio.Schema
    errors: dict[str, str]
    placeholders: dict[str, str]


def components_page(
    options: Mapping[str, Any],
    areas: Collection[Area],
    basis: ElectricityPricesPriceBasis,
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    user_input: Mapping[str, Any] | None,
    *,
    automatic: bool | None = None,
    with_hourly: bool = False,
) -> ElectricityPricesComponentsPage:
    """
    Return the page with the lists of some areas, prefilled for the country while nothing is saved.

    Args:
        options: The settings of the home.
        areas: The areas whose lists it shows.
        basis: What the prices of its source contain.
        place: Where the household pays its fees.
        texts: The `selector` translations of the integration.
        user_input: What the form returned, or None to show it for the first time.
        automatic: Whether the official taxes count, or None for a page without that switch.
        with_hourly: Whether the page asks if the contract bills by the hour.

    """
    stored = {area: stored_entries(options, area, basis, place) for area in areas}
    today = dt_util.now().date()
    entered = {area: to_form(put_ended_last(entries, today), texts) for area, entries in stored.items()}
    hourly = bool(options.get(CONF_HOURLY_BILLING))
    error = None
    saved = None
    if user_input is not None:
        entered = {area: user_input.get(AREA_KEYS[area]) or [] for area in areas}
        lists = {area: from_form(entries, texts, stored[area]) for area, entries in entered.items()}
        if with_hourly:
            hourly = user_input[CONF_HOURLY_BILLING]
        error = next(filter(None, map(validate_price_components, lists.values())), None)
        if error is None:
            saved = {AREA_KEYS[area]: entries for area, entries in lists.items()}
            saved |= {CONF_HOURLY_BILLING: hourly} if with_hourly else {}
            saved |= {} if automatic is None else {CONF_AUTOMATIC_TAXES: automatic}
    return ElectricityPricesComponentsPage(
        saved=saved,
        schema=_schema(entered, basis, place, texts, automatic=automatic, hourly=hourly if with_hourly else None),
        errors={"base": error} if error else {},
        placeholders=_entering(place, texts),
    )


def change_page(
    options: Mapping[str, Any],
    area: Area,
    day: date,
    basis: ElectricityPricesPriceBasis,
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    user_input: Mapping[str, Any] | None,
) -> ElectricityPricesComponentsPage:
    """
    Return the page that takes the components of an area from a day on.

    It starts with everything that counts on that day or later, so entries that start later are seen and not lost.

    Args:
        options: The settings of the home.
        area: The area that changes.
        day: The first day of the new values.
        basis: What the prices of its source contain.
        place: Where the household pays its fees.
        texts: The `selector` translations of the integration.
        user_input: What the form returned, or None to show it for the first time.

    """
    stored = stored_entries(options, area, basis, place)
    before = get_entries_from(stored, day)
    entered = to_form(before, texts)
    later = ", ".join(entry["name"] for entry in to_form(get_entries_after(before, day), texts))
    error = None
    saved = None
    if user_input is not None:
        entered = user_input.get(AREA_KEYS[area]) or []
        entries = change_from(stored, from_form(entered, texts, before), day)
        error = validate_price_components(entries)
        saved = None if error else {AREA_KEYS[area]: entries}
    return ElectricityPricesComponentsPage(
        saved=saved,
        schema=_schema({area: entered}, basis, place, texts, automatic=None, hourly=None),
        errors={"base": error} if error else {},
        placeholders=_entering(place, texts)
        | {"later": f"\n\n{fees_text(texts, 'later', entries=later)}" if later else ""},
    )


def stored_entries(
    options: Mapping[str, Any],
    area: Area,
    basis: ElectricityPricesPriceBasis,
    place: ElectricityPricesFeesPlace,
) -> list[dict[str, Any]]:
    """Return the list of an area to start a page with. While no fees are entered, an empty one starts anew."""
    entries = area_entries(options, area, basis, place)
    if entries or area == Area.TAXES or not fees_missing(options, basis):
        return entries
    return get_area_template(area, place.country, place.zone, place.currency, basis.includes)


def _schema(
    entered: Mapping[Area, list[dict[str, Any]]],
    basis: ElectricityPricesPriceBasis,
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    *,
    automatic: bool | None,
    hourly: bool | None,
) -> probatio.Schema:
    """Return the form with the lists of some areas."""
    taxes = get_area_template(Area.TAXES, place.country, place.zone, place.currency, ())
    return get_price_components_schema(
        entered,
        automatic=automatic,
        hourly=hourly,
        has_exchange_price=basis.has_exchange_price,
        vat_in_grid=all(entry["kind"] != Kind.VAT for entry in taxes),
        texts=texts,
    )


def _entering(place: ElectricityPricesFeesPlace, texts: Mapping[str, str]) -> dict[str, str]:
    """Return what every page says about entering amounts."""
    return {"entering": fees_text(texts, "entering", **unit_placeholders(place.currency))}
