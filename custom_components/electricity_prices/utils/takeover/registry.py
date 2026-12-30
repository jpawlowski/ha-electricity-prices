"""Moving the devices and registry entries of an old entry here, and giving them back."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import DOMAIN, LOGGER
from custom_components.electricity_prices.time_travel import entry_log
from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .identifiers import OLD_DOMAIN, ElectricityPricesOldIds, new_identifiers, new_unique_ids

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


@dataclass(slots=True)
class ElectricityPricesPendingEntries:
    """The registry entries of one old entry that are not here yet."""

    old: ElectricityPricesOldIds
    entities: list[tuple[er.RegistryEntry, str]] = field(default_factory=list)
    devices: list[tuple[dr.DeviceEntry, set[tuple[str, str]]]] = field(default_factory=list)


@dataclass(slots=True)
class ElectricityPricesMovedEntries:
    """Registry entries that moved, as they were before."""

    entities: list[er.RegistryEntry] = field(default_factory=list)
    devices: list[dr.DeviceEntry] = field(default_factory=list)


def find_pending(
    hass: HomeAssistant, entry: ConfigEntry, old: ElectricityPricesOldIds
) -> ElectricityPricesPendingEntries:
    """
    Return what of an old entry is not here yet, which the registries can still name when the entry itself is gone.

    What is here already and older stays, and so does its younger copy with the old entry: when only the registries were
    saved, the old integration creates everything a second time.

    Raises:
        HomeAssistantError: If something younger is in the way, which cannot be what the user knows

    """
    move = ElectricityPricesPendingEntries(old)
    if (subentry := entry.subentries.get(old.entry_id)) is None:
        return move
    entities, devices = er.async_get(hass), dr.async_get(hass)
    prefix = ElectricityPricesHomeConfig(entry, subentry).unique_id

    old_entities = er.async_entries_for_config_entry(entities, old.entry_id)
    unique_ids = new_unique_ids(old, prefix, old_entities)
    for entity in old_entities:
        existing_id = entities.async_get_entity_id(entity.domain, DOMAIN, unique_ids[entity.id])
        if not existing_id:
            move.entities.append((entity, unique_ids[entity.id]))
        elif entities.entities[existing_id].created_at > entity.created_at:
            msg = f"{existing_id} is in the way of {entity.entity_id}"
            raise HomeAssistantError(msg)

    for device in dr.async_entries_for_config_entry(devices, old.entry_id):
        identifiers = new_identifiers(old, prefix, device)
        existing = [
            found
            for identifier in identifiers
            if (found := devices.async_get_device_by_identifier(identifier, entry.entry_id))
        ]
        if not existing:
            move.devices.append((device, identifiers))
        elif any(found.created_at > device.created_at for found in existing):
            msg = f"Device {existing[0].id} is in the way of {device.id}"
            raise HomeAssistantError(msg)
    return move


@callback
def move_here(
    hass: HomeAssistant,
    entry: ConfigEntry,
    moves: Iterable[ElectricityPricesPendingEntries],
    moved: ElectricityPricesMovedEntries,
) -> None:
    """
    Move the registry entries of old entries here, noting each one that did.

    The entities go first: Home Assistant removes the entities a device leaves behind in the entry it moves from.
    """
    moves = list(moves)
    entities, devices = er.async_get(hass), dr.async_get(hass)

    def subentry_of(item: er.RegistryEntry | dr.DeviceEntry, old: ElectricityPricesOldIds) -> str:
        view = item.config_subentry_id
        return view if view and view in entry.subentries else old.entry_id

    for move in moves:
        for entity, unique_id in move.entities:
            entities.async_update_entity_platform(
                entity.entity_id,
                DOMAIN,
                new_config_entry_id=entry.entry_id,
                new_config_subentry_id=subentry_of(entity, move.old),
                new_unique_id=unique_id,
            )
            moved.entities.append(entity)
    for move in moves:
        for device, identifiers in move.devices:
            devices.async_update_device(
                device.id,
                new_config_entry_id=entry.entry_id,
                new_config_subentry_id=subentry_of(device, move.old),
                new_identifiers=identifiers,
            )
            moved.devices.append(device)


@callback
def give_back(hass: HomeAssistant, entry: ConfigEntry, moved: ElectricityPricesMovedEntries) -> None:
    """
    Return what moved to the old entries, as it was.

    One that fails does not keep the others from returning. A device stays with an entity that could not return, because
    Home Assistant would remove the entity when its device leaves.
    """
    log = entry_log(entry, LOGGER)
    entities, devices = er.async_get(hass), dr.async_get(hass)
    kept: set[str | None] = set()
    for entity in moved.entities:
        try:
            entities.async_update_entity_platform(
                entity.entity_id,
                OLD_DOMAIN,
                new_config_entry_id=entity.config_entry_id,
                new_config_subentry_id=entity.config_subentry_id,
                new_unique_id=entity.unique_id,
            )
        except Exception:
            log.exception("%s could not be given back", entity.entity_id)
            kept.add(entity.device_id)
    for device in moved.devices:
        if device.id in kept:
            continue
        try:
            devices.async_update_device(
                device.id,
                new_config_entry_id=device.config_entry_id,
                new_config_subentry_id=device.config_subentry_id,
                new_identifiers=device.identifiers,
            )
        except Exception:
            log.exception("Device %s could not be given back", device.id)
