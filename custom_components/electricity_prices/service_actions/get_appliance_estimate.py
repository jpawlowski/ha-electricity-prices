"""Say what energy and duration to expect of the next run of an appliance."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.logic.appliance_runs import estimate
from custom_components.electricity_prices.utils.appliance_runs import (
    APPLIANCE_TYPES,
    ATTR_DEVICE,
    ATTR_NAME,
    ATTR_PROGRAM,
    ATTR_TYPE,
    PROGRAM,
    appliance_key,
    appliances,
    described,
    estimate_schema,
    used_last,
)

if TYPE_CHECKING:
    from homeassistant.core import ServiceCall, ServiceResponse

GET_APPLIANCE_ESTIMATE_SERVICE_NAME = "get_appliance_estimate"

GET_APPLIANCE_ESTIMATE_SERVICE_SCHEMA = estimate_schema(
    {
        probatio.Optional(ATTR_PROGRAM, default=""): PROGRAM,
        probatio.Optional(ATTR_TYPE): APPLIANCE_TYPES,
    }
)


async def handle_get_appliance_estimate(call: ServiceCall) -> ServiceResponse:
    """Handle the get_appliance_estimate service call."""
    recorded = appliances(call.hass)
    kind = call.data.get(ATTR_TYPE)
    by_kind = ATTR_DEVICE not in call.data and ATTR_NAME not in call.data
    key = used_last(recorded, kind) if by_kind else appliance_key(call.data)
    answer = estimate(recorded.get(key) if key else None, call.data[ATTR_PROGRAM], kind)
    return {**answer, **described(key)} if by_kind else answer
