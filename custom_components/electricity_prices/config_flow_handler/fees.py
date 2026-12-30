"""
Fees and taxes: the page that takes the price components, and the question for them where the prices come without.

A source with bare prices, such as the exchange, leaves every price too low until the components are entered. So the
setup, adding a home and moving a home to such a source end with the question, and the menu of the home says so as long
as it was put off.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import probatio

from custom_components.electricity_prices.const import (
    CONF_FEES_ANSWER,
    CONF_HOME,
    CONF_HOURLY_BILLING,
    CONF_OPTIONS,
    CONF_PRICE_COMPONENTS,
    DOMAIN,
    FEES_BARE,
    FEES_LATER,
    format_price_unit_base,
    format_price_unit_subunit,
    get_default_currency_for_country,
    get_display_unit_factor,
)
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesComponentKind,
    ElectricityPricesPriceModel,
)
from custom_components.electricity_prices.logic.price.templates import get_component_template
from custom_components.electricity_prices.utils.home_config import country_of
from custom_components.electricity_prices.utils.providers import source_name
from custom_components.electricity_prices.utils.translations import async_load_translations
from homeassistant.helpers.translation import async_get_translations

from .schemas.price_components import (
    CONF_BARE_PRICE,
    CONF_COMPONENTS,
    from_form,
    get_price_components_schema,
    kind_label,
    to_form,
)
from .validators import validate_price_components

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesPriceBasis, ElectricityPricesProvider
    from homeassistant.config_entries import ConfigSubentryData
    from homeassistant.data_entry_flow import FlowHandler

    _Base = FlowHandler[Any, Any, Any]
else:
    _Base = object


@dataclass(frozen=True, slots=True)
class ElectricityPricesComponentsPage:
    """What the page of the price components shows, or what it saves once the input is right."""

    saved: dict[str, Any] | None
    """The settings to put into the options of the home, None while the page has to be shown."""
    schema: probatio.Schema
    errors: dict[str, str]
    placeholders: dict[str, str]


def price_components_page(
    options: Mapping[str, Any],
    basis: ElectricityPricesPriceBasis,
    country: str | None,
    currency: str,
    texts: Mapping[str, str],
    user_input: Mapping[str, Any] | None,
    *,
    with_switch: bool = False,
) -> ElectricityPricesComponentsPage:
    """
    Return the page of the price components of a home, prefilled for its country while nothing is saved.

    Args:
        options: The settings of the home.
        basis: What the prices of its source contain.
        country: ISO 3166-1 alpha-2 code, or None if unknown.
        currency: ISO 4217 code of its prices.
        texts: The `selector` translations of the integration.
        user_input: What the form returned, or None to show it for the first time.
        with_switch: Whether the page also shows and sets that the bare price is wanted.

    """
    display_factor = get_display_unit_factor(options)
    saved = options.get(CONF_PRICE_COMPONENTS)
    if saved is None:
        saved = get_component_template(country, basis.includes)
    entered = to_form(saved, display_factor, texts)
    hourly = bool(options.get(CONF_HOURLY_BILLING))
    bare = options.get(CONF_FEES_ANSWER) == FEES_BARE if with_switch else None
    errors: dict[str, str] = {}

    result = None
    if user_input is not None:
        entered = user_input.get(CONF_COMPONENTS) or []
        hourly = user_input[CONF_HOURLY_BILLING]
        components = from_form(entered, display_factor, texts, saved)
        if error := validate_price_components(components):
            errors["base"] = error
        else:
            result = {CONF_PRICE_COMPONENTS: components, CONF_HOURLY_BILLING: hourly}
            if with_switch:
                bare = bool(user_input.get(CONF_BARE_PRICE))
                # Entered amounts say otherwise, so the switch does not count then, and removing them brings the hint back
                result[CONF_FEES_ANSWER] = FEES_BARE if bare and _amounts_missing(result, basis) else FEES_LATER

    subunit = display_factor != 1
    notes = f"component.{DOMAIN}.selector.price_basis.options"
    parts = [kind_label(texts, kind) for kind in ElectricityPricesComponentKind if kind in basis.includes]
    included = ", ".join(parts) or texts[f"{notes}.nothing"]
    return ElectricityPricesComponentsPage(
        saved=result,
        schema=get_price_components_schema(
            entered, hourly=hourly, has_exchange_price=basis.has_exchange_price, texts=texts, bare=bare
        ),
        errors=errors,
        placeholders={
            "unit": format_price_unit_subunit(currency) if subunit else format_price_unit_base(currency),
            "included": included if basis.confirmed else f"{included} {texts[f'{notes}.unconfirmed']}",
        },
    )


def lacks_fees(basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether the prices of a source come without any fee or tax, so the household has to enter them."""
    return not basis.includes


def fees_missing(options: Mapping[str, Any], basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether prices are too low with these settings: nothing but VAT is entered, and that was not meant."""
    return lacks_fees(basis) and options.get(CONF_FEES_ANSWER) != FEES_BARE and _amounts_missing(options, basis)


def _amounts_missing(options: Mapping[str, Any], basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether nothing but VAT counts of what is entered."""
    model = ElectricityPricesPriceModel(
        components=tuple(map(ElectricityPricesComponent.from_dict, options.get(CONF_PRICE_COMPONENTS) or ())),
        included=frozenset(basis.includes),
    )
    return all(part.kind == ElectricityPricesComponentKind.VAT for part in model.counted)


class ElectricityPricesFeesSteps(_Base):
    """
    Ask for the fees and taxes of each new home, one after the other, before the flow goes on.

    Mixed into the config flow and the flow of a home. Each has to say in `_async_fees_done()` what comes after.
    """

    _fees_homes: list[ConfigSubentryData]
    _fees_done: list[ConfigSubentryData]
    _fees_provider: type[ElectricityPricesProvider]
    # What the question adds where it stands between the user and something else than a new home
    _fees_note = ""

    async def _async_ask_fees(self, provider: type[ElectricityPricesProvider], homes: list[ConfigSubentryData]) -> Any:
        """Ask for the fees of these homes, where their source leaves them out."""
        self._fees_provider = provider
        self._fees_homes = [
            home for home in homes if lacks_fees(provider.price_basis(country_of(home["data"][CONF_HOME])))
        ]
        self._fees_done = [home for home in homes if home not in self._fees_homes]
        return await self._async_next_fees()

    async def _async_fees_done(self, homes: list[ConfigSubentryData]) -> Any:
        """Go on with the homes, whose options hold the answers."""
        raise NotImplementedError

    async def async_step_fees(self, user_input: dict[str, Any] | None = None) -> Any:
        """Ask whether to enter fees and taxes now, later, or to use the bare price."""
        return self.async_show_menu(
            step_id="fees",
            menu_options=["fees_components", "fees_later", "fees_bare"],
            description_placeholders={"home": self._fees_homes[0]["title"], "note": self._fees_note},
        )

    async def async_step_fees_components(self, user_input: dict[str, Any] | None = None) -> Any:
        """Take the price components of the home."""
        home = self._fees_homes[0]
        data = home["data"]
        place = data[CONF_HOME]
        country = country_of(place)
        await async_load_translations(self.hass, self.hass.config.language)
        texts = await async_get_translations(self.hass, self.hass.config.language, "selector", {DOMAIN})
        options = dict(data[CONF_OPTIONS])
        # An empty list starts with that of the country, as a page that was never saved does
        if not options.get(CONF_PRICE_COMPONENTS):
            options.pop(CONF_PRICE_COMPONENTS, None)
        page = price_components_page(
            options,
            self._fees_provider.price_basis(country),
            country,
            place.get("currency") or get_default_currency_for_country(place.get("country")),
            texts,
            user_input,
        )
        if page.saved is not None:
            return await self._async_answer_fees(page.saved)
        return self.async_show_form(
            step_id="fees_components",
            data_schema=page.schema,
            errors=page.errors,
            description_placeholders=page.placeholders
            | {
                "home": home["title"],
                "provider": source_name(self._fees_provider, self.hass.config.language),
                "note": self._fees_note,
            },
        )

    async def async_step_fees_later(self, user_input: dict[str, Any] | None = None) -> Any:
        """Put the fees off."""
        return await self._async_answer_fees({CONF_FEES_ANSWER: FEES_LATER})

    async def async_step_fees_bare(self, user_input: dict[str, Any] | None = None) -> Any:
        """Use the bare price on purpose."""
        return await self._async_answer_fees({CONF_FEES_ANSWER: FEES_BARE})

    async def _async_answer_fees(self, answer: dict[str, Any]) -> Any:
        """Put the answer into the options of the home, and ask for the next one."""
        home = self._fees_homes.pop(0)
        data = {**home["data"], CONF_OPTIONS: {**home["data"][CONF_OPTIONS], **answer}}
        self._fees_done.append({**home, "data": data})
        return await self._async_next_fees()

    async def _async_next_fees(self) -> Any:
        """Ask for the next home, or go on."""
        if self._fees_homes:
            return await self.async_step_fees()
        return await self._async_fees_done(self._fees_done)
