"""
The question for fees and taxes where the prices of a source come without.

A source with bare prices, such as the exchange, leaves every price too low until the components are entered. So the
setup, adding a home and moving a home to such a source end with the question, and the menu of the home says so as long
as it was put off.
"""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import (
    CONF_AUTOMATIC_TAXES,
    CONF_FEES_ANSWER,
    CONF_HOME,
    CONF_OPTIONS,
    CONF_TAX_COMPONENTS,
    DOMAIN,
    FEES_BARE,
    FEES_BARE_WITH_VAT,
    FEES_LATER,
)
from custom_components.electricity_prices.logic.price.components import ElectricityPricesComponentArea as Area
from custom_components.electricity_prices.utils.home_config import country_of, fees_place
from custom_components.electricity_prices.utils.price_settings import (
    AREA_KEYS,
    lacks_fees,
    uses_automatic_taxes,
    vat_components,
)
from custom_components.electricity_prices.utils.translations import async_load_translations
from homeassistant.helpers.translation import async_get_translations

from .component_pages import components_page
from .fee_texts import automatic_taxes_text, fees_text
from .language import ElectricityPricesDialogLanguage
from .validators import find_high_amounts

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesProvider
    from homeassistant.config_entries import ConfigSubentryData


class ElectricityPricesFeesSteps(ElectricityPricesDialogLanguage):
    """
    Ask for the fees and taxes of each new home, one after the other, before the flow goes on.

    Mixed into the config flow and the flow of a home. Each has to say in `_async_fees_done()` what comes after.
    """

    _fees_homes: list[ConfigSubentryData]
    _fees_done: list[ConfigSubentryData]
    _fees_provider: type[ElectricityPricesProvider]
    # What the question adds where it stands between the user and something else than a new home
    _fees_note = ""
    # The components with amounts that look like cents, once the user was asked about them
    _fees_asked_about: list[dict[str, Any]] | None = None

    async def _async_ask_fees(self, provider: type[ElectricityPricesProvider], homes: list[ConfigSubentryData]) -> Any:
        """
        Ask for the fees of these homes, where their source leaves them out.

        Whether the official taxes count is settled here for each home that has no list of its own.
        """
        self._fees_provider = provider
        homes = [self._with_automatic_taxes(home) for home in homes]
        self._fees_homes = [
            home for home in homes if lacks_fees(provider.price_basis(country_of(home["data"][CONF_HOME])))
        ]
        self._fees_done = [home for home in homes if home not in self._fees_homes]
        return await self._async_next_fees()

    def _with_automatic_taxes(self, home: ConfigSubentryData) -> ConfigSubentryData:
        """Return a home that says whether the official taxes count: where nothing else tells what has to be paid."""
        data = home["data"]
        options = data[CONF_OPTIONS]
        if options.get(CONF_AUTOMATIC_TAXES) or options.get(CONF_TAX_COMPONENTS):
            return home
        basis = self._fees_provider.price_basis(country_of(data[CONF_HOME]))
        place = fees_place(data[CONF_HOME], self._fees_provider, self.hass.config.country)
        automatic = lacks_fees(basis) and place.has_official_amounts
        return {**home, "data": {**data, CONF_OPTIONS: {**options, CONF_AUTOMATIC_TAXES: automatic}}}

    async def _async_fees_done(self, homes: list[ConfigSubentryData]) -> Any:
        """Go on with the homes, whose options hold the answers."""
        raise NotImplementedError

    async def async_step_fees(self, user_input: dict[str, Any] | None = None) -> Any:
        """Ask whether to enter fees and taxes now, later, or to use the bare price."""
        data = self._fees_homes[0]["data"]
        place = fees_place(data[CONF_HOME], self._fees_provider, self.hass.config.country)
        with_vat = ["fees_bare_with_vat"] if vat_components(data[CONF_OPTIONS], place) else []
        return self.async_show_menu(
            step_id="fees",
            menu_options=["fees_components", "fees_later", "fees_bare", *with_vat],
            description_placeholders={"home": self._fees_homes[0]["title"], "note": self._fees_note},
        )

    async def async_step_fees_components(self, user_input: dict[str, Any] | None = None) -> Any:
        """Take the price components of the home."""
        home = self._fees_homes[0]
        options = home["data"][CONF_OPTIONS]
        basis = self._fees_provider.price_basis(country_of(home["data"][CONF_HOME]))
        place = fees_place(home["data"][CONF_HOME], self._fees_provider, self.hass.config.country)
        await async_load_translations(self.hass, self._language)
        texts = await async_get_translations(self.hass, self._language, "selector", {DOMAIN})
        automatic = uses_automatic_taxes(options, place)
        areas = [area for area in Area if not (automatic and area == Area.TAXES)]
        page = components_page(options, areas, basis, place, texts, user_input, with_hourly=True)
        if page.saved is not None:
            entered = [entry for area in areas for entry in page.saved[AREA_KEYS[area]]]
            if entered == self._fees_asked_about or not find_high_amounts(entered, place.currency):
                return await self._async_answer_fees(page.saved)
            # Nothing after this page would show it. The same amounts a second time are meant
            self._fees_asked_about = entered
            page.errors["base"] = "high_amounts"
        taxes = (
            f"{automatic_taxes_text(basis, place, texts, self._language)}\n\n{fees_text(texts, 'own_taxes_later')}"
            if automatic
            else ""
            if place.has_official_amounts
            else fees_text(texts, "no_table")
        )
        return self.async_show_form(
            step_id="fees_components",
            data_schema=page.schema,
            errors=page.errors,
            description_placeholders=page.placeholders
            | {
                "home": home["title"],
                "note": self._fees_note,
                "taxes": f"\n\n{taxes}" if taxes else "",
            },
        )

    async def async_step_fees_later(self, user_input: dict[str, Any] | None = None) -> Any:
        """Put the fees off."""
        return await self._async_answer_fees({CONF_FEES_ANSWER: FEES_LATER})

    async def async_step_fees_bare(self, user_input: dict[str, Any] | None = None) -> Any:
        """Use the bare price on purpose."""
        return await self._async_answer_fees({CONF_FEES_ANSWER: FEES_BARE})

    async def async_step_fees_bare_with_vat(self, user_input: dict[str, Any] | None = None) -> Any:
        """Use the bare price with VAT on purpose."""
        return await self._async_answer_fees({CONF_FEES_ANSWER: FEES_BARE_WITH_VAT})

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
