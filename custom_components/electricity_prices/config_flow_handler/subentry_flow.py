"""Subentry flow for electricity_prices: add a home to a connected price source."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import CONF_CHANNEL_ID, CONF_TIMEZONE, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.utils.providers import create_provider
from homeassistant.config_entries import ConfigSubentryData, ConfigSubentryFlow, SubentryFlowResult

from .schemas import get_home_schema
from .validators import async_read_account

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesChannel


def home_subentry_data(channel: ElectricityPricesChannel) -> ConfigSubentryData:
    """Return the subentry that stands for a home."""
    return ConfigSubentryData(
        data={CONF_CHANNEL_ID: channel.id, CONF_TIMEZONE: channel.timezone},
        subentry_type=SUBENTRY_TYPE_HOME,
        title=channel.name,
        unique_id=channel.id,
    )


class ElectricityPricesHomeSubentryFlowHandler(ConfigSubentryFlow):
    """Add a home the account has prices for."""

    def __init__(self) -> None:
        """Start without knowing the homes."""
        self._channels: list[ElectricityPricesChannel] = []

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Offer the homes that are not set up yet."""
        if user_input is not None:
            channel = next(channel for channel in self._channels if channel.id == user_input[CONF_CHANNEL_ID])
            subentry = home_subentry_data(channel)
            return self.async_create_entry(
                title=subentry["title"],
                data=subentry["data"],
                unique_id=subentry["unique_id"],
            )

        entry = self._get_entry()
        account, error = await async_read_account(create_provider(self.hass, entry.data))
        if account is None:
            return self.async_abort(reason=error or "unknown")

        configured = {subentry.unique_id for subentry in entry.subentries.values()}
        self._channels = [
            channel for channel in account.channels if channel.has_prices and channel.id not in configured
        ]
        if not self._channels:
            return self.async_abort(reason="no_homes")
        return self.async_show_form(step_id="user", data_schema=get_home_schema(self._channels))
