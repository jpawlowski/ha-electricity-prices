"""
Attribute builders for lifecycle diagnostic sensor.

This sensor uses event-based updates with state-change filtering to minimize
recorder entries. Only attributes that are relevant to the lifecycle STATE
are included here - attributes that change independently of state belong
in a separate sensor or diagnostics.

Included attributes (update only on state change):
- tomorrow_available: Whether tomorrow's price data is available
- next_api_poll: When the next API poll will occur (builds user trust)
- updates_today: Number of API calls made today
- last_turnover: When the last midnight turnover occurred
- last_error: Details of the last error (if any)
- price_service: Which service delivered the prices of today, where the source asks several

Pool statistics (sensor_intervals_count, cache_fill_percent, etc.) are
intentionally NOT included here because they change independently of
the lifecycle state. With state-change filtering, these would become
stale. Pool statistics are available via diagnostics or could be
exposed as a separate sensor if needed.
"""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import ElectricityPricesExchangeProvider
from custom_components.electricity_prices.coordinator.helpers import get_intervals_for_day_offsets

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator.core import ElectricityPricesDataUpdateCoordinator


def build_lifecycle_attributes(
    coordinator: ElectricityPricesDataUpdateCoordinator,
) -> dict[str, Any]:
    """
    Build attributes for data_lifecycle_status sensor.

    Event-based updates with state-change filtering - attributes only update
    when the lifecycle STATE changes (fresh→cached, cached→turnover_pending, etc.).

    Only includes attributes that are directly relevant to the lifecycle state.
    Pool statistics are intentionally excluded to avoid stale data.

    Returns:
        Dict with lifecycle attributes

    """
    lifecycle = coordinator.lifecycle
    attributes: dict[str, Any] = {}

    # === Tomorrow Data Status ===
    # Critical for understanding lifecycle state transitions
    attributes["tomorrow_available"] = not coordinator.needs_tomorrow_data()

    # === Next API Poll Time ===
    # Builds user trust: shows when the integration will check for tomorrow data
    # - Before 13:00: Shows today 13:00 (when tomorrow-search begins)
    # - After 13:00 without tomorrow data: Shows next Timer #1 execution (active polling)
    # - After 13:00 with tomorrow data: Shows tomorrow 13:00 (predictive)
    next_poll = lifecycle.next_api_poll
    if next_poll:
        attributes["next_api_poll"] = next_poll.isoformat()

    # === Update Statistics ===
    # Shows API activity - resets at midnight with turnover
    api_calls = lifecycle.api_calls_today
    attributes["updates_today"] = api_calls

    # === Midnight Turnover Info ===
    # When was the last successful data rotation
    if coordinator.last_turnover_time:
        attributes["last_turnover"] = coordinator.last_turnover_time.isoformat()

    # === Error Status ===
    # Present only when there's an active error
    if coordinator.last_exception:
        attributes["last_error"] = str(coordinator.last_exception)

    # === Source of Today's Prices ===
    # Only for a source that asks several services
    if price_services := _price_services(coordinator):
        attributes["price_service"] = ", ".join(price_services)

    return attributes


def _price_services(coordinator: ElectricityPricesDataUpdateCoordinator) -> list[str]:
    """Return the names of the services that delivered today's prices."""
    today = get_intervals_for_day_offsets(coordinator.data, [0], time=coordinator.time)
    keys = dict.fromkeys(interval["delivered_by"] for interval in today if interval.get("delivered_by"))
    return [name for key in keys if (name := ElectricityPricesExchangeProvider.delivery_name(key))]
