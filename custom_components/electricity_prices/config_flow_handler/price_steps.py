"""The menus of the price components of a home: one page for each area, and what guides through a change."""

from datetime import date
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import (
    CONF_AUTOMATIC_TAXES,
    CONF_FEES_ANSWER,
    CONF_TAX_COMPONENTS,
    DOMAIN,
    FEES_BARE,
    FEES_BARE_WITH_VAT,
    FEES_LATER,
)
from custom_components.electricity_prices.logic.price.components import ElectricityPricesComponentArea as Area
from custom_components.electricity_prices.utils.price_settings import (
    lacks_fees,
    uses_automatic_taxes,
    vat_components,
    wants_bare_price,
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .component_pages import change_page, components_page, stored_entries
from .fee_texts import (
    automatic_taxes_text,
    fees_hint,
    fees_text,
    format_day,
    included_text,
    own_taxes_text,
    price_example,
)
from .language import ElectricityPricesDialogLanguage
from .schemas import CONF_FIRST_DAY, get_bare_price_schema, get_first_day_schema

if TYPE_CHECKING:
    from datetime import datetime

    from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig
    from custom_components.electricity_prices.utils.price_settings import ElectricityPricesFeesPlace
    from homeassistant.config_entries import SubentryFlowResult


class ElectricityPricesPriceSteps(ElectricityPricesDialogLanguage):
    """Change what a household pays. Mixed into the flow of a home, which holds the settings and saves them."""

    _options: dict[str, Any]
    # The area that gets new values and their first day, while the user enters them
    _change: tuple[Area, date] | None = None
    # Whether the page of the taxes shows the list, which the form does not tell when it comes back empty
    _shows_tax_list = False

    if TYPE_CHECKING:

        @property
        def _home_config(self) -> ElectricityPricesHomeConfig: ...

        def _save_options_if_changed(self) -> None: ...

        def _current_interval(self, *, hourly: bool) -> tuple[datetime, float, float | None] | None: ...

        async def async_step_reconfigure(self, _user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
            """Show the menu of the home."""
            ...

    def _fees_place(self) -> ElectricityPricesFeesPlace:
        """Return where the household of the home pays its fees."""
        return self._home_config.fees_place(self.hass.config.country)

    async def _async_fees_texts(self) -> dict[str, str]:
        """Return the texts that the pages put together."""
        return await async_get_translations(self.hass, self._language, "selector", {DOMAIN})

    async def _async_fees_hint(self) -> str:
        """Return what the user should know about the fees of the home."""
        home = self._home_config
        texts = await self._async_fees_texts()
        return fees_hint(home.options, home.price_basis, self._fees_place(), texts, self._language)

    async def async_step_price_components(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Show how the price adds up, and the pages that change it."""
        home = self._home_config
        place = self._fees_place()
        texts = await self._async_fees_texts()
        notes = [await self._async_fees_hint()]
        if wants_bare_price(home.options, home.price_basis):
            notes.insert(0, fees_text(texts, "bare"))
        current = self._current_interval(hourly=home.bills_hourly)
        if current and not home.price_basis.has_exchange_price:
            current = (*current[:2], None)
        return self.async_show_menu(
            step_id="price_components",
            menu_options=[
                "supplier_components",
                "grid_components",
                "tax_components",
                "price_changes",
                "reconfigure",
            ],
            description_placeholders={
                "included": included_text(home.price_basis, texts),
                "example": price_example(
                    home.price_model(self.hass.config.country),
                    current,
                    home.source_name(self._language),
                    place.currency,
                    texts,
                    self._language,
                ),
                "notes": "".join(f"\n\n{note}" for note in notes if note),
            },
        )

    async def async_step_price_changes(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Show what guides through a change, apart from the pages with the entries."""
        return self.async_show_menu(
            step_id="price_changes",
            menu_options=[
                "supplier_change",
                "grid_change",
                *(["bare_price"] if lacks_fees(self._home_config.price_basis) else []),
                "price_components",
            ],
        )

    async def async_step_supplier_components(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Set what the supplier charges."""
        return await self._async_list_step("supplier_components", Area.SUPPLIER, user_input)

    async def async_step_grid_components(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Set what the grid costs, and what else depends on the place."""
        return await self._async_list_step("grid_components", Area.GRID, user_input)

    async def _async_list_step(self, step_id: str, area: Area, user_input: dict[str, Any] | None) -> SubentryFlowResult:
        """Take the list of an area."""
        page = components_page(
            self._options,
            [area],
            self._home_config.price_basis,
            self._fees_place(),
            await self._async_fees_texts(),
            user_input,
            with_hourly=area == Area.SUPPLIER,
        )
        if page.saved is not None:
            return await self._async_save_price(page.saved)
        return self.async_show_form(
            step_id=step_id, data_schema=page.schema, errors=page.errors, description_placeholders=page.placeholders
        )

    async def async_step_tax_components(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Let the integration keep the taxes and levies up to date, or take them as a list."""
        place = self._fees_place()
        basis = self._home_config.price_basis
        options = self._options
        automatic = uses_automatic_taxes(options, place)
        if user_input is not None and place.has_official_amounts:
            automatic = user_input[CONF_AUTOMATIC_TAXES]
            if automatic:
                options.pop(CONF_TAX_COMPONENTS, None)
                return await self._async_save_price({CONF_AUTOMATIC_TAXES: True})
            if not self._shows_tax_list:
                # The list starts with what has counted so far, and nothing is saved before the user has seen it
                user_input = None
                options = {key: value for key, value in options.items() if key != CONF_TAX_COMPONENTS}
        self._shows_tax_list = not automatic

        texts = await self._async_fees_texts()
        page = components_page(
            options,
            [] if automatic else [Area.TAXES],
            basis,
            place,
            texts,
            user_input,
            automatic=automatic if place.has_official_amounts else None,
        )
        if page.saved is not None:
            return await self._async_save_price(page.saved)
        if automatic:
            taxes = automatic_taxes_text(basis, place, texts, self._language)
        else:
            entries = stored_entries(options, Area.TAXES, basis, place)
            own = own_taxes_text(entries, place, texts, self._language, saved=CONF_TAX_COMPONENTS in options)
            taxes = "\n\n".join(filter(None, (own, page.placeholders["entering"])))
        return self.async_show_form(
            step_id="tax_components",
            data_schema=page.schema,
            errors=page.errors,
            description_placeholders={"included": included_text(basis, texts), "taxes": taxes},
        )

    async def async_step_supplier_change(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ask from which day on another supplier or price sheet counts."""
        return await self._async_change_step("supplier_change", Area.SUPPLIER, user_input)

    async def async_step_grid_change(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ask from which day on other grid fees count."""
        return await self._async_change_step("grid_change", Area.GRID, user_input)

    async def _async_change_step(
        self, step_id: str, area: Area, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        """Ask for the first day of new values, then for the values."""
        if user_input is not None:
            self._change = (area, date.fromisoformat(user_input[CONF_FIRST_DAY]))
            return await self.async_step_change_values()
        return self.async_show_form(step_id=step_id, data_schema=get_first_day_schema(dt_util.now().date()))

    async def async_step_change_values(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Take the values that count from the chosen day on."""
        assert self._change is not None
        area, day = self._change
        page = change_page(
            self._options,
            area,
            day,
            self._home_config.price_basis,
            self._fees_place(),
            await self._async_fees_texts(),
            user_input,
        )
        if page.saved is not None:
            return await self._async_save_price(page.saved)
        return self.async_show_form(
            step_id="change_values",
            data_schema=page.schema,
            errors=page.errors,
            description_placeholders=page.placeholders | {"day": format_day(day, self._language)},
        )

    async def async_step_bare_price(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Choose between the price to pay and the bare one of the exchange. The lists stay either way."""
        if user_input is not None:
            return await self._async_save_price({CONF_FEES_ANSWER: user_input[CONF_FEES_ANSWER]})
        with_vat = [FEES_BARE_WITH_VAT] if vat_components(self._options, self._fees_place()) else []
        answers = [FEES_LATER, FEES_BARE, *with_vat]
        chosen = self._options.get(CONF_FEES_ANSWER)
        # Without a VAT that is known, the price with VAT is the bare one
        fallback = FEES_BARE if chosen == FEES_BARE_WITH_VAT else FEES_LATER
        return self.async_show_form(
            step_id="bare_price",
            data_schema=get_bare_price_schema(answers, chosen if chosen in answers else fallback),
        )

    async def _async_save_price(self, settings: dict[str, Any]) -> SubentryFlowResult:
        """Save settings of the price and return to the menu, which shows what they make of it."""
        self._options.update(settings)
        self._save_options_if_changed()
        return await self.async_step_price_components()
