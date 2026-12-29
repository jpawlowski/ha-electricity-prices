"""Offering the homes of an account and turning the chosen ones into subentries, for setup and for adding one later."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import (
    CONF_HOME,
    CONF_OPTIONS,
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
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.helpers.selector import SelectOptionDict
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesHome


def home_title(home: ElectricityPricesHome) -> str:
    """Return what a home is called unless the user names it."""
    return home.name or home.address or home.id


def home_subentry_data(
    home: ElectricityPricesHome, *, title: str | None = None, key: str | None = None
) -> ConfigSubentryData:
    """
    Return the subentry of a home with default settings, titled the way its device is named.

    Args:
        home: The home as the source describes it.
        title: The name the user gave it, or None for that of the source.
        key: Its key where another home of the entry has the same ID (see `new_home_key()`), else None.

    """
    return ConfigSubentryData(
        subentry_type=SUBENTRY_TYPE_HOME,
        title=title or home_title(home),
        unique_id=key or home.id,
        data={
            **home_reference(home.id, key or home.id),
            CONF_HOME: home.as_dict(include_raw=False),
            CONF_OPTIONS: get_default_options(home.currency or get_default_currency_for_country(home.country)),
        },
    )


def home_option(home: ElectricityPricesHome) -> SelectOptionDict:
    """Return a home as an option to select, with a note when its contract is not running."""
    notes = {
        None: " ⚠️ (No active contract)",
        PHASE_ENDED: " ⚠️ (Contract expired)",
        PHASE_PENDING: " ⚠️ (Contract starts soon)",
    }
    return SelectOptionDict(value=home.id, label=f"{home.name or home.id}{notes.get(_get_phase(home), '')}")


def get_home_error(home: ElectricityPricesHome) -> str | None:
    """Return the key of the form error that says why the home cannot be added, or None if it can."""
    return {None: "no_active_subscription", PHASE_ENDED: "subscription_expired"}.get(_get_phase(home))


def _get_phase(home: ElectricityPricesHome) -> str | None:
    """Return the contract's phase, active for prices without a contract, or None when there is neither."""
    if home.contract is None:
        return PHASE_ACTIVE if home.currency else None
    return get_subscription_phase(home.contract, dt_util.now())
