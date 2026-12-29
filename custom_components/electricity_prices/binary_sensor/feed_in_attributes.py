"""Attributes of the binary sensor for the best times to feed in."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import get_display_unit_factor
from custom_components.electricity_prices.logic.time import as_utc

from .attributes import _convert_periods_to_display_units, add_period_count_attributes, add_price_attributes

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator.time_service import ElectricityPricesTimeService
    from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig


def get_feed_in_period_attributes(
    coordinator_data: dict,
    *,
    time: ElectricityPricesTimeService,
    home_config: ElectricityPricesHomeConfig,
) -> dict:
    """
    Return the current or next time to feed in, those of today and tomorrow, and why today has none.

    Args:
        coordinator_data: Coordinator data.
        time: Time service of the home.
        home_config: Settings of the home, for the unit prices are shown in.

    """
    found = coordinator_data.get("feedInPeriods") or {}
    now = time.now()
    today_start = time.start_of_local_day(now)
    # In UTC: local times compare by the wall clock, which repeats an hour when the clocks go back
    periods = [period for period in found.get("periods", []) if as_utc(period["end"]) >= as_utc(today_start)]
    # The running or next one: the first that has not ended yet
    current = next((period for period in periods if as_utc(period["end"]) > as_utc(now)), None)
    factor = get_display_unit_factor(home_config)

    attributes: dict = {"start": None, "end": None}
    if current:
        attributes |= {key: current[key] for key in ("start", "end", "duration_minutes")}
        add_price_attributes(attributes, current, factor)
    add_period_count_attributes(attributes, periods, time)
    attributes["no_period_reason"] = found.get("reasons", {}).get(now.date().isoformat())
    attributes["periods"] = _convert_periods_to_display_units(periods, factor)
    return attributes
