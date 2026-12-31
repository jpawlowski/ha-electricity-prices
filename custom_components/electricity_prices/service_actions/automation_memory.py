"""Service handlers for the values an automation keeps from one run to the next."""

from typing import TYPE_CHECKING

import probatio

from custom_components.electricity_prices.utils.automation_memory import async_get_automation_memory
from homeassistant.components.automation.const import DATA_COMPONENT
from homeassistant.helpers import config_validation as cv

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse
    from homeassistant.util.json import JsonValueType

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


def _empty_inputs(hass: HomeAssistant, entity_id: str) -> list[JsonValueType]:
    """
    Return the blueprint inputs of an automation that hold an empty list.

    A blueprint cannot tell that itself: actions that were added and removed again run without doing anything.
    """
    if (component := hass.data.get(DATA_COMPONENT)) is None or (entity := component.get_entity(entity_id)) is None:
        return []
    if not (blueprint := entity.raw_blueprint_inputs):
        return []
    return sorted(name for name, value in blueprint["use_blueprint"].get("input", {}).items() if value == [])


async def handle_get_automation_memory(call: ServiceCall) -> ServiceResponse:
    """Handle the get_automation_memory service call."""
    memory = async_get_automation_memory(call.hass)
    entity_id = call.data["automation"]
    return {**memory.read(memory.key_of(entity_id)), "empty_inputs": _empty_inputs(call.hass, entity_id)}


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
