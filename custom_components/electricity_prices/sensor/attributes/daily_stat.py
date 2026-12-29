"""Daily statistics attribute builders for Electricity Prices sensors."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import (
    PRICE_RATING_MAPPING,
    get_display_precision,
    get_display_unit_factor,
)

if TYPE_CHECKING:
    from datetime import datetime

    from custom_components.electricity_prices.coordinator.time_service import ElectricityPricesTimeService
    from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig

from .helpers import add_alternate_average_attribute


def _add_energy_tax_from_interval(
    attributes: dict,
    interval_data: dict,
    *,
    home_config: ElectricityPricesHomeConfig,
) -> None:
    """Add energy_price and tax from a single interval dict."""
    factor = get_display_unit_factor(home_config)
    precision = get_display_precision(home_config)
    energy = interval_data.get("energy")
    if energy is not None:
        attributes["energy_price"] = round(float(energy) * factor, precision)
    tax = interval_data.get("tax")
    if tax is not None:
        attributes["tax"] = round(float(tax) * factor, precision)


def _add_energy_tax_averages_from_cache(
    attributes: dict,
    cached_data: dict,
    *,
    home_config: ElectricityPricesHomeConfig,
) -> None:
    """Add cached mean/median energy_price and tax values."""
    energy_mean, energy_median, tax_mean, tax_median = cached_data.get(
        "last_energy_tax_averages", (None, None, None, None)
    )
    factor = get_display_unit_factor(home_config)
    precision = get_display_precision(home_config)
    if energy_mean is not None:
        attributes["energy_price_mean"] = round(float(energy_mean) * factor, precision)
    if energy_median is not None:
        attributes["energy_price_median"] = round(float(energy_median) * factor, precision)
    if tax_mean is not None:
        attributes["tax_mean"] = round(float(tax_mean) * factor, precision)
    if tax_median is not None:
        attributes["tax_median"] = round(float(tax_median) * factor, precision)


def _get_day_midnight_timestamp(key: str, *, time: ElectricityPricesTimeService) -> datetime:
    """Get midnight timestamp for a given day sensor key (returns datetime object)."""
    # Determine which day based on sensor key
    if key.startswith("yesterday") or key == "average_price_yesterday":
        day = "yesterday"
    elif key.startswith("tomorrow") or key == "average_price_tomorrow":
        day = "tomorrow"
    else:
        day = "today"

    # Use TimeService to get midnight for that day
    local_midnight, _ = time.get_day_boundaries(day)
    return local_midnight


def add_statistics_attributes(
    attributes: dict,
    key: str,
    cached_data: dict,
    *,
    time: ElectricityPricesTimeService,
    home_config: ElectricityPricesHomeConfig,
) -> None:
    """
    Add attributes for statistics and rating sensors.

    Args:
        attributes: Dictionary to add attributes to
        key: The sensor entity key
        cached_data: Dictionary containing cached sensor data
        time: ElectricityPricesTimeService instance (required)
        home_config: Settings of the home for user preferences

    """
    # Data timestamp sensor - shows API fetch time
    if key == "data_timestamp":
        latest_timestamp = cached_data.get("data_timestamp")
        if latest_timestamp:
            attributes["timestamp"] = latest_timestamp
        return

    # Current interval price rating - add rating attributes
    if key == "current_interval_price_rating":
        if cached_data.get("last_rating_difference") is not None:
            attributes["diff_percent"] = cached_data["last_rating_difference"]
        if cached_data.get("last_rating_level") is not None:
            attributes["rating_id"] = cached_data["last_rating_level"]
            attributes["rating_value"] = PRICE_RATING_MAPPING.get(
                cached_data["last_rating_level"], cached_data["last_rating_level"]
            )
        return

    # Extreme value sensors - show when the extreme occurs + energy/tax breakdown
    extreme_sensors = {
        "lowest_price_today",
        "highest_price_today",
        "lowest_price_tomorrow",
        "highest_price_tomorrow",
    }
    if key in extreme_sensors:
        extreme_interval = cached_data.get("last_extreme_interval")
        if extreme_interval:
            extreme_starts_at = extreme_interval.get("startsAt")
            if extreme_starts_at:
                attributes["timestamp"] = extreme_starts_at
            # Add energy_price and tax from the extreme interval
            _add_energy_tax_from_interval(attributes, extreme_interval, home_config=home_config)
        return

    # Daily average sensors - show midnight to indicate whole day + add alternate value
    daily_avg_sensors = {"average_price_today", "average_price_tomorrow"}
    if key in daily_avg_sensors:
        attributes["timestamp"] = _get_day_midnight_timestamp(key, time=time)
        # Add alternate average attribute
        add_alternate_average_attribute(
            attributes,
            cached_data,
            key,  # base_key = key itself ("average_price_today" or "average_price_tomorrow")
            home_config=home_config,
        )
        # Add energy/tax averages from cached calculator data
        _add_energy_tax_averages_from_cache(attributes, cached_data, home_config=home_config)
        return

    # Daily aggregated level/rating sensors - show midnight to indicate whole day
    daily_aggregated_sensors = {
        "yesterday_price_level",
        "today_price_level",
        "tomorrow_price_level",
        "yesterday_price_rating",
        "today_price_rating",
        "tomorrow_price_rating",
    }
    if key in daily_aggregated_sensors:
        attributes["timestamp"] = _get_day_midnight_timestamp(key, time=time)
        return

    # All other statistics sensors - keep default timestamp (when calculation was made)
