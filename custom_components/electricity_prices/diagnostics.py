"""
Diagnostics support for electricity_prices.

https://contributors.home-assistant.io/core/integrations/diagnostics/
"""

from typing import TYPE_CHECKING, Any

from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.helpers.redact import async_redact_data

from .const import CONF_CHANNEL_ID

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import ElectricityPricesDataUpdateCoordinator
    from .data import ElectricityPricesConfigEntry

TO_REDACT = {CONF_ACCESS_TOKEN, CONF_CHANNEL_ID}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
) -> dict[str, Any]:
    """
    Return diagnostics for a config entry.

    Titles and unique IDs are left out: they name the user's address and account.
    """
    # An entry that failed to set up has no runtime data, and is the one diagnostics are wanted for.
    runtime_data = getattr(entry, "runtime_data", None)
    return {
        "entry": {
            "version": entry.version,
            "minor_version": entry.minor_version,
            "state": str(entry.state),
            "data": async_redact_data(entry.data, TO_REDACT),
            "options": async_redact_data(entry.options, TO_REDACT),
        },
        "channels": [
            _channel(coordinator) for coordinator in (runtime_data.coordinators if runtime_data else {}).values()
        ],
    }


def _channel(coordinator: ElectricityPricesDataUpdateCoordinator) -> dict[str, Any]:
    """Return the configuration and the prices of one channel."""
    data = coordinator.data
    return {
        "type": coordinator.subentry.subentry_type,
        "data": async_redact_data(coordinator.subentry.data, TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "last_exception": str(coordinator.last_exception) if coordinator.last_exception else None,
        "timezone": str(data.timezone),
        "currency": data.currency,
        "prices": [{**price, "startsAt": price["startsAt"].isoformat()} for price in data.price_data],
    }
