"""Say what energy and duration to expect of the next run of an appliance."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.logic.appliance_runs import estimate
from custom_components.electricity_prices.utils.appliance_runs import (
    APPLIANCE_TYPES,
    ATTR_PROGRAM,
    ATTR_TYPE,
    appliance_key,
    appliance_schema,
    appliances,
)
from homeassistant.helpers import config_validation as cv

if TYPE_CHECKING:
    from homeassistant.core import ServiceCall, ServiceResponse

GET_APPLIANCE_ESTIMATE_SERVICE_NAME = "get_appliance_estimate"

GET_APPLIANCE_ESTIMATE_SERVICE_SCHEMA = appliance_schema(
    {
        probatio.Optional(ATTR_PROGRAM, default=""): cv.string,
        probatio.Optional(ATTR_TYPE): APPLIANCE_TYPES,
    }
)


async def handle_get_appliance_estimate(call: ServiceCall) -> ServiceResponse:
    """Handle the get_appliance_estimate service call."""
    stored = appliances(call.hass).get(appliance_key(call.data))
    return estimate(stored, call.data[ATTR_PROGRAM].strip(), call.data.get(ATTR_TYPE))
