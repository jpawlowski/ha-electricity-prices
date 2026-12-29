"""Service handler for the plan_battery action: how dear the coming quarter hours are and when to charge."""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import probatio

from custom_components.electricity_prices.const import DOMAIN, get_display_unit_factor, get_display_unit_string
from custom_components.electricity_prices.logic.charging import BalconyBattery, ChargingBlock, plan_balcony_battery
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.entity_resolver import or_entity_ref, resolve_entity_references
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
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
    from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse

PLAN_BATTERY_SERVICE_NAME = "plan_battery"

_ENTITY_PARAMS: dict[str, type] = {
    "battery_capacity_kwh": float,
    "current_soc_percent": float,
    "reserve_soc_percent": float,
    "target_soc_percent": float,
    "max_charge_power_w": int,
    "average_consumption_w": int,
    "round_trip_efficiency": float,
    "min_advantage_per_kwh": float,
    "charge_not_before": datetime,
}


# The schema checks what is written in the call, `_check_values()` also what an entity says.
_LIMITS: dict[str, tuple[float, float]] = {
    "battery_capacity_kwh": (0.1, 1000),
    "current_soc_percent": (0, 100),
    "reserve_soc_percent": (0, 100),
    "target_soc_percent": (0, 100),
    "max_charge_power_w": (50, 100000),
    "average_consumption_w": (10, 100000),
    "round_trip_efficiency": (0.4, 1),
    "min_advantage_per_kwh": (0, 100000),
}


def _number(field: str, kind: type = float) -> Any:
    minimum, maximum = _LIMITS[field]
    return or_entity_ref(probatio.All(probatio.Coerce(kind), probatio.Range(min=minimum, max=maximum)))


PLAN_BATTERY_SERVICE_SCHEMA = probatio.Schema(
    {
        probatio.Optional("device_id", default=""): cv.string,
        probatio.Required("battery_capacity_kwh"): _number("battery_capacity_kwh"),
        probatio.Optional("current_soc_percent"): _number("current_soc_percent"),
        probatio.Optional("reserve_soc_percent", default=10.0): _number("reserve_soc_percent"),
        probatio.Optional("target_soc_percent", default=100.0): _number("target_soc_percent"),
        probatio.Optional("max_charge_power_w"): _number("max_charge_power_w", int),
        probatio.Required("average_consumption_w"): _number("average_consumption_w", int),
        probatio.Optional("round_trip_efficiency", default=0.75): _number("round_trip_efficiency"),
        probatio.Optional("min_advantage_per_kwh", default=0.0): _number("min_advantage_per_kwh"),
        probatio.Optional("allow_grid_charging", default=False): cv.boolean,
        probatio.Optional("charge_not_before"): or_entity_ref(cv.datetime),
        probatio.Optional("use_base_unit", default=False): cv.boolean,
    }
)


def _check_values(data: dict[str, Any]) -> None:
    """Refuse a value outside its limits, wherever it came from."""
    for field, (minimum, maximum) in _LIMITS.items():
        if field in data and not minimum <= data[field] <= maximum:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="battery_value_out_of_range",
                translation_placeholders={
                    "field": field,
                    "value": f"{data[field]:g}",
                    "minimum": f"{minimum:g}",
                    "maximum": f"{maximum:g}",
                },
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


async def _async_prices(coordinator: Any, start: datetime, end: datetime) -> tuple[list[float], bool]:
    """Return the prices of the quarter hours from `start` on up to the first gap, and whether they could be read."""
    intervals, fetch_ok = await async_fetch_service_intervals(
        coordinator, start_time=start, end_time=end, service_label=PLAN_BATTERY_SERVICE_NAME
    )
    # By the moment: in the night the clocks go back, the repeated hour may arrive interleaved.
    moments = sorted(
        (
            (dt_util.as_utc(datetime.fromisoformat(str(interval["startsAt"]))), interval.get("total"))
            for interval in intervals
        ),
        key=lambda moment: moment[0],
    )
    prices: list[float] = []
    expected = dt_util.as_utc(start)
    for begin, total in moments:
        if begin != expected or total is None:
            break
        prices.append(float(total))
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


async def handle_plan_battery(call: ServiceCall) -> ServiceResponse:
    """Handle the plan_battery service call."""
    hass: HomeAssistant = call.hass
    data, resolved_refs = resolve_entity_references(hass, call.data, _ENTITY_PARAMS)
    _check_values(data)
    _check_charging(data)

    target = resolve_service_target(hass, data.get("device_id", ""))
    coordinator = target.coordinator
    home_tz = ZoneInfo(resolve_home_timezone(coordinator))
    now = target.now(home_tz)
    start = floor_to_quarter_hour(now)
    midnight = start.replace(hour=0, minute=0) + timedelta(days=1)

    currency = get_home_currency(target.entry, coordinator.home_config)
    use_base_unit = data["use_base_unit"]
    factor = 1 if use_base_unit else get_display_unit_factor(coordinator.home_config)
    price_unit = f"{currency}/kWh" if use_base_unit else get_display_unit_string(coordinator.home_config, currency)

    response: dict[str, Any] = {
        "success": True,
        "home_id": coordinator.home_config.home_id,
        "currency": currency,
        "price_unit": price_unit,
        "plan_start": start.isoformat(),
        "plan_end": start.isoformat(),
        "includes_tomorrow": False,
        "bands": "",
        "charging": None,
        "reason": None,
    }
    if resolved_refs:
        response["_resolved"] = resolved_refs

    # Asked separately, so that a tomorrow that cannot be read does not cost today.
    today, today_ok = await _async_prices(coordinator, start, midnight)
    if not today:
        response.update(success=today_ok, reason="no_data_in_range" if today_ok else "price_data_unavailable")
        return response
    tomorrow: list[float] = []
    if dt_util.as_utc(start) + timedelta(minutes=INTERVAL_MINUTES * len(today)) >= dt_util.as_utc(midnight):
        tomorrow, _ = await _async_prices(coordinator, midnight, midnight + timedelta(days=1))
    prices = today + tomorrow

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
    plan = plan_balcony_battery(
        prices,
        battery,
        soc_percent=data.get("current_soc_percent"),
        may_charge=data["allow_grid_charging"],
        first=first,
        next_day=len(today),
        running_share=1 - (dt_util.as_utc(now) - dt_util.as_utc(start)) / timedelta(minutes=INTERVAL_MINUTES),
    )

    response.update(
        plan_end=(dt_util.as_utc(start) + timedelta(minutes=INTERVAL_MINUTES * len(prices)))
        .astimezone(home_tz)
        .isoformat(),
        includes_tomorrow=bool(tomorrow),
        bands=plan.bands,
        charging=_charging(plan.block, start, factor, home_tz),
        reason=plan.reason,
    )
    return response
