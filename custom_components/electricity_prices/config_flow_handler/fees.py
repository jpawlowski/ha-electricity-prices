"""
Fees and taxes: the page that takes the price components, and the question for them where the prices come without.

A source with bare prices, such as the exchange, leaves every price too low until the components are entered. So the
setup, adding a home and moving a home to such a source end with the question, and the menu of the home says so as long
as it was put off.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self

import probatio

from custom_components.electricity_prices.const import (
    CONF_FEED_IN,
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
)
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesComponentKind,
    ElectricityPricesPriceModel,
)
from custom_components.electricity_prices.logic.price.official_fees import MARKETS, ElectricityPricesOfficialFee
from custom_components.electricity_prices.logic.price.templates import (
    find_ended_amounts,
    find_new_amounts,
    find_open_entries,
    get_component_template,
)
from custom_components.electricity_prices.utils.home_config import country_of, household_country, zone_of
from custom_components.electricity_prices.utils.providers import source_name
from custom_components.electricity_prices.utils.translations import async_load_translations
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .language import ElectricityPricesDialogLanguage
from .schemas.price_components import (
    CONF_BARE_PRICE,
    CONF_COMPONENTS,
    FEED_IN_KINDS_LABELS,
    PRICE_KINDS,
    from_form,
    get_price_components_schema,
    kind_label,
    to_form,
)
from .validators import find_high_amounts, validate_price_components

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from datetime import date

    from custom_components.electricity_prices.api import ElectricityPricesPriceBasis, ElectricityPricesProvider
    from homeassistant.config_entries import ConfigSubentryData
    from homeassistant.data_entry_flow import FlowHandler

    _Base = FlowHandler[Any, Any, Any]
else:
    _Base = object

DECIMAL_MARKS = {"de": ",", "nb": ",", "nl": ",", "sv": ","}
DATE_FORMATS = {"de": "%d.%m.%Y", "nb": "%d.%m.%Y", "nl": "%d-%m-%Y"}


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

    @classmethod
    def of(
        cls, home: Mapping[str, Any], provider: type[ElectricityPricesProvider], ha_country: str | None, currency: str
    ) -> Self:
        """Return the place of a home, which its source described."""
        return cls(household_country(home, provider, ha_country), zone_of(home), currency)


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
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    language: str,
    user_input: Mapping[str, Any] | None,
    *,
    with_switch: bool = False,
) -> ElectricityPricesComponentsPage:
    """
    Return the page of the price components of a home, prefilled for its country while nothing is saved.

    Args:
        options: The settings of the home.
        basis: What the prices of its source contain.
        place: Where the household pays its fees.
        texts: The `selector` translations of the integration.
        language: The language of the texts, for numbers and dates.
        user_input: What the form returned, or None to show it for the first time.
        with_switch: Whether the page also shows and sets that the bare price is wanted.

    """
    saved = options.get(CONF_PRICE_COMPONENTS)
    # Where the source leaves the fees out, an empty list means that none were entered yet
    prefilled = saved is None or (not saved and lacks_fees(basis))
    if saved is None or prefilled:
        saved = get_component_template(place.country, place.zone, place.currency, basis.includes, dt_util.now().date())
    entered = to_form(saved, texts)
    hourly = bool(options.get(CONF_HOURLY_BILLING))
    bare = options.get(CONF_FEES_ANSWER) == FEES_BARE if with_switch else None
    errors: dict[str, str] = {}

    result = None
    if user_input is not None:
        entered = user_input.get(CONF_COMPONENTS) or []
        hourly = user_input[CONF_HOURLY_BILLING]
        components = from_form(entered, texts, saved)
        # Who wants the bare price and has not touched the list did not enter what it was filled with
        untouched = prefilled and components == from_form(to_form(saved, texts), texts, saved)
        if untouched and with_switch and user_input.get(CONF_BARE_PRICE):
            components = []
        if error := validate_price_components(components):
            errors["base"] = error
        else:
            result = {CONF_PRICE_COMPONENTS: components, CONF_HOURLY_BILLING: hourly}
            if with_switch:
                bare = bool(user_input.get(CONF_BARE_PRICE))
                # Entered amounts say otherwise, so the switch does not count then, and removing them brings the hint back
                result[CONF_FEES_ANSWER] = FEES_BARE if bare and _amounts_missing(result, basis) else FEES_LATER

    notes = f"component.{DOMAIN}.selector.price_basis.options"
    parts = [kind_label(texts, kind) for kind in ElectricityPricesComponentKind if kind in basis.includes]
    included = ", ".join(parts) or texts[f"{notes}.nothing"]
    defaults = official_amounts_hint(saved, place, texts, language)
    if prefilled and any(part.get("value") is not None for part in saved):
        checked = texts[f"component.{DOMAIN}.selector.fees.options.defaults"].format(
            date=format_day(MARKETS[place.country or ""].checked, language)
        )
        defaults = "\n\n".join(filter(None, (checked, defaults)))
    today = dt_util.now().date().isoformat()
    if any((part.get("valid_to") or today) < today for part in saved):
        past = texts[f"component.{DOMAIN}.selector.fees.options.past"]
        defaults = "\n\n".join(filter(None, (defaults, past)))
    return ElectricityPricesComponentsPage(
        saved=result,
        schema=get_price_components_schema(
            entered, hourly=hourly, has_exchange_price=basis.has_exchange_price, texts=texts, bare=bare
        ),
        errors=errors,
        placeholders={
            **unit_placeholders(place.currency),
            "defaults": f"\n\n{defaults}" if defaults else "",
            "included": included if basis.confirmed else f"{included} {texts[f'{notes}.unconfirmed']}",
        },
    )


def lacks_fees(basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether the prices of a source come without any fee or tax, so the household has to enter them."""
    return not basis.includes


def fees_missing(options: Mapping[str, Any], basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether prices are too low with these settings: nothing but VAT is entered, and that was not meant."""
    return lacks_fees(basis) and options.get(CONF_FEES_ANSWER) != FEES_BARE and _amounts_missing(options, basis)


def fees_hint(
    options: Mapping[str, Any],
    basis: ElectricityPricesPriceBasis,
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    language: str,
) -> str:
    """
    Return what the user should know about the fees of a home, or an empty text.

    That is fees that are missing, as a whole or one by one, official amounts that changed or ended since they were
    entered, and amounts so high that they were most likely entered in cents, also those of the feed-in price.

    Args:
        options: The settings of the home.
        basis: What the prices of its source contain.
        place: Where the household pays its fees.
        texts: The `selector` translations of the integration.
        language: The language of the texts, for numbers and dates.

    """
    hints = f"component.{DOMAIN}.selector.fees.options"
    components = options.get(CONF_PRICE_COMPONENTS) or []
    feed_in = (options.get(CONF_FEED_IN) or {}).get("components") or []
    high = [
        f"{entry.get('name') or kind_label(texts, entry['kind'], kinds)} ({format_amount(amount, place.currency, language)})"
        for entries, kinds in ((components, PRICE_KINDS), (feed_in, FEED_IN_KINDS_LABELS))
        for entry, amount in find_high_amounts(entries, place.currency)
    ]
    result = []
    if high:
        result.append(texts[f"{hints}.high"].format(entries=", ".join(high), **unit_placeholders(place.currency)))
    if options.get(CONF_FEES_ANSWER) == FEES_BARE:
        return "\n\n".join(result)
    if fees_missing(options, basis):
        result.append(texts[f"{hints}.missing"])
        return "\n\n".join(result)
    if lacks_fees(basis) and (waiting := find_open_entries(components, basis.includes)):
        names = dict.fromkeys(entry.get("name") or kind_label(texts, entry["kind"]) for entry in waiting)
        result.append(texts[f"{hints}.open"].format(entries=", ".join(names)))
    if changed := official_amounts_hint(components, place, texts, language):
        result.append(changed)
    return "\n\n".join(result)


def official_amounts_hint(
    components: Iterable[Mapping[str, Any]],
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    language: str,
) -> str:
    """Return which official amounts in a list have a successor or ended without one. The list is never changed."""
    components = list(components)
    where = (place.country, place.zone, place.currency, dt_util.now().date())

    def line(fee: ElectricityPricesOfficialFee, day: date, value: float) -> str:
        amount = f"{value:g} %" if fee.in_percent else format_amount(value, place.currency, language)
        return f"- {fee.name or kind_label(texts, fee.kind)}, {format_day(day, language)}: {amount}"

    changes = {
        "outdated": [line(new.fee, new.start, new.value) for new in find_new_amounts(components, *where)],
        "ended": [
            line(fee, amount.end, amount.value) for fee, amount in find_ended_amounts(components, *where) if amount.end
        ],
    }
    return "\n\n".join(
        texts[f"component.{DOMAIN}.selector.fees.options.{hint}"].format(changes="\n".join(lines))
        for hint, lines in changes.items()
        if lines
    )


def format_amount(amount: float, currency: str, language: str) -> str:
    """Return an amount per kWh in the main unit of its currency, however small, without zeros at the end."""
    number = f"{amount:.6f}".rstrip("0").rstrip(".")
    return f"{number.replace('.', DECIMAL_MARKS.get(language, '.'))} {format_price_unit_base(currency)}"


def format_day(day: date, language: str) -> str:
    """Return a date the way the language writes it."""
    return day.strftime(DATE_FORMATS.get(language, "%Y-%m-%d"))


def unit_placeholders(currency: str) -> dict[str, str]:
    """Return the unit amounts are entered in, and the one that bills often use instead."""
    return {"unit": format_price_unit_base(currency), "subunit": format_price_unit_subunit(currency)}


def _amounts_missing(options: Mapping[str, Any], basis: ElectricityPricesPriceBasis) -> bool:
    """Return whether nothing but VAT counts of what is entered."""
    model = ElectricityPricesPriceModel(
        components=tuple(map(ElectricityPricesComponent.from_dict, options.get(CONF_PRICE_COMPONENTS) or ())),
        included=frozenset(basis.includes),
    )
    return all(part.kind == ElectricityPricesComponentKind.VAT for part in model.counted)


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
        currency = place.get("currency") or get_default_currency_for_country(place.get("country"))
        await async_load_translations(self.hass, self._language)
        texts = await async_get_translations(self.hass, self._language, "selector", {DOMAIN})
        page = price_components_page(
            data[CONF_OPTIONS],
            self._fees_provider.price_basis(country_of(place)),
            ElectricityPricesFeesPlace.of(place, self._fees_provider, self.hass.config.country, currency),
            texts,
            self._language,
            user_input,
        )
        if page.saved is not None:
            components = page.saved[CONF_PRICE_COMPONENTS]
            if components == self._fees_asked_about or not find_high_amounts(components, currency):
                return await self._async_answer_fees(page.saved)
            # Nothing after this page would show it. The same amounts a second time are meant
            self._fees_asked_about = components
            page.errors["base"] = "high_amounts"
        return self.async_show_form(
            step_id="fees_components",
            data_schema=page.schema,
            errors=page.errors,
            description_placeholders=page.placeholders
            | {
                "home": home["title"],
                "provider": source_name(self._fees_provider, self._language),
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
