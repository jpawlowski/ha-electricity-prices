"""
Diagnostics support for electricity_prices.

Learn more about diagnostics:
https://developers.home-assistant.io/docs/core/integration_diagnostics
"""

from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.util import dt as dt_util

from .api import CONF_SERVICES, ElectricityPricesExchangeProvider
from .api.redaction import REDACT_KEYS, REDACTED
from .const import (
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_NAME,
    CONF_FORECAST_SERVER,
    CONF_HOME_ID,
    CONF_HOME_KEY,
    SUBENTRY_TYPE_BATTERY,
)
from .coordinator.battery import read_soc
from .entity_utils.battery import describe_plan
from .time_travel import tomorrow_arrival_hour, uses_realistic_tomorrow
from .utils.appliance_runs import appliance_runs_diagnostics
from .utils.providers import get_provider

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator.battery import ElectricityPricesBatteryCoordinator
    from .data import ElectricityPricesConfigEntry, ElectricityPricesHomeData


def _view_diagnostics(view: ElectricityPricesHomeData) -> dict[str, Any]:
    """
    Describe one time-travel view for the diagnostics download.

    Both clocks are included on purpose: a support report needs to show which
    real moment produced which shifted moment, otherwise "the prices are wrong"
    reports about views are impossible to interpret.
    """
    coordinator = view.coordinator
    shift = coordinator.time_shift
    real_now = dt_util.now()
    effective = shift.resolve(real_now)
    price_info = (coordinator.data or {}).get("priceInfo", [])

    return {
        "subentry_id": view.subentry_id,
        "title": coordinator.view.title if coordinator.view else None,
        "mode": shift.describe(),
        "offset": {
            "days": shift.days,
            "years": shift.years,
            "hours": shift.hours,
            "minutes": shift.minutes,
        },
        "headless": coordinator.headless,
        "realistic_tomorrow": uses_realistic_tomorrow(coordinator.view),
        "tomorrow_arrival_hour": tomorrow_arrival_hour(coordinator.view),
        "now_real": real_now.isoformat(),
        # None means the target date does not exist today (29 February in a
        # non-leap target year) - the view is deliberately unavailable.
        "now_effective": effective.isoformat() if effective else None,
        "has_data_coverage": shift.has_data_coverage(real_now),
        "interval_range": {
            "first": _interval_start(price_info[0]) if price_info else None,
            "last": _interval_start(price_info[-1]) if price_info else None,
        },
        "interval_count": len(price_info),
        "last_update_success": coordinator.last_update_success,
        "last_exception": str(coordinator.last_exception) if coordinator.last_exception else None,
    }


def _delivered_by(data: dict[str, Any] | None) -> dict[str, list[str]]:
    """Return which services delivered the prices of each day, for a source that asks several."""
    days: dict[str, set[str]] = {}
    for interval in (data or {}).get("priceInfo", []):
        if (service := interval.get("delivered_by")) and (start := _interval_start(interval)):
            days.setdefault(start[:10], set()).add(service)
    return {day: sorted(services) for day, services in days.items()}


def _interval_start(interval: dict[str, Any]) -> str | None:
    """Return an interval's start as an ISO string, whatever type it carries."""
    starts_at = interval.get("startsAt")
    if starts_at is None:
        return None
    return starts_at.isoformat() if hasattr(starts_at, "isoformat") else str(starts_at)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    data = _collect_entry_diagnostics(entry)
    data["appliance_runs"] = appliance_runs_diagnostics(hass)
    # Key-based redaction can't see a home id or an address inside a message (e.g. an exception text)
    secrets = {entry.title, entry.data[CONF_ACCOUNT_ID], entry.data[CONF_ACCOUNT_NAME]}
    for subentry in entry.subentries.values():
        # A battery's name is left out of its part; as a word it would be taken out of every text
        title = None if subentry.subentry_type == SUBENTRY_TYPE_BATTERY else subentry.title
        secrets |= {title, subentry.data[CONF_HOME_ID]}
    return _scrub_strings(
        async_redact_data(data, REDACT_KEYS | {CONF_FORECAST_SERVER} | get_provider(entry).redact_keys),
        {value for value in secrets if value},
    )


def _scrub_strings(value: Any, secrets: set[str]) -> Any:
    """Replace every occurrence of a secret inside the strings of a nested structure."""
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, REDACTED)
        return value
    if isinstance(value, dict):
        return {key: _scrub_strings(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub_strings(item, secrets) for item in value]
    return value


def _collect_entry_diagnostics(entry: ElectricityPricesConfigEntry) -> dict[str, Any]:
    """Collect the raw diagnostics of a config entry, before redaction."""
    return {
        "entry": {
            "entry_id": entry.entry_id,
            "version": entry.version,
            "minor_version": entry.minor_version,
            "domain": entry.domain,
            "title": entry.title,
            "state": str(entry.state),
        },
        # As the source reads them, which knows what a service was called before
        "services": ElectricityPricesExchangeProvider.chosen(entry.data) if CONF_SERVICES in entry.data else None,
        "batteries": [_battery_diagnostics(battery) for battery in entry.runtime_data.batteries.values()],
        "homes": [
            _home_diagnostics(
                home,
                [
                    view
                    for view in entry.runtime_data.views.values()
                    if view.coordinator.home_config.subentry_id == home.subentry_id
                ],
            )
            for home in entry.runtime_data.homes.values()
        ],
    }


def _battery_diagnostics(battery: ElectricityPricesBatteryCoordinator) -> dict[str, Any]:
    """Describe one battery and its plan."""
    data = battery.data
    return {
        "subentry_id": battery.subentry_id,
        "home_subentry_id": battery.home.subentry_id,
        "settings": {
            name: value for name, value in battery.settings.items() if name not in (CONF_HOME_ID, CONF_HOME_KEY)
        },
        "state_of_charge": read_soc(battery.hass, battery.soc_entity),
        "last_update_success": battery.last_update_success,
        "plan": None
        if data is None
        else {
            "updated_at": data.updated_at.isoformat(),
            "saving": data.plan.saving,
            "inputs": {
                "consumption": data.household.consumption.origin.value,
                "sun": data.household.sun.origin.value,
                "problems": [{"kind": p.kind.value, "subject": p.subject} for p in data.household.problems],
            },
            **describe_plan(data.plan, 1, dt_util.UTC),
        },
    }


def _home_diagnostics(home: ElectricityPricesHomeData, views: list[ElectricityPricesHomeData]) -> dict[str, Any]:
    """Describe one home with its time-travel views."""
    coordinator = home.coordinator
    lifecycle = coordinator.lifecycle

    # Get period metadata from coordinator data
    price_periods = coordinator.data.get("pricePeriods", {}) if coordinator.data else {}

    return {
        "subentry_id": home.subentry_id,
        "title": coordinator.home_config.title,
        "home_id": coordinator.home_config.home_id,
        "options": dict(coordinator.home_config.options),
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval": str(coordinator.update_interval),
            "data": coordinator.data,
            "update_timestamps": {
                "price": coordinator.last_successful_update.isoformat() if coordinator.last_successful_update else None,
                "user": coordinator.last_user_update.isoformat() if coordinator.last_user_update else None,
                "last_coordinator_update": lifecycle.last_coordinator_update.isoformat()
                if lifecycle.last_coordinator_update
                else None,
            },
            "lifecycle": {
                "state": lifecycle.state,
                "is_fetching": lifecycle.is_fetching,
                "api_calls_today": lifecycle.api_calls_today,
                "last_api_call_date": lifecycle.api_call_date.isoformat() if lifecycle.api_call_date else None,
            },
        },
        "delivered_by": _delivered_by(coordinator.data),
        "periods": {
            "best_price": {
                "count": len(price_periods.get("best_price", {}).get("periods", [])),
                "metadata": price_periods.get("best_price", {}).get("metadata", {}),
            },
            "peak_price": {
                "count": len(price_periods.get("peak_price", {}).get("periods", [])),
                "metadata": price_periods.get("peak_price", {}).get("metadata", {}),
            },
        },
        "cache_status": {
            "user_data_cached": coordinator.account is not None,
            "has_price_data": coordinator.data is not None and "priceInfo" in (coordinator.data or {}),
            "transformer_cache_valid": coordinator.transformed_data_cached,
            "period_calculator_cache_valid": coordinator.periods_cached,
        },
        "error": {
            "last_exception": str(coordinator.last_exception) if coordinator.last_exception else None,
        },
        "time_travel_views": [_view_diagnostics(view) for view in views],
    }
