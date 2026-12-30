"""The settings of a battery, and which subentries belong to a home."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_FEED_IN,
    CONF_CHARGE_POWER,
    CONF_CONSUMPTION,
    CONF_DISCHARGE_POWER,
    CONF_EFFICIENCY,
    CONF_GRID_CHARGING,
    CONF_MIN_ADVANTAGE,
    CONF_RESERVE_SOC,
    CONF_SOC_ENTITY,
    CONF_TARGET_SOC,
    CONF_USES_DASHBOARD,
    DEFAULT_CONSUMPTION,
    DEFAULT_EFFICIENCY,
    DEFAULT_MIN_ADVANTAGE,
    DEFAULT_RESERVE_SOC,
    DEFAULT_TARGET_SOC,
    SUBENTRY_TYPE_BATTERY,
)
from custom_components.electricity_prices.logic.battery import Battery
from custom_components.electricity_prices.time_travel import iter_time_travel_subentries

from .home_config import home_config_of_view

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from homeassistant.config_entries import ConfigEntry, ConfigSubentry


def default_min_advantage(currency: str) -> float:
    """Return the advantage a kWh out of the battery has to bring, in the currency per kWh."""
    return DEFAULT_MIN_ADVANTAGE.get(currency, DEFAULT_MIN_ADVANTAGE["EUR"])


def battery_of(data: Mapping[str, Any], soc_percent: float, currency: str) -> Battery:
    """Return the battery of the settings, as the planner takes it."""
    return Battery(
        capacity_kwh=float(data[CONF_BATTERY_CAPACITY]),
        soc_percent=soc_percent,
        charge_power_w=float(data[CONF_CHARGE_POWER]),
        discharge_power_w=float(data[CONF_DISCHARGE_POWER]),
        reserve_percent=float(data.get(CONF_RESERVE_SOC, DEFAULT_RESERVE_SOC)),
        target_percent=float(data.get(CONF_TARGET_SOC, DEFAULT_TARGET_SOC)),
        round_trip_efficiency=float(data.get(CONF_EFFICIENCY, DEFAULT_EFFICIENCY)) / 100,
        min_advantage=float(data.get(CONF_MIN_ADVANTAGE, default_min_advantage(currency))),
        may_charge_from_grid=bool(data[CONF_GRID_CHARGING]),
        may_feed_in=bool(data[CONF_BATTERY_FEED_IN]),
    )


def soc_entity_of(data: Mapping[str, Any]) -> str:
    """Return the entity that tells the state of charge."""
    return data[CONF_SOC_ENTITY]


def household_arguments(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return what the household model is to be asked with for this battery."""
    return {
        "uses_dashboard": bool(data.get(CONF_USES_DASHBOARD, True)),
        "fixed_consumption_w": float(data.get(CONF_CONSUMPTION, DEFAULT_CONSUMPTION)),
        "has_battery": True,
    }


def iter_batteries(entry: ConfigEntry) -> Iterator[ConfigSubentry]:
    """Yield the batteries of an account in a stable order."""
    for subentry in sorted(entry.subentries.values(), key=lambda item: item.subentry_id):
        if subentry.subentry_type == SUBENTRY_TYPE_BATTERY:
            yield subentry


def attached_to_home(entry: ConfigEntry, home_subentry_id: str) -> list[ConfigSubentry]:
    """Return what belongs to a home and goes where it goes: its time-travel views and its battery."""
    return [
        subentry
        for subentry in (*iter_time_travel_subentries(entry), *iter_batteries(entry))
        if (home := home_config_of_view(entry, subentry)) and home.subentry_id == home_subentry_id
    ]
