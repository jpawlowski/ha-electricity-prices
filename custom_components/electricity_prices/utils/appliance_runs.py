"""
The store of the recorded appliance runs.

One for the whole installation: an appliance belongs to no home. An appliance is known by its device in Home
Assistant, or by a name the caller gives, for one behind a plug.
"""

from typing import TYPE_CHECKING, Any

import probatio

from custom_components.electricity_prices.const import DOMAIN, LOGGER
from custom_components.electricity_prices.logic.appliance_runs import TYPICAL
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

if TYPE_CHECKING:
    from homeassistant.core import Event, HomeAssistant

ATTR_DEVICE = "appliance_device_id"
ATTR_NAME = "appliance_name"
ATTR_PROGRAM = "program"
ATTR_TYPE = "appliance_type"

_DEVICE = "device:"
_KEY: HassKey[_ApplianceRuns] = HassKey(f"{DOMAIN}_appliance_runs")

MAX_NAME = 100
_NAMED = probatio.All(cv.string, str.strip, probatio.Length(min=1, max=MAX_NAME))
# A program is the same however it is written, as an appliance is
PROGRAM = probatio.All(cv.string, str.strip, str.casefold, probatio.Length(max=MAX_NAME))

APPLIANCE_FIELDS: dict[Any, Any] = {
    probatio.Optional(ATTR_DEVICE): _NAMED,
    probatio.Optional(ATTR_NAME): _NAMED,
}
APPLIANCE_TYPES = probatio.In(list(TYPICAL))


def appliance_schema(fields: dict[Any, Any]) -> probatio.All:
    """Return the schema of an action on one appliance, named by exactly one of its two ways."""
    return probatio.All(
        probatio.Schema({**APPLIANCE_FIELDS, **fields}),
        cv.has_at_least_one_key(ATTR_DEVICE, ATTR_NAME),
        cv.has_at_most_one_key(ATTR_DEVICE, ATTR_NAME),
    )


def estimate_schema(fields: dict[Any, Any]) -> probatio.All:
    """Return the schema of a question about one appliance, or about the one of a kind used last."""
    return probatio.All(
        probatio.Schema({**APPLIANCE_FIELDS, **fields}),
        cv.has_at_least_one_key(ATTR_DEVICE, ATTR_NAME, ATTR_TYPE),
        cv.has_at_most_one_key(ATTR_DEVICE, ATTR_NAME),
    )


def used_last(recorded: dict[str, Any], appliance_type: str | None) -> str | None:
    """Return the key of the appliance of a kind whose run was recorded last."""
    return next((key for key in reversed(recorded) if recorded[key]["type"] == appliance_type), None)


def described(key: str | None) -> dict[str, str | None]:
    """Return an appliance the way a caller names it."""
    device = key.removeprefix(_DEVICE) if key and key.startswith(_DEVICE) else None
    name = key.removeprefix("name:") if key and not device else None
    return {ATTR_DEVICE: device, ATTR_NAME: name}


def appliance_key(data: dict[str, Any]) -> str:
    """Return what the store knows the appliance of a call by."""
    if device_id := data.get(ATTR_DEVICE):
        return f"{_DEVICE}{device_id}"
    return f"name:{data[ATTR_NAME].casefold()}"


def _store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.appliance_runs")


class _ApplianceRuns:
    """The appliances in memory and their one store, so that two saves never overtake each other."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = _store(hass)
        self.appliances: dict[str, Any] = {}
        self.broken = False

    async def async_load(self) -> None:
        try:
            data = await self.store.async_load()
            stored: dict[str, Any] = data["appliances"] if data is not None else {}
            for appliance in stored.values():
                _ = appliance["type"], appliance["programs"].values()
        except HomeAssistantError, NotImplementedError, OSError, KeyError, TypeError, AttributeError:
            # The prices and every other action go on without it, and the file is left as it is
            LOGGER.exception("The recorded appliance runs cannot be read")
            self.broken = True
            return
        registry = dr.async_get(self.hass)
        # Also a device removed while the integration was not loaded
        self.appliances = {
            key: value
            for key, value in stored.items()
            if not key.startswith(_DEVICE) or registry.async_get(key.removeprefix(_DEVICE))
        }
        if len(self.appliances) < len(stored):
            await self.async_save()

    async def async_save(self) -> None:
        # Nothing is written again once the last account has taken the file with it
        if not self.broken and self.hass.config_entries.async_entries(DOMAIN):
            await self.store.async_save({"appliances": self.appliances})


@callback
def appliances(hass: HomeAssistant) -> dict[str, Any]:
    """Return the recorded appliances, to read or to change."""
    runs = hass.data[_KEY]
    if runs.broken:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="appliance_runs_unreadable")
    return runs.appliances


async def async_save(hass: HomeAssistant) -> None:
    """Write the appliances down."""
    await hass.data[_KEY].async_save()


async def async_setup_appliance_runs(hass: HomeAssistant) -> None:
    """Load the store and forget an appliance with its device."""
    runs = hass.data[_KEY] = _ApplianceRuns(hass)
    await runs.async_load()

    async def removed(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        if event.data["action"] == "remove" and runs.appliances.pop(f"{_DEVICE}{event.data['device_id']}", None):
            await runs.async_save()

    hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, removed)


async def async_forget_appliance_runs(hass: HomeAssistant) -> None:
    """Remove everything recorded, together with the last config entry."""
    if (runs := hass.data.get(_KEY)) is None:
        # A disabled account was never set up, its file is there all the same
        await _store(hass).async_remove()
        return
    runs.appliances.clear()
    runs.broken = False
    await runs.store.async_remove()


def appliance_runs_diagnostics(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Describe what is recorded without the names of appliances and programs or their devices."""
    runs = hass.data.get(_KEY)
    recorded: dict[str, Any] = runs.appliances if runs else {}
    return [
        {
            "known_by": "device" if key.startswith(_DEVICE) else "name",
            "type": appliance["type"],
            "programs": [list(runs) for runs in appliance["programs"].values()],
        }
        for key, appliance in recorded.items()
    ]
