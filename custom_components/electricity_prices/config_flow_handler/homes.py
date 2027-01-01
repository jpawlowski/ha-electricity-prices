"""Offering the homes of an account and turning the chosen ones into subentries, for setup and for adding one later."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import ElectricityPricesExchangeProvider
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import (
    CONF_HOME,
    CONF_OPTIONS,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
    get_default_currency_for_country,
    get_default_options,
)
from custom_components.electricity_prices.logic.subscription import (
    PHASE_ACTIVE,
    PHASE_ENDED,
    PHASE_PENDING,
    get_subscription_phase,
)
from custom_components.electricity_prices.utils.home_config import home_reference
from custom_components.electricity_prices.utils.providers import zone_name
from custom_components.electricity_prices.utils.translations import async_load_translations
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.helpers.selector import SelectOptionDict
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from custom_components.electricity_prices.api import ElectricityPricesHome, ElectricityPricesProvider
    from homeassistant.core import HomeAssistant


def home_title(home: ElectricityPricesHome, language: str) -> str:
    """
    Return what a home is called unless the user names it.

    A price zone is a description, which is translated. The translations of the language must be loaded.
    """
    return zone_name(home.id, language) if home.id in ZONES else home.name or home.address or home.id


def home_subentry_data(home: ElectricityPricesHome, *, title: str, key: str | None = None) -> ConfigSubentryData:
    """
    Return the subentry of a home with default settings, titled the way its device is named.

    Args:
        home: The home as the source describes it.
        title: What it is called, see `home_title()`.
        key: Its key where another home of the entry has the same ID (see `new_home_key()`), else None.

    """
    return ConfigSubentryData(
        subentry_type=SUBENTRY_TYPE_HOME,
        title=title,
        unique_id=key or home.id,
        data={
            **home_reference(home.id, key or home.id),
            CONF_HOME: home.as_dict(include_raw=False),
            CONF_OPTIONS: get_default_options(home.currency or get_default_currency_for_country(home.country)),
        },
    )


def home_option(
    home: ElectricityPricesHome, language: str, texts: Mapping[str, str] | None = None, note: str = ""
) -> SelectOptionDict:
    """
    Return a home as an option to select, with a note when its contract is not running, and one of the caller.

    A price zone has no contract, so it needs no `selector` translations.
    """
    key = {None: "none", PHASE_ENDED: "ended", PHASE_PENDING: "pending"}.get(_get_phase(home))
    contract = f" ⚠️ ({texts[f'component.{DOMAIN}.selector.home_contract.options.{key}']})" if key and texts else ""
    return SelectOptionDict(value=home.id, label=f"{home_title(home, language)}{contract}{note}")


async def async_home_options(
    hass: HomeAssistant,
    provider: type[ElectricityPricesProvider],
    data: Mapping[str, Any],
    homes: Sequence[ElectricityPricesHome],
    language: str,
) -> list[SelectOptionDict]:
    """Return the homes as options; a price zone says which of the chosen services do not have it."""
    await async_load_translations(hass, language)
    texts = await async_get_translations(hass, language, "selector", {DOMAIN})
    if not issubclass(provider, ElectricityPricesExchangeProvider):
        return [home_option(home, language, texts) for home in homes]
    note = texts[f"component.{DOMAIN}.selector.exchange_zone.options.lacking"]
    services = provider.chosen(data)
    return [
        home_option(
            home,
            language,
            texts,
            f" – {note.format(services=', '.join(lacking))}"
            if (lacking := provider.lacking(services, home.id))
            else "",
        )
        for home in homes
    ]


def get_home_error(home: ElectricityPricesHome) -> str | None:
    """Return the key of the form error that says why the home cannot be added, or None if it can."""
    return {None: "no_active_subscription", PHASE_ENDED: "subscription_expired"}.get(_get_phase(home))


def _get_phase(home: ElectricityPricesHome) -> str | None:
    """Return the contract's phase, active for prices without a contract, or None when there is neither."""
    if home.contract is None:
        return PHASE_ACTIVE if home.currency else None
    return get_subscription_phase(home.contract, dt_util.now())
