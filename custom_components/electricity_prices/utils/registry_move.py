"""
Moving the devices and registry entries of a home from one account's entry to another.

Used by the change of the price source (config_flow_handler/source_change.py), and at the next start to finish one that a
restart interrupted.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import (
    CONF_CREATED_FOR_MOVE,
    CONF_REPLACED,
    CONF_REPLACING,
    DOMAIN,
    LOGGER,
    SUBENTRY_TYPE_HOME,
)
from custom_components.electricity_prices.time_travel import entry_log, iter_time_travel_subentries
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .home_config import ElectricityPricesHomeConfig, home_config_of_view

if TYPE_CHECKING:
    from collections.abc import Callable
    import logging

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


@dataclass(slots=True)
class ElectricityPricesUndoSteps:
    """How to take back what a change has done so far."""

    subentries: list[Callable[[], Any]] = field(default_factory=list)
    entities: list[Callable[[], Any]] = field(default_factory=list)
    devices: list[Callable[[], Any]] = field(default_factory=list)


@callback
def move_registry_entries(
    hass: HomeAssistant,
    source: ConfigEntry,
    target: ConfigEntry,
    subentry_ids: set[str],
    prefixes: tuple[str, str],
) -> ElectricityPricesUndoSteps:
    """
    Move the registry entries of the subentries to those of the same IDs in the target entry.

    The entities go first: Home Assistant removes the entities a device leaves behind in the entry it moves from. For the
    same reason the entities go back first when a change is taken back.

    Args:
        hass: Home Assistant.
        source: The entry they are in.
        target: The entry they move to, which has the subentries.
        subentry_ids: The subentries of a home and of its time-travel views.
        prefixes: What the unique IDs of the home start with in the source and in the target.

    Returns:
        The steps that move everything back.

    """
    undo = ElectricityPricesUndoSteps()
    try:
        _move(hass, source, target, subentry_ids, prefixes, undo)
    except Exception:
        log = entry_log(source, LOGGER)
        take_back(undo, log)
        raise
    return undo


@callback
def take_back(undo: ElectricityPricesUndoSteps, log: logging.LoggerAdapter) -> None:
    """Move the entities back and then the devices, unless an entity stays: moving its device would remove it."""
    complete = True
    for step in undo.entities:
        try:
            step()
        except Exception:
            log.exception("A step of taking the move back failed")
            complete = False
    for step in undo.devices if complete else ():
        try:
            step()
        except Exception:
            log.exception("A step of taking the move back failed")


def _move(
    hass: HomeAssistant,
    source: ConfigEntry,
    target: ConfigEntry,
    subentry_ids: set[str],
    prefixes: tuple[str, str],
    undo: ElectricityPricesUndoSteps,
) -> None:
    """Move the entities and then the devices, noting how to take each step back."""
    old_prefix, new_prefix = prefixes
    entity_registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(entity_registry, source.entry_id):
        if entity.config_subentry_id not in subentry_ids:
            continue
        unique_id = new_prefix + entity.unique_id.removeprefix(old_prefix)
        entity_registry.async_update_entity(
            entity.entity_id,
            config_entry_id=target.entry_id,
            config_subentry_id=entity.config_subentry_id,
            new_unique_id=unique_id,
        )
        undo.entities.append(
            partial(
                entity_registry.async_update_entity,
                entity.entity_id,
                config_entry_id=source.entry_id,
                config_subentry_id=entity.config_subentry_id,
                new_unique_id=entity.unique_id,
            )
        )

    device_registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(device_registry, source.entry_id):
        if device.config_subentry_id not in subentry_ids:
            continue
        identifiers = {
            (domain, new_prefix + value.removeprefix(old_prefix) if domain == DOMAIN else value)
            for domain, value in device.identifiers
        }
        device_registry.async_update_device(
            device.id,
            new_config_entry_id=target.entry_id,
            new_config_subentry_id=device.config_subentry_id,
            new_identifiers=identifiers,
        )
        undo.devices.append(
            partial(
                device_registry.async_update_device,
                device.id,
                new_config_entry_id=source.entry_id,
                new_config_subentry_id=device.config_subentry_id,
                new_identifiers=device.identifiers,
            )
        )


@callback
def finish_interrupted_moves(hass: HomeAssistant) -> None:
    """
    Bring every home together in one entry, when a restart or power loss interrupted a move.

    Home Assistant saves the config entries and the registries at different times, so after a move, or after one was taken
    back, either may be the newer. A home keeps the ID of its subentry when it moves, which shows what belongs together:
    registry entries in an entry that lacks their subentry, and a home that is in two entries. Call before the entries are
    set up.

    A home that was about to replace another one has not been confirmed to work at its new source while it says so, so it
    goes back, and the other one stays. Once it says that it has replaced one, what is left of that one is removed.
    """
    holders: dict[str, list[ConfigEntry]] = {}
    for entry in hass.config_entries.async_entries(DOMAIN):
        for subentry in entry.subentries.values():
            if subentry.subentry_type == SUBENTRY_TYPE_HOME:
                holders.setdefault(subentry.subentry_id, []).append(entry)

    for subentry_id, entries in holders.items():
        confirmed = [entry for entry in entries if CONF_REPLACING not in entry.subentries[subentry_id].data]
        keeper = min(confirmed or entries, key=partial(_first_registered, hass, subentry_id))
        _gather(hass, keeper, subentry_id)
        for other in entries:
            if other is not keeper:
                _remove_copy(hass, other, subentry_id)

    _finish_abandoned(hass)
    _finish_replacements(hass)
    _finish_new_entries(hass)


def _finish_abandoned(hass: HomeAssistant) -> None:
    """
    Settle a home that still says it is replacing one although no other account has it any more.

    The config entries lose that note in the same step as the old subentry, so the old home, or its account, was removed
    while it moved. The home at the target stays, and what came along goes; without one, what moved is all there is.
    """
    for entry in hass.config_entries.async_entries(DOMAIN):
        for subentry_id, subentry in list(entry.subentries.items()):
            if (replaced := subentry.data.get(CONF_REPLACING)) is None:
                continue
            if replaced in entry.subentries:
                _remove_copy(hass, entry, subentry_id)
            else:
                data = {name: value for name, value in subentry.data.items() if name != CONF_REPLACING}
                hass.config_entries.async_update_subentry(entry, subentry, data=data)


def _finish_replacements(hass: HomeAssistant) -> None:
    """Remove what a home that gave way left in the registries, which are saved later than the config entries."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        for subentry in list(entry.subentries.values()):
            if (replaced := subentry.data.get(CONF_REPLACED)) is None:
                continue
            if replaced not in entry.subentries:
                # Its views are gone from the entry too, so their IDs are no longer known: every orphan goes
                _remove_orphans(hass, entry)
            data = {name: value for name, value in subentry.data.items() if name != CONF_REPLACED}
            hass.config_entries.async_update_subentry(entry, subentry, data=data)


def _finish_new_entries(hass: HomeAssistant) -> None:
    """Remove an entry that was created for a home which did not arrive, and keep the one where it did."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if CONF_CREATED_FOR_MOVE not in entry.data:
            continue
        if any(subentry.subentry_type == SUBENTRY_TYPE_HOME for subentry in entry.subentries.values()):
            data = {name: value for name, value in entry.data.items() if name != CONF_CREATED_FOR_MOVE}
            hass.config_entries.async_update_entry(entry, data=data)
        else:
            entry_log(entry, LOGGER).info("Removing the entry of an account that no home arrived at")
            # Not awaited: this runs during the setup of the integration, which removing an entry waits for
            hass.async_create_task(hass.config_entries.async_remove(entry.entry_id))


def _remove_orphans(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the registry entries of an entry whose subentry it no longer has."""
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    gone = {
        item.config_subentry_id
        for item in (
            *er.async_entries_for_config_entry(entity_registry, entry.entry_id),
            *dr.async_entries_for_config_entry(device_registry, entry.entry_id),
        )
        if item.config_subentry_id and item.config_subentry_id not in entry.subentries
    }
    for subentry_id in gone:
        entity_registry.async_clear_config_subentry(entry.entry_id, subentry_id)
        device_registry.async_clear_config_subentry(entry.entry_id, subentry_id)


def _first_registered(hass: HomeAssistant, subentry_id: str, entry: ConfigEntry) -> tuple[datetime, datetime]:
    """
    Return when the oldest entity and the oldest device of a home in an entry were registered.

    What moved keeps its age, so the older of two copies is the one the user knows.
    """
    never = datetime.max.replace(tzinfo=UTC)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return (
        min((item.created_at for item in entities if item.config_subentry_id == subentry_id), default=never),
        min((item.created_at for item in devices if item.config_subentry_id == subentry_id), default=never),
    )


def _gather(hass: HomeAssistant, keeper: ConfigEntry, subentry_id: str) -> None:
    """
    Move the registry entries of a home and its views that are in other entries to the keeper.

    Where the keeper has the same entity or device already, the older of the two stays.
    """
    views = {
        view.subentry_id
        for view in iter_time_travel_subentries(keeper)
        if (home := home_config_of_view(keeper, view)) and home.subentry_id == subentry_id
    }
    ids = {subentry_id} | views
    prefix = ElectricityPricesHomeConfig(keeper, keeper.subentries[subentry_id]).unique_id
    others = [entry for entry in hass.config_entries.async_entries(DOMAIN) if entry is not keeper]
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)

    def stray_entities() -> list[er.RegistryEntry]:
        return [
            entity
            for entry in others
            for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id)
            if entity.config_subentry_id in ids
        ]

    def stray_devices() -> list[dr.DeviceEntry]:
        return [
            device
            for entry in others
            for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
            if device.config_subentry_id in ids
        ]

    if not (stray_entities() or stray_devices()):
        return
    LOGGER.info("Finishing an interrupted change of the price source of a home")

    # The entities first: Home Assistant removes those a device leaves behind in the entry it moves from
    for entity in stray_entities():
        view = f"_{entity.config_subentry_id}" if entity.config_subentry_id in views else ""
        # The key of every entity of the integration is its translation key
        unique_id = f"{prefix}{view}_{entity.translation_key}"
        if existing_id := entity_registry.async_get_entity_id(entity.domain, DOMAIN, unique_id):
            if existing_id != entity.entity_id:
                existing = entity_registry.entities[existing_id]
                if existing.created_at <= entity.created_at:
                    entity_registry.async_remove(entity.entity_id)
                    continue
                entity_registry.async_remove(existing_id)
        entity_registry.async_update_entity(
            entity.entity_id,
            config_entry_id=keeper.entry_id,
            config_subentry_id=entity.config_subentry_id,
            new_unique_id=unique_id,
        )

    for device in stray_devices():
        view = f"_{device.config_subentry_id}" if device.config_subentry_id in views else ""
        identifier = (DOMAIN, f"{prefix}{view}")
        if existing := device_registry.async_get_device_by_identifier(identifier, keeper.entry_id):
            older, newer = sorted((device, existing), key=lambda item: item.created_at)
            # Removing a device removes the entities of its entry that are still on it
            for entity in er.async_entries_for_device(entity_registry, newer.id, include_disabled_entities=True):
                entity_registry.async_update_entity(entity.entity_id, device_id=older.id)
            device_registry.async_remove_device(newer.id)
            if newer is device:
                continue
        device_registry.async_update_device(
            device.id,
            new_config_entry_id=keeper.entry_id,
            new_config_subentry_id=device.config_subentry_id,
            new_identifiers={identifier},
        )


def _remove_copy(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> None:
    """Remove the copy of a home and of its views from an entry that is not the one to keep it."""
    entry_log(entry, LOGGER).info("Removing the copy of a home that an interrupted change left behind")
    views = [
        view.subentry_id
        for view in iter_time_travel_subentries(entry)
        if (home := home_config_of_view(entry, view)) and home.subentry_id == subentry_id
    ]
    for copy in (*views, subentry_id):
        hass.config_entries.async_remove_subentry(entry, copy)
