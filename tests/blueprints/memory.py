"""What the appliance automations remember, as their tests set it up, read it and set it."""

from custom_components.electricity_prices.service_actions import (
    automation_memory as actions,
    get_appliance_estimate as estimate,
    record_appliance_run as record,
)
from custom_components.electricity_prices.utils.appliance_runs import async_setup_appliance_runs
from custom_components.electricity_prices.utils.automation_memory import (
    async_get_automation_memory,
    async_setup_automation_memory,
)
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

HOME_CONNECT = (
    "pinned",
    "shown",
    "kwh",
    "cost",
    "base",
    "finished",
    "due",
    "sent",
    "duration",
    "wet",
    "told",
    "owner",
    "claimed",
    "dropped",
    "dryer",
    "began",
    "priced",
    "sun",
    "gone",
)
SMART_PLUG = (
    "start",
    "end",
    "kwh",
    "cost",
    "base",
    "finished",
    "due",
    "wet",
    "told",
    "owner",
    "claimed",
    "dryer",
    "pinned",
    "began",
    "priced",
    "sun",
)


async def async_setup_memory(hass: HomeAssistant) -> None:
    """Load the stores and register the actions the blueprints use, as the integration does."""
    await async_setup_automation_memory(hass)
    await async_setup_appliance_runs(hass)
    hass.services.async_register(
        "electricity_prices",
        estimate.GET_APPLIANCE_ESTIMATE_SERVICE_NAME,
        estimate.handle_get_appliance_estimate,
        schema=estimate.GET_APPLIANCE_ESTIMATE_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        "electricity_prices",
        record.RECORD_APPLIANCE_RUN_SERVICE_NAME,
        record.handle_record_appliance_run,
        schema=record.RECORD_APPLIANCE_RUN_SERVICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        "electricity_prices",
        actions.GET_AUTOMATION_MEMORY_SERVICE_NAME,
        actions.handle_get_automation_memory,
        schema=actions.GET_AUTOMATION_MEMORY_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        "electricity_prices",
        actions.CHANGE_AUTOMATION_MEMORY_SERVICE_NAME,
        actions.handle_change_automation_memory,
        schema=actions.CHANGE_AUTOMATION_MEMORY_SERVICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )


async def async_stop_memory(hass: HomeAssistant) -> None:
    """Cancel the pending wake-up of the store when a test ends."""
    if hass.services.has_service("electricity_prices", actions.GET_AUTOMATION_MEMORY_SERVICE_NAME):
        await async_get_automation_memory(hass).async_remove()


def break_memory(hass: HomeAssistant) -> None:
    """Let every read fail, as with a store that cannot be read."""

    async def unreadable(_call: ServiceCall) -> None:
        raise HomeAssistantError("unreadable")

    hass.services.async_register(
        "electricity_prices",
        actions.GET_AUTOMATION_MEMORY_SERVICE_NAME,
        unreadable,
        supports_response=SupportsResponse.ONLY,
    )


def _only_automation(hass: HomeAssistant) -> tuple[str, tuple[str, ...]]:
    """Return the key of the one automation of a test and the fields of its blueprint."""
    (entity_id,) = hass.states.async_entity_ids("automation")
    entity = hass.data["automation"].get_entity(entity_id)
    fields = SMART_PLUG if "smart_plug" in entity.referenced_blueprint else HOME_CONNECT
    return async_get_automation_memory(hass).key_of(entity_id), fields


def values(hass: HomeAssistant) -> dict[str, float]:
    """Return everything remembered, the wake-up times included."""
    key, _ = _only_automation(hass)
    return async_get_automation_memory(hass).read(key)["values"]


def remembered(hass: HomeAssistant) -> list[float]:
    """Return the values in the order of the blueprint, 0 for one that is not there."""
    key, fields = _only_automation(hass)
    kept = async_get_automation_memory(hass).read(key)["values"]
    return [float(kept.get(name, 0)) for name in fields]


def remember(hass: HomeAssistant, **changed: float | None) -> None:
    """Change what is remembered, as a run of the automation would."""
    key, _ = _only_automation(hass)
    async_get_automation_memory(hass).change(key, expect={}, values=changed, add={})
