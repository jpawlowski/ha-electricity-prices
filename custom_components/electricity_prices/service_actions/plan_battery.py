"""
Service handler for the plan_battery action.

With the device of a battery it answers with the plan that battery's sensors show. Else it plans for the values given,
with a fixed consumption and no sun. `bands`, `charging` and `reason` are what the balcony battery blueprint reads.
"""

from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import probatio

from custom_components.electricity_prices.const import DOMAIN, get_display_unit_factor, get_display_unit_string
from custom_components.electricity_prices.entity_utils.battery import describe_plan
from custom_components.electricity_prices.logic.battery import Battery, Plan, Quarter, plan_battery
from custom_components.electricity_prices.logic.charging import BalconyBattery, ChargingBlock, plan_balcony_battery
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.entity_resolver import or_entity_ref, resolve_entity_references
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.util import dt as dt_util

from .helpers import (
    INTERVAL_MINUTES,
    async_fetch_service_intervals,
    floor_to_quarter_hour,
    interval_end,
    localize_to_home_tz,
    resolve_home_timezone,
    resolve_service_target,
)

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator.battery import ElectricityPricesBatteryCoordinator
    from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse

PLAN_BATTERY_SERVICE_NAME = "plan_battery"

_ENTITY_PARAMS: dict[str, type] = {
    "battery_capacity_kwh": float,
    "current_soc_percent": float,
    "reserve_soc_percent": float,
    "target_soc_percent": float,
    "max_charge_power_w": int,
    "max_discharge_power_w": int,
    "average_consumption_w": int,
    "round_trip_efficiency": float,
    "min_advantage_per_kwh": float,
    "charge_not_before": datetime,
}


def _number(minimum: float, maximum: float, kind: type = float) -> Any:
    return or_entity_ref(probatio.All(probatio.Coerce(kind), probatio.Range(min=minimum, max=maximum)))


PLAN_BATTERY_SERVICE_SCHEMA = probatio.Schema(
    {
        probatio.Optional("device_id", default=""): cv.string,
        probatio.Optional("battery_capacity_kwh"): _number(0.1, 1000),
        probatio.Optional("current_soc_percent"): _number(0, 100),
        probatio.Optional("reserve_soc_percent", default=10.0): _number(0, 100),
        probatio.Optional("target_soc_percent", default=100.0): _number(0, 100),
        probatio.Optional("max_charge_power_w"): _number(50, 100000, int),
        probatio.Optional("average_consumption_w"): _number(10, 100000, int),
        probatio.Optional("round_trip_efficiency", default=0.75): _number(0.4, 1),
        probatio.Optional("max_discharge_power_w"): _number(50, 100000, int),
        probatio.Optional("allow_feed_in", default=False): cv.boolean,
        probatio.Optional("min_advantage_per_kwh", default=0.0): _number(0, 100000),
        probatio.Optional("allow_grid_charging", default=False): cv.boolean,
        probatio.Optional("charge_not_before"): or_entity_ref(cv.datetime),
        probatio.Optional("use_base_unit", default=False): cv.boolean,
    }
)


def _check_charging(data: dict[str, Any]) -> None:
    """Refuse to plan charging from settings that cannot work."""
    if not data["allow_grid_charging"]:
        return
    for field in ("current_soc_percent", "max_charge_power_w"):
        if field not in data:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="battery_charging_needs",
                translation_placeholders={"field": field},
            )
    if data["target_soc_percent"] <= data["reserve_soc_percent"]:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="battery_target_below_reserve",
            translation_placeholders={
                "target": f"{data['target_soc_percent']:g}",
                "reserve": f"{data['reserve_soc_percent']:g}",
            },
        )


async def _async_prices(
    coordinator: Any, start: datetime, end: datetime
) -> tuple[list[tuple[float, float | None]], bool]:
    """Return the prices of the quarter hours from `start` on up to the first gap, and whether they could be read."""
    intervals, fetch_ok = await async_fetch_service_intervals(
        coordinator, start_time=start, end_time=end, service_label=PLAN_BATTERY_SERVICE_NAME
    )
    # By the moment: in the night the clocks go back, the repeated hour may arrive interleaved.
    moments = sorted(
        (
            (
                dt_util.as_utc(datetime.fromisoformat(str(interval["startsAt"]))),
                interval.get("total"),
                interval.get("feed_in"),
            )
            for interval in intervals
        ),
        key=lambda moment: moment[0],
    )
    prices: list[tuple[float, float | None]] = []
    expected = dt_util.as_utc(start)
    for begin, total, feed_in in moments:
        if begin != expected or total is None:
            break
        prices.append((float(total), feed_in))
        expected = dt_util.as_utc(interval_end(begin))
    return prices, fetch_ok


def _quarters_until(start: datetime, moment: datetime) -> int:
    """Return the index of the first quarter hour from `start` that does not begin before `moment`."""
    seconds = (dt_util.as_utc(moment) - dt_util.as_utc(start)).total_seconds()
    return max(0, -int(-seconds // (INTERVAL_MINUTES * 60)))


def _charging(block: ChargingBlock | None, start: datetime, factor: int, home_tz: ZoneInfo) -> dict[str, Any] | None:
    if block is None:
        return None
    begins = dt_util.as_utc(start) + timedelta(minutes=INTERVAL_MINUTES * block.first)
    return {
        "start": begins.astimezone(home_tz).isoformat(),
        "end": (begins + timedelta(minutes=INTERVAL_MINUTES * block.quarters)).astimezone(home_tz).isoformat(),
        "duration_minutes": INTERVAL_MINUTES * block.quarters,
        "energy_kwh": round(block.energy_kwh, 4),
        "price_mean": round(block.cost / block.energy_kwh * factor, 4),
        "saving": round(block.saving * factor, 4),
    }


def _battery_of_device(hass: HomeAssistant, device_id: str) -> ElectricityPricesBatteryCoordinator | None:
    """Return the battery whose device was given, or None if it is another device."""
    if not device_id:
        return None
    device, entry = dr.async_get_device_and_config_entry_for_domain(
        hass, device_id, domain=DOMAIN, include_child_devices=False
    )
    if device is None or entry is None or entry.state is not ConfigEntryState.LOADED:
        return None
    return entry.runtime_data.batteries.get(device.config_subentry_id or "")


def _units(entry: Any, home_config: Any, use_base_unit: bool) -> tuple[str, int, str]:
    """Return the currency of a home, the factor from it and the unit of prices."""
    currency = get_home_currency(entry, home_config)
    if use_base_unit:
        return currency, 1, f"{currency}/kWh"
    return currency, get_display_unit_factor(home_config), get_display_unit_string(home_config, currency)


def _battery_response(battery: ElectricityPricesBatteryCoordinator, call: ServiceCall) -> ServiceResponse:
    """Answer with the plan of a battery, which its settings decide and not the call."""
    # The schema fills in defaults, which nobody gave
    defaults = PLAN_BATTERY_SERVICE_SCHEMA({})
    if given := sorted(
        name
        for name, value in call.data.items()
        if name not in ("device_id", "use_base_unit") and (name not in defaults or defaults[name] != value)
    ):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="battery_values_with_device",
            translation_placeholders={"fields": ", ".join(given)},
        )
    home = battery.home.home_config
    currency, factor, unit = _units(battery.config_entry, home, bool(call.data.get("use_base_unit")))
    data = battery.data if battery.last_update_success else None
    return {
        "success": data is not None,
        "home_id": home.home_id,
        "currency": currency,
        "price_unit": unit,
        **describe_plan(data.plan if data else None, factor, home.time_zone),
        "updated_at": data.updated_at.isoformat() if data else None,
        "inputs": {
            "consumption": data.household.consumption.origin.value,
            "sun": data.household.sun.origin.value,
        }
        if data
        else None,
    }


async def _async_plan_values(
    hass: HomeAssistant,
    data: dict[str, Any],
    prices: list[tuple[float, float | None]],
    start: datetime,
    running_share: float,
    factor: int,
) -> Plan | None:
    """Plan the battery of the values given, if they tell its charge and a power."""
    charge = data.get("max_charge_power_w", data.get("max_discharge_power_w"))
    if "current_soc_percent" not in data or charge is None:
        return None
    consumption = data["average_consumption_w"] / 4000
    quarters = [
        Quarter(
            dt_util.as_local(dt_util.as_utc(start) + timedelta(minutes=INTERVAL_MINUTES * index)),
            price,
            feed_in,
            consumption,
        )
        for index, (price, feed_in) in enumerate(prices)
    ]
    battery = Battery(
        capacity_kwh=float(data["battery_capacity_kwh"]),
        soc_percent=float(data["current_soc_percent"]),
        charge_power_w=float(charge),
        discharge_power_w=float(data.get("max_discharge_power_w", charge)),
        reserve_percent=float(data["reserve_soc_percent"]),
        target_percent=float(data["target_soc_percent"]),
        round_trip_efficiency=float(data["round_trip_efficiency"]),
        min_advantage=float(data["min_advantage_per_kwh"]) / factor,
        may_charge_from_grid=data["allow_grid_charging"],
        may_feed_in=data.get("allow_feed_in", False),
    )
    return await hass.async_add_executor_job(partial(plan_battery, quarters, battery, running_share=running_share))


async def handle_plan_battery(call: ServiceCall) -> ServiceResponse:
    """Handle the plan_battery service call."""
    hass: HomeAssistant = call.hass
    if battery := _battery_of_device(hass, call.data.get("device_id", "")):
        return _battery_response(battery, call)
    data, resolved_refs = resolve_entity_references(hass, call.data, _ENTITY_PARAMS, PLAN_BATTERY_SERVICE_SCHEMA)
    for field in ("battery_capacity_kwh", "average_consumption_w"):
        if field not in data:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="battery_value_missing",
                translation_placeholders={"field": field},
            )
    _check_charging(data)

    target = resolve_service_target(hass, data.get("device_id", ""))
    coordinator = target.coordinator
    home_tz = ZoneInfo(resolve_home_timezone(coordinator))
    now = target.now(home_tz)
    start = floor_to_quarter_hour(now)
    midnight = start.replace(hour=0, minute=0) + timedelta(days=1)

    currency, factor, price_unit = _units(target.entry, coordinator.home_config, data["use_base_unit"])

    response: dict[str, Any] = {
        "success": True,
        "home_id": coordinator.home_config.home_id,
        "currency": currency,
        "price_unit": price_unit,
        "plan_start": start.isoformat(),
        "plan_end": start.isoformat(),
        "includes_tomorrow": False,
        # What the other actions say about their range; the plan has no range and no deadline of its own
        "prices_known_until": None,
        "search_range_covered": False,
        "latest_start": None,
        "bands": "",
        "charging": None,
        "reason": None,
        "plan": [],
        "soc_forecast": [],
        "updated_at": now.isoformat(),
        "inputs": {"consumption": "fixed", "sun": "nothing"},
    }
    if resolved_refs:
        response["_resolved"] = resolved_refs

    # Asked separately, so that a tomorrow that cannot be read does not cost today.
    today, today_ok = await _async_prices(coordinator, start, midnight)
    if not today:
        response.update(success=today_ok, reason="no_data_in_range" if today_ok else "price_data_unavailable")
        return response
    tomorrow: list[tuple[float, float | None]] = []
    if dt_util.as_utc(start) + timedelta(minutes=INTERVAL_MINUTES * len(today)) >= dt_util.as_utc(midnight):
        tomorrow, _ = await _async_prices(coordinator, midnight, midnight + timedelta(days=1))
    prices = today + tomorrow
    running_share = 1 - (dt_util.as_utc(now) - dt_util.as_utc(start)) / timedelta(minutes=INTERVAL_MINUTES)

    # A block begins with a whole quarter hour.
    first = _quarters_until(start, now)
    if "charge_not_before" in data:
        first = max(first, _quarters_until(start, localize_to_home_tz(data["charge_not_before"], home_tz)))

    battery = BalconyBattery(
        capacity_kwh=float(data["battery_capacity_kwh"]),
        reserve_percent=float(data["reserve_soc_percent"]),
        target_percent=float(data["target_soc_percent"]),
        charge_power_w=float(data.get("max_charge_power_w", 0)),
        consumption_w=float(data["average_consumption_w"]),
        round_trip_efficiency=float(data["round_trip_efficiency"]),
        min_advantage=float(data["min_advantage_per_kwh"]) / factor,
    )
    new_plan = await _async_plan_values(hass, data, prices, start, running_share, factor)
    response.update(describe_plan(new_plan, factor, home_tz))
    plan = plan_balcony_battery(
        [price for price, _ in prices],
        battery,
        soc_percent=data.get("current_soc_percent"),
        may_charge=data["allow_grid_charging"],
        first=first,
        next_day=len(today),
        running_share=running_share,
    )

    known = (dt_util.as_utc(start) + timedelta(minutes=INTERVAL_MINUTES * len(prices))).astimezone(home_tz)
    response.update(
        plan_end=known.isoformat(),
        prices_known_until=known.isoformat(),
        # The plan looks to the end of tomorrow
        search_range_covered=dt_util.as_utc(known) >= dt_util.as_utc(midnight + timedelta(days=1)),
        includes_tomorrow=bool(tomorrow),
        bands=plan.bands,
        charging=_charging(plan.block, start, factor, home_tz),
        reason=plan.reason,
    )
    return response
