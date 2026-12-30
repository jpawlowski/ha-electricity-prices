"""
Service handler for get_price service.

This service fetches raw price interval data for any time range using the
interval pool's intelligent caching. Only intervals not already cached are
fetched from the price source.

Functions:
    handle_get_price: Service handler for fetching price data

"""

from datetime import datetime
import logging
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import probatio

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.entity_resolver import or_entity_ref, resolve_entity_references
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.redact import partial_redact
from homeassistant.util import dt as dt_util

from .helpers import (
    async_fetch_service_intervals,
    forecast_response_fields,
    localize_to_home_tz,
    resolve_home_timezone,
    resolve_service_target,
    validate_include_forecast,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse

_LOGGER = logging.getLogger(__name__)

GET_PRICE_SERVICE_NAME = "get_price"

_PRICE_ENTITY_PARAMS: dict[str, type] = {
    "start_time": datetime,
    "end_time": datetime,
}

GET_PRICE_SERVICE_SCHEMA = probatio.Schema(
    {
        probatio.Optional("device_id", default=""): cv.string,
        probatio.Required("start_time"): or_entity_ref(cv.datetime),
        probatio.Required("end_time"): or_entity_ref(cv.datetime),
        probatio.Optional("include_forecast", default=False): cv.boolean,
    }
)


async def handle_get_price(call: ServiceCall) -> ServiceResponse:
    """
    Handle get_price service call.

    Fetches price data for a specified time range using the interval pool.
    The pool intelligently caches intervals and only fetches missing data from the API.

    Args:
        call: Service call with device_id, start_time, and end_time

    Returns:
        Dict with price data and metadata

    Raises:
        ServiceValidationError: If arguments invalid or request fails

    """
    hass: HomeAssistant = call.hass

    # Resolve entity references
    data, resolved_refs = resolve_entity_references(hass, call.data, _PRICE_ENTITY_PARAMS, GET_PRICE_SERVICE_SCHEMA)

    device_id: str = data.get("device_id", "")
    start_time: datetime = data["start_time"]
    end_time: datetime = data["end_time"]

    # Validate and get entry data
    target = resolve_service_target(hass, device_id)
    coordinator = target.coordinator

    home_id = coordinator.home_config.home_id
    include_forecast: bool = data.get("include_forecast", False)
    validate_include_forecast(coordinator, include_forecast)

    home_tz = ZoneInfo(resolve_home_timezone(coordinator))
    start_time = localize_to_home_tz(start_time, home_tz)
    end_time = localize_to_home_tz(end_time, home_tz)

    # Validate: end must be after start
    if dt_util.as_utc(end_time) <= dt_util.as_utc(start_time):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="end_before_start",
        )

    _LOGGER.debug(
        "get_price service called: device_id=%s, home_id=%s, range=%s to %s",
        device_id,
        partial_redact(home_id),
        start_time,
        end_time,
    )

    price_info, fetch_ok = await async_fetch_service_intervals(
        coordinator,
        start_time=start_time,
        end_time=end_time,
        service_label="get_price",
        include_forecast=include_forecast,
        quarter_hours=False,
    )

    if not fetch_ok:
        # Price data could not be fetched (API outage on an uncached range). Return a
        # well-formed empty response with success=False so automations can detect this
        # without inspecting the data fields.
        response = {
            "success": False,
            "reason": "price_data_unavailable",
            "home_id": home_id,
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "interval_count": 0,
            "price_info": [],
            **forecast_response_fields(include_forecast, []),
        }
        if resolved_refs:
            response["_resolved"] = resolved_refs
        _LOGGER.info("get_price service completed: price data unavailable")
        return response

    # Add metadata to response
    response = {
        "success": True,
        "home_id": home_id,
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
        "interval_count": len(price_info),
        "price_info": price_info,
        **forecast_response_fields(include_forecast, price_info),
    }

    _LOGGER.info(
        "get_price service completed: fetched %d intervals",
        len(price_info),
    )

    if resolved_refs:
        response["_resolved"] = resolved_refs

    return response
