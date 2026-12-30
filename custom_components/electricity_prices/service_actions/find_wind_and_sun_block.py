"""
The action that finds the stretch with the most wind and sun, for a run whose price is the same at any time.

It is apart from the actions that plan by price: those speak of money in every field, this one of a share.
"""

from datetime import timedelta
import math
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import probatio

from custom_components.electricity_prices.api import WIND_SUN_CREDIT
from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.logic.wind_sun import QUARTER_HOUR, find_best_stretch
from custom_components.electricity_prices.utils.entity_resolver import or_entity_ref, resolve_entity_references
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .helpers import (
    INTERVAL_MINUTES,
    ceil_to_quarter_hour,
    floor_to_quarter_hour,
    localize_to_home_tz,
    resolve_service_target,
)

if TYPE_CHECKING:
    from homeassistant.core import ServiceCall, ServiceResponse

FIND_WIND_AND_SUN_BLOCK_SERVICE_NAME = "find_wind_and_sun_block"

MIN_DURATION = timedelta(minutes=1)
MAX_DURATION = timedelta(hours=12)

_ENTITY_PARAMS = {
    "duration": timedelta,
    "search_start": str,
    "search_end": str,
    "must_finish_by": str,
}

FIND_WIND_AND_SUN_BLOCK_SERVICE_SCHEMA = probatio.Schema(
    {
        probatio.Optional("device_id", default=""): cv.string,
        probatio.Required("duration"): or_entity_ref(
            probatio.All(cv.positive_time_period, probatio.Range(min=MIN_DURATION, max=MAX_DURATION))
        ),
        probatio.Optional("search_start"): or_entity_ref(cv.datetime),
        probatio.Exclusive("search_end", "end"): or_entity_ref(cv.datetime),
        probatio.Exclusive("must_finish_by", "end"): or_entity_ref(cv.datetime),
    }
)


async def handle_find_wind_and_sun_block(call: ServiceCall) -> ServiceResponse:
    """Return the stretch of a given length with the highest share of wind and sun."""
    data, _ = resolve_entity_references(call.hass, call.data, _ENTITY_PARAMS)
    coordinator = resolve_service_target(call.hass, data.get("device_id", "")).coordinator
    if (forecast := coordinator.wind_sun) is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_wind_sun")
    # An entity reference passes the schema unchecked, so the resolved value is checked here
    if not MIN_DURATION <= data["duration"] <= MAX_DURATION:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="duration_out_of_range",
            translation_placeholders={"value": str(data["duration"]), "max": "12"},
        )
    # The first call may come before the forecast was fetched in the background
    await forecast.async_refresh()

    zone = ZoneInfo(str(coordinator.home_config.time_zone))
    length = math.ceil(data["duration"] / QUARTER_HOUR)
    start = (
        ceil_to_quarter_hour(localize_to_home_tz(data["search_start"], zone))
        if "search_start" in data
        else floor_to_quarter_hour(coordinator.time.now().astimezone(zone))
    )
    deadline = data.get("must_finish_by")
    end = deadline if deadline is not None else data.get("search_end")
    if end is not None:
        end = localize_to_home_tz(end, zone)
        if deadline is not None:
            end = floor_to_quarter_hour(end)
        if end <= start:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="end_before_start")

    shares = [(each, share) for each, share in forecast.shares if each >= start and (end is None or each < end)]
    best = find_best_stretch(shares, length)
    response: ServiceResponse = {
        "duration_minutes": length * INTERVAL_MINUTES,
        "search_start": start.isoformat(),
        "search_end": end.isoformat() if end else None,
        "window_found": best is not None,
        "window": None,
        "attribution": WIND_SUN_CREDIT,
    }
    if best is None:
        response["reason"] = "insufficient_contiguous_window" if shares else "no_data_in_range"
        return response
    values = [share for _, share in best]
    response["window"] = {
        "start": best[0][0].astimezone(zone).isoformat(),
        "end": (best[-1][0] + QUARTER_HOUR).astimezone(zone).isoformat(),
        "duration_minutes": length * INTERVAL_MINUTES,
        "share_mean": round(sum(values) / len(values), 1),
        "share_min": round(min(values), 1),
        "share_max": round(max(values), 1),
        "intervals": [
            {"start_time": each.astimezone(zone).isoformat(), "share": round(share, 1)} for each, share in best
        ],
    }
    return response
