"""
Schemas for the setup, reauth and home selection steps.

Homes and price zones are sorted by the frontend, which does it by the name it shows and the way the user's language
sorts.
"""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.const import CONF_HOME_ID
from homeassistant.const import CONF_NAME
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
    from custom_components.electricity_prices.api import ElectricityPricesExchangeService, ElectricityPricesProvider

# Form key of the box a price source can ask the user to tick; never stored
CONF_CONFIRM = "confirm"
# Form key of the homes selected during setup; each becomes a subentry
CONF_HOMES = "homes"
CONF_SOURCE_HOME = "source_home"
CONF_SOURCE_TARGET = "source_target"
CONF_CONFIRM_REPLACE = "confirm_replace"
# Form keys of the services of exchange prices, in the order they are asked
CONF_SERVICE_SLOT = "service_{}"


def get_services_schema(services: list[str]) -> probatio.Schema:
    """
    Return a form to choose services of exchange prices and their order: the first field is asked first.

    Args:
        services: The keys of the services to offer, with one field for each.

    """
    selector = SelectSelector(
        SelectSelectorConfig(options=services, translation_key="exchange_service", mode=SelectSelectorMode.DROPDOWN)
    )
    return probatio.Schema(
        {
            (probatio.Required if slot == 1 else probatio.Optional)(CONF_SERVICE_SLOT.format(slot)): selector
            for slot in range(1, len(services) + 1)
        }
    )


def get_credentials_schema(
    source: type[ElectricityPricesProvider | ElectricityPricesExchangeService],
    *,
    confirm: bool = False,
    optional: bool = False,
) -> probatio.Schema:
    """
    Return a form with the credentials of a price source or a service, and a box to tick if asked for.

    Args:
        source: The source or service.
        confirm: Whether to ask for the tick.
        optional: Whether a field may stay empty, to keep what is there.

    """
    marker = probatio.Optional if optional else probatio.Required
    fields: dict[probatio.Marker, TextSelector | BooleanSelector] = {
        marker(field.key): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD if field.secret else TextSelectorType.TEXT)
        )
        for field in source.credentials
    }
    if confirm:
        fields[probatio.Required(CONF_CONFIRM, default=False)] = BooleanSelector()
    return probatio.Schema(fields)


def get_homes_schema(home_options: list[SelectOptionDict]) -> probatio.Schema:
    """Return a form to select several homes."""
    return probatio.Schema(
        {
            probatio.Required(CONF_HOMES): SelectSelector(
                SelectSelectorConfig(options=home_options, multiple=True, mode=SelectSelectorMode.LIST, sort=True)
            )
        }
    )


def get_home_schema(home_options: list[SelectOptionDict]) -> probatio.Schema:
    """Return a form to select one home."""
    return probatio.Schema(
        {
            probatio.Required(CONF_HOME_ID): SelectSelector(
                SelectSelectorConfig(options=home_options, mode=SelectSelectorMode.DROPDOWN, sort=True)
            )
        }
    )


def get_home_name_schema(suggestion: str) -> probatio.Schema:
    """Return a form to name a home."""
    return probatio.Schema({probatio.Required(CONF_NAME, default=suggestion): TextSelector()})


def get_source_home_schema(options: list[SelectOptionDict]) -> probatio.Schema:
    """Return a form to select the home of another source to move to."""
    return probatio.Schema(
        {
            probatio.Required(CONF_SOURCE_HOME): SelectSelector(
                SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST, sort=True)
            )
        }
    )
