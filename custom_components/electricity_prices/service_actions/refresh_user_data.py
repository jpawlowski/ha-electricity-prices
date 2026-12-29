"""
User data refresh service handler.

This module implements the `refresh_user_data` service, which forces a refresh
of user profile and home information from the price source.

Features:
- Force refresh of cached user data
- Bypass 24h cache TTL
- Return updated user profile and homes
- Error handling for API failures

Service: electricity_prices.refresh_user_data
Response: JSON with refresh status and updated data

"""

from typing import TYPE_CHECKING, Any, Final

import probatio

from custom_components.electricity_prices.api import ElectricityPricesApiClientAuthenticationError
from homeassistant.exceptions import ServiceValidationError

from .helpers import raise_token_rejected, resolve_account

if TYPE_CHECKING:
    from homeassistant.core import ServiceCall

# Service constants
REFRESH_USER_DATA_SERVICE_NAME: Final = "refresh_user_data"
ATTR_ENTRY_ID: Final = "entry_id"

# Service schema
REFRESH_USER_DATA_SERVICE_SCHEMA: Final = probatio.Schema(
    {
        probatio.Optional(ATTR_ENTRY_ID, default=""): str,
    }
)


async def handle_refresh_user_data(call: ServiceCall) -> dict[str, Any]:
    """
    Refresh the user data of an account.

    Forces a refresh of user profile and home information from the price source for every home
    of the account, bypassing the 24-hour cache TTL. Returns updated information or error details.

    See services.yaml for detailed parameter documentation.

    Args:
        call: Service call with parameters

    Returns:
        Dictionary with refresh status and updated data

    Raises:
        HomeAssistantError: If the price source rejected the credentials; a reauth flow is started

    """
    entry_id = call.data.get(ATTR_ENTRY_ID, "")
    hass = call.hass

    try:
        entry = resolve_account(hass, entry_id)
    except ServiceValidationError as ex:
        return {
            "success": False,
            "message": f"Invalid entry ID: {ex}",
        }

    # Every home keeps its own copy of the account
    coordinators = [home.coordinator for home in entry.runtime_data.homes.values()]
    try:
        updated = [coordinator for coordinator in coordinators if await coordinator.refresh_user_data()]
    except ElectricityPricesApiClientAuthenticationError as ex:
        raise_token_rejected(hass, entry, ex)
    else:
        if updated:
            coordinator = updated[0]
            complete = len(updated) == len(coordinators)
            user_profile = coordinator.get_user_profile()
            homes = [dict(home.raw) for home in coordinator.account.homes] if coordinator.account else []

            return {
                "success": complete,
                "message": "User data refreshed successfully"
                if complete
                else f"User data refreshed for {len(updated)} of {len(coordinators)} homes only, try again later",
                "user_profile": user_profile,
                "homes_count": len(homes),
                "homes": homes,
                "last_updated": user_profile.get("last_updated"),
            }
        return {
            "success": False,
            "message": "User data was already up to date",
        }
