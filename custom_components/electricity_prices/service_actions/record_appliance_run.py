"""Remember the energy and duration of a finished run of an appliance."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.logic.appliance_runs import implausible, remember
from custom_components.electricity_prices.utils.appliance_runs import (
    APPLIANCE_TYPES,
    ATTR_DEVICE,
    ATTR_PROGRAM,
    ATTR_TYPE,
    PROGRAM,
    appliance_key,
    appliance_schema,
    appliances,
    async_save,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr

if TYPE_CHECKING:
    from homeassistant.core import ServiceCall, ServiceResponse

RECORD_APPLIANCE_RUN_SERVICE_NAME = "record_appliance_run"

RECORD_APPLIANCE_RUN_SERVICE_SCHEMA = appliance_schema(
    {
        probatio.Optional(ATTR_PROGRAM, default=""): PROGRAM,
        probatio.Optional(ATTR_TYPE): APPLIANCE_TYPES,
        probatio.Required("energy_kwh"): probatio.Coerce(float),
        probatio.Required("duration"): cv.positive_time_period,
    }
)


async def handle_record_appliance_run(call: ServiceCall) -> ServiceResponse:
    """Handle the record_appliance_run service call."""
    device_id = call.data.get(ATTR_DEVICE)
    if device_id and dr.async_get(call.hass).async_get(device_id) is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="appliance_device_not_found")

    energy = call.data["energy_kwh"]
    minutes = call.data["duration"].total_seconds() / 60
    # A meter that reports nothing sensible must not fail the automation that ran the appliance
    reason = implausible(energy, minutes)
    program = call.data[ATTR_PROGRAM]
    if reason:
        stored = appliances(call.hass).get(appliance_key(call.data))
        runs = len(stored["programs"].get(program, [])) if stored else 0
    else:
        run = [round(energy, 3), round(minutes, 1)]
        runs = remember(appliances(call.hass), appliance_key(call.data), program, run, call.data.get(ATTR_TYPE))
        await async_save(call.hass)
    return {"recorded": reason is None, "reason": reason, "runs": runs}
