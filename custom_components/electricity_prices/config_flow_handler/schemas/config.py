"""Schemas for the setup, reauth and home selection steps."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.const import CONF_HOME_ID
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesProvider


def get_credentials_schema(provider: type[ElectricityPricesProvider]) -> probatio.Schema:
    """Return a form with the credentials of a price source."""
    return probatio.Schema(
        {
            probatio.Required(field.key): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD if field.secret else TextSelectorType.TEXT)
            )
            for field in provider.credentials
        }
    )


def get_account_choice_schema(account_options: list[SelectOptionDict]) -> probatio.Schema:
    """Return schema for the choice between the accounts already set up and a new one."""
    return probatio.Schema({probatio.Required("account_choice"): _dropdown(account_options)})


def get_select_home_schema(home_options: list[SelectOptionDict]) -> probatio.Schema:
    """Return schema for home selection step."""
    return probatio.Schema({probatio.Required(CONF_HOME_ID): _dropdown(home_options)})


def _dropdown(options: list[SelectOptionDict]) -> SelectSelector:
    """Return a dropdown of the options."""
    return SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN))
