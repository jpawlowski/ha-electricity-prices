"""Forget what was recorded about an appliance, or about one of its programs."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.utils.appliance_runs import (
    ATTR_PROGRAM,
    appliance_key,
    appliance_schema,
    appliances,
    async_save,
)
from homeassistant.helpers import config_validation as cv

if TYPE_CHECKING:
    from homeassistant.core import ServiceCall, ServiceResponse

FORGET_APPLIANCE_RUNS_SERVICE_NAME = "forget_appliance_runs"

FORGET_APPLIANCE_RUNS_SERVICE_SCHEMA = appliance_schema({probatio.Optional(ATTR_PROGRAM): cv.string})


async def handle_forget_appliance_runs(call: ServiceCall) -> ServiceResponse:
    """Handle the forget_appliance_runs service call."""
    recorded = appliances(call.hass)
    key = appliance_key(call.data)
    forgotten = 0
    if stored := recorded.get(key):
        if ATTR_PROGRAM in call.data:
            forgotten = len(stored["programs"].pop(call.data[ATTR_PROGRAM].strip(), []))
        else:
            forgotten = sum(len(runs) for runs in stored["programs"].values())
            stored["programs"].clear()
        if not stored["programs"]:
            del recorded[key]
        await async_save(call.hass)
    return {"forgotten": forgotten}
