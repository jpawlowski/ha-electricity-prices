"""Schemas for the setup, reauth and home selection steps."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.const import CONF_HOME_ID
from homeassistant.helpers.selector import (
    BooleanSelector,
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

# Form key of the box a price source can ask the user to tick; never stored
CONF_CONFIRM = "confirm"
# Form key of the homes selected during setup; each becomes a subentry
CONF_HOMES = "homes"


def get_credentials_schema(provider: type[ElectricityPricesProvider], *, confirm: bool = False) -> probatio.Schema:
    """Return a form with the credentials of a price source, and a box to tick if asked for."""
    fields: dict[probatio.Marker, TextSelector | BooleanSelector] = {
        probatio.Required(field.key): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD if field.secret else TextSelectorType.TEXT)
        )
        for field in provider.credentials
    }
    if confirm:
        fields[probatio.Required(CONF_CONFIRM, default=False)] = BooleanSelector()
    return probatio.Schema(fields)


def get_homes_schema(home_options: list[SelectOptionDict]) -> probatio.Schema:
    """Return a form to select several homes."""
    return probatio.Schema(
        {
            probatio.Required(CONF_HOMES): SelectSelector(
                SelectSelectorConfig(options=home_options, multiple=True, mode=SelectSelectorMode.LIST)
            )
        }
    )


def get_home_schema(home_options: list[SelectOptionDict]) -> probatio.Schema:
    """Return a form to select one home."""
    return probatio.Schema(
        {
            probatio.Required(CONF_HOME_ID): SelectSelector(
                SelectSelectorConfig(options=home_options, mode=SelectSelectorMode.DROPDOWN)
            )
        }
    )
