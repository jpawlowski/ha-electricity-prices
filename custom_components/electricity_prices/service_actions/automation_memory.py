"""Service handlers for the values an automation keeps from one run to the next."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.utils.automation_memory import async_get_automation_memory
from homeassistant.helpers import config_validation as cv

if TYPE_CHECKING:
    from homeassistant.core import ServiceCall, ServiceResponse

GET_AUTOMATION_MEMORY_SERVICE_NAME = "get_automation_memory"
CHANGE_AUTOMATION_MEMORY_SERVICE_NAME = "change_automation_memory"

_NAME = probatio.All(cv.string, probatio.Match(r"^[a-z0-9_]{1,64}$"))
_SCALAR = probatio.Any(None, bool, int, float, str)
_VALUE = probatio.Any(_SCALAR, [_SCALAR])

GET_AUTOMATION_MEMORY_SERVICE_SCHEMA = probatio.Schema({probatio.Required("automation"): cv.entity_id})
CHANGE_AUTOMATION_MEMORY_SERVICE_SCHEMA = probatio.Schema(
    {
        probatio.Required("automation"): cv.entity_id,
        probatio.Optional("expect", default=dict): {_NAME: _VALUE},
        probatio.Optional("set", default=dict): {_NAME: _VALUE},
        probatio.Optional("add", default=dict): {_NAME: probatio.Coerce(float)},
    }
)


async def handle_get_automation_memory(call: ServiceCall) -> ServiceResponse:
    """Handle the get_automation_memory service call."""
    memory = async_get_automation_memory(call.hass)
    return memory.read(memory.key_of(call.data["automation"]))


async def handle_change_automation_memory(call: ServiceCall) -> ServiceResponse:
    """Handle the change_automation_memory service call."""
    memory = async_get_automation_memory(call.hass)
    result = memory.change(
        memory.key_of(call.data["automation"]),
        expect=call.data["expect"],
        values=call.data["set"],
        add=call.data["add"],
    )
    return result if call.return_response else None
