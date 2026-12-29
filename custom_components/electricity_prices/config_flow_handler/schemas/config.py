"""Schemas for the setup, reauth and home selection steps."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.api import ElectricityPricesFeedIn, ElectricityPricesPricing
from custom_components.electricity_prices.const import CONF_HOME_ID
from homeassistant.const import CONF_NAME
from homeassistant.helpers.selector import (
    BooleanSelector,
    CountrySelector,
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
# Form keys of the services of exchange prices, in the order they are asked
CONF_SERVICE_SLOT = "service_{}"

# Form keys of the questions that lead to a price source
CONF_COUNTRY = "country"
CONF_SUPPLIER = "supplier"
CONF_PRICING = "pricing"
CONF_NEW_ACCOUNT = "new_account"
CONF_FEED_IN = "feed_in"
OTHER_SUPPLIER = "other"


def get_advisor_schema(suppliers: list[SelectOptionDict]) -> probatio.Schema:
    """
    Return the questions that lead to a price source.

    Args:
        suppliers: The suppliers that have a source of their own, by the key of the source.

    """
    return probatio.Schema(
        {
            probatio.Required(CONF_COUNTRY): CountrySelector(),
            probatio.Required(CONF_SUPPLIER): SelectSelector(
                SelectSelectorConfig(
                    # Brand names stay as they are; the last option is translated
                    options=[*suppliers, SelectOptionDict(value=OTHER_SUPPLIER, label=OTHER_SUPPLIER)],
                    translation_key="advisor_supplier",
                    mode=SelectSelectorMode.LIST,
                )
            ),
            probatio.Required(CONF_PRICING): SelectSelector(
                SelectSelectorConfig(
                    options=[pricing.value for pricing in ElectricityPricesPricing],
                    translation_key="contract_pricing",
                    mode=SelectSelectorMode.LIST,
                )
            ),
            probatio.Required(CONF_NEW_ACCOUNT, default=True): BooleanSelector(),
        }
    )


def get_services_schema(services: list[str]) -> probatio.Schema:
    """
    Return a form to choose services of exchange prices and their order: the first field is asked first.

    Args:
        services: The keys of the services there are.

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
                SelectSelectorConfig(options=home_options, multiple=True, mode=SelectSelectorMode.LIST)
            )
        }
    )


def get_feed_in_payment_schema() -> probatio.Schema:
    """Return the question about feeding in, for a price that no source knows."""
    return probatio.Schema(
        {
            probatio.Required(CONF_FEED_IN, default=ElectricityPricesFeedIn.NONE.value): SelectSelector(
                SelectSelectorConfig(
                    options=[payment.value for payment in ElectricityPricesFeedIn],
                    translation_key="feed_in_payment",
                    mode=SelectSelectorMode.LIST,
                )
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


def get_home_name_schema(suggestion: str) -> probatio.Schema:
    """Return a form to name a home."""
    return probatio.Schema({probatio.Required(CONF_NAME, default=suggestion): TextSelector()})


def get_source_home_schema(options: list[SelectOptionDict]) -> probatio.Schema:
    """Return a form to select the home of another source to move to."""
    return probatio.Schema(
        {
            probatio.Required(CONF_SOURCE_HOME): SelectSelector(
                SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
            )
        }
    )
