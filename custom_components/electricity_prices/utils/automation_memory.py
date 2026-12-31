"""
What the blueprints remember from one run of an automation to the next.

One store for the whole installation, loaded with the integration and independent of any config entry. An automation is
known by its ID in the entity registry, so that a renamed one keeps what it knows; one without such an ID by its entity
ID. A change happens at once, without waiting, so that two runs never overwrite each other.

A field whose name starts with `wake_` holds a Unix time. Once it has passed, the event
`electricity_prices_automation_wake` with the automation and the name is fired, and again every few minutes until the
field is removed or set later: a blueprint cannot act from a trigger template.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from custom_components.electricity_prices.const import DOMAIN, LOGGER
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.json import json_bytes
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

EVENT_WAKE = f"{DOMAIN}_automation_wake"
WAKE_PREFIX = "wake_"
WAKE_AGAIN = timedelta(minutes=5)
MAX_FIELDS = 32
MAX_BYTES = 4096
SAVE_DELAY = 5
_AUTOMATION = "automation"

_KEY: HassKey[ElectricityPricesAutomationMemory] = HassKey(f"{DOMAIN}_automation_memory")


def _error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders)


class ElectricityPricesAutomationMemory:
    """The values each automation keeps, and the wake-up calls among them."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Know nothing until loaded."""
        self._hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.automation_memory")
        self._automations: dict[str, dict[str, Any]] = {}
        self._broken = False
        self._fired: dict[tuple[str, str], tuple[float, datetime]] = {}
        self._cancel_wake: CALLBACK_TYPE | None = None
        self._started = False

    async def async_load(self) -> None:
        """Read the store, forget the automations that are gone and wake them once Home Assistant has started."""
        try:
            data = await self._store.async_load()
        except HomeAssistantError, NotImplementedError:
            # Better no answer than an empty one, which a blueprint would take for a fresh start
            LOGGER.exception("What the automations remember cannot be read")
            self._broken = True
            return
        self._automations = data["automations"] if data else {}
        self._forget_removed()
        self._hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._handle_registry)
        async_at_started(self._hass, self._async_start)

    @callback
    def _async_start(self, _hass: HomeAssistant) -> None:
        self._started = True
        self._schedule_wake()

    def key_of(self, entity_id: str) -> str:
        """Return what an automation is known by."""
        entry = er.async_get(self._hass).async_get(entity_id)
        if entry is not None and entry.domain == _AUTOMATION:
            return entry.id
        if entity_id.startswith(f"{_AUTOMATION}.") and self._hass.states.get(entity_id) is not None:
            return entity_id
        raise _error("automation_memory_unknown", entity=entity_id)

    def _entity_id_of(self, key: str) -> str | None:
        if key.startswith(f"{_AUTOMATION}."):
            return key
        entry = er.async_get(self._hass).entities.get_entry(key)
        return entry.entity_id if entry else None

    def read(self, key: str) -> dict[str, Any]:
        """Return the values of an automation and how often they changed."""
        self._check_readable()
        kept = self._automations.get(key)
        return {"values": dict(kept["values"]) if kept else {}, "revision": kept["revision"] if kept else 0}

    def _check_readable(self) -> None:
        if self._broken:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="automation_memory_unreadable")

    @callback
    def change(
        self, key: str, *, expect: Mapping[str, Any], values: Mapping[str, Any], add: Mapping[str, float]
    ) -> dict[str, Any]:
        """
        Change the values of an automation in one step, unless one is not what is expected.

        Args:
            key: The automation.
            expect: What fields have to hold for anything to change; None for a field that is not there.
            values: Fields to set; None removes one.
            add: Numbers to add to fields, which count as 0 while they are not there.

        Returns:
            Whether anything was applied, the values and the revision.

        """
        kept = self.read(key)
        now = kept["values"]
        if any(now.get(name) != wanted for name, wanted in expect.items()):
            return {"changed": False, **kept}
        new = dict(now)
        for name, value in values.items():
            if value is None:
                new.pop(name, None)
            else:
                new[name] = value
        for name, amount in add.items():
            before = new.get(name, 0)
            if not isinstance(before, int | float):
                raise _error("automation_memory_not_a_number", field=name)
            new[name] = before + amount
        if new == now:
            return {"changed": True, **kept}
        if len(new) > MAX_FIELDS or len(json_bytes(new)) > MAX_BYTES:
            raise _error("automation_memory_too_large")
        revision = kept["revision"] + 1
        self._automations[key] = {"values": new, "revision": revision}
        self._save()
        if any(name.startswith(WAKE_PREFIX) for name in {*now, *new}):
            self._schedule_wake()
        return {"changed": True, "values": dict(new), "revision": revision}

    def _save(self) -> None:
        # Home Assistant writes what is still waiting when it stops
        self._store.async_delay_save(lambda: {"automations": self._automations}, SAVE_DELAY)

    async def async_remove(self) -> None:
        """Forget everything, together with the last config entry."""
        self._automations = {}
        self._schedule_wake()
        await self._store.async_remove()

    def _forget_removed(self) -> None:
        gone = [
            key for key in self._automations if not key.startswith(f"{_AUTOMATION}.") and not self._entity_id_of(key)
        ]
        for key in gone:
            del self._automations[key]
        if gone:
            self._save()
            self._schedule_wake()

    @callback
    def _handle_registry(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        if event.data["action"] == "remove" and event.data["entity_id"].startswith(f"{_AUTOMATION}."):
            self._forget_removed()
            if self._automations.pop(event.data["entity_id"], None):
                self._save()

    def _wakes(self) -> list[tuple[tuple[str, str], float, datetime]]:
        """Return each wake-up call: which, for when it is set and when it is due."""
        calls = []
        for key, kept in self._automations.items():
            for name, value in kept["values"].items():
                if not name.startswith(WAKE_PREFIX) or not isinstance(value, int | float) or value <= 0:
                    continue
                call = key, name.removeprefix(WAKE_PREFIX)
                due = dt_util.utc_from_timestamp(value)
                if (fired := self._fired.get(call)) and fired[0] == value:
                    due = max(due, fired[1] + WAKE_AGAIN)
                calls.append((call, value, due))
        return calls

    @callback
    def _schedule_wake(self) -> None:
        if self._cancel_wake:
            self._cancel_wake()
            self._cancel_wake = None
        if not self._started or not (calls := self._wakes()):
            return
        next_due = max(min(due for _, _, due in calls), dt_util.utcnow() + timedelta(seconds=1))
        self._cancel_wake = async_track_point_in_utc_time(self._hass, self._wake, next_due)

    @callback
    def _wake(self, _now: datetime) -> None:
        self._cancel_wake = None
        now = dt_util.utcnow()
        for call, value, due in self._wakes():
            if due > now:
                continue
            self._fired[call] = value, now
            if entity_id := self._entity_id_of(call[0]):
                self._hass.bus.async_fire(EVENT_WAKE, {"automation": entity_id, "name": call[1]})
        self._schedule_wake()


async def async_setup_automation_memory(hass: HomeAssistant) -> None:
    """Load what the automations remember."""
    memory = hass.data[_KEY] = ElectricityPricesAutomationMemory(hass)
    await memory.async_load()


@callback
def async_get_automation_memory(hass: HomeAssistant) -> ElectricityPricesAutomationMemory:
    """Return what the automations remember."""
    return hass.data[_KEY]


async def async_forget_automation_memory(hass: HomeAssistant) -> None:
    """Remove what the automations remember, together with the last config entry."""
    memory = hass.data.get(_KEY)
    if isinstance(memory, ElectricityPricesAutomationMemory):
        await memory.async_remove()
