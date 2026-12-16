"""Schemas for connecting a price source and choosing its channels."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.const import CONF_CHANNEL_ID
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.helpers import selector

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesChannel

CONF_HOMES = "homes"


def get_access_token_schema() -> probatio.Schema:
    """Return the form that asks for an access token; it never shows one already stored."""
    return probatio.Schema(
        {
            probatio.Required(probatio.Secret(CONF_ACCESS_TOKEN)): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD, autocomplete="off"),
            ),
        },
    )


def get_homes_schema(channels: list[ElectricityPricesChannel]) -> probatio.Schema:
    """Return the form that picks the homes to set up, all of them by default."""
    return probatio.Schema(
        {
            probatio.Required(CONF_HOMES, default=[channel.id for channel in channels]): _selector(
                channels, multiple=True
            ),
        },
    )


def get_home_schema(channels: list[ElectricityPricesChannel]) -> probatio.Schema:
    """Return the form that picks one more home."""
    return probatio.Schema(
        {probatio.Required(CONF_CHANNEL_ID, default=channels[0].id): _selector(channels, multiple=False)},
    )


def _selector(channels: list[ElectricityPricesChannel], *, multiple: bool) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[selector.SelectOptionDict(value=channel.id, label=channel.name) for channel in channels],
            multiple=multiple,
            mode=selector.SelectSelectorMode.LIST,
        ),
    )
