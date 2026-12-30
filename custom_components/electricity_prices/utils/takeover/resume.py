"""Bringing the entry of an account in line with the old entries it takes over, at the start and before each setup."""

from collections.abc import Iterable
from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import CONF_HOME, DOMAIN, LOGGER
from custom_components.electricity_prices.time_travel import entry_log, iter_time_travel_subentries
from custom_components.electricity_prices.utils.home_config import home_config_of_view
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryError, HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from .identifiers import OLD_DOMAIN
from .note import (
    ElectricityPricesMovedHome,
    ElectricityPricesTakeoverPhase,
    close_conclusion,
    has_notice,
    moved_homes,
    old_entries_in,
    read_note,
    write_note,
)
from .old_entries import find_old_accounts, translate_home
from .registry import ElectricityPricesMovedEntries, find_pending, give_back, move_here

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


@callback
def resume_takeovers(hass: HomeAssistant) -> None:
    """
    Drop the note of what was taken over and is in its place, and finish what a restart brought back.

    Call it when Home Assistant starts, before the entries are set up and before it clears away what belongs to no entry
    any more. What is in the registries then was saved, so the note stays until a start that finds nothing to do.
    """
    for entry in hass.config_entries.async_entries(DOMAIN):
        if has_notice(hass, entry):
            close_conclusion(hass, entry)
        unfinished = {old.entry_id for old in moved_homes(hass, entry) if _is_to_be_finished(hass, entry, old)}
        takeover = {
            old_id: noted
            for old_id, noted in read_note(entry).items()
            if noted["phase"] == ElectricityPricesTakeoverPhase.PENDING or old_id in unfinished
        }
        if takeover != read_note(entry):
            finished = [old for old in moved_homes(hass, entry) if old.entry_id not in takeover]
            _offer_to_delete(hass, entry, [old.entry_id for old in finished])
            write_note(hass, entry, takeover)
        if unfinished:
            _finish(hass, entry)


def _offer_to_delete(hass: HomeAssistant, entry: ConfigEntry, old_ids: Iterable[str]) -> None:
    """
    Offer to delete the old entries whose homes are here for good (see repairs.py).

    The old integration itself may only go once it has no home left that is not here.
    """
    offered = ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_old_entries_{entry.entry_id}")
    earlier = str((offered.data or {}).get("old_entries", "")).split(",") if offered else []
    ids = dict.fromkeys([*earlier, *old_ids])
    left = [old for old_id in ids if (old := hass.config_entries.async_get_entry(old_id))]
    if not left:
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"takeover_old_entries_{entry.entry_id}",
        config_entry_id=entry.entry_id,
        is_fixable=True,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="takeover_old_entries_in_use" if find_old_accounts(hass) else "takeover_old_entries",
        translation_placeholders={"homes": ", ".join(old.title for old in left)},
        data={"old_entries": ",".join(old.entry_id for old in left)},
    )


@callback
def settle_replaced_takeover(hass: HomeAssistant, entry: ConfigEntry, old_ids: Iterable[str]) -> None:
    """
    Conclude the takeover of old entries whose home leaves the entry before a start could.

    It moved to another account or was replaced, so there is nothing left to bring back. The offer to delete the old
    entries comes now.
    """
    takeover = read_note(entry)
    moved = [
        old_id for old_id in old_ids if takeover.get(old_id, {}).get("phase") == ElectricityPricesTakeoverPhase.MOVED
    ]
    if not moved:
        return
    _offer_to_delete(hass, entry, moved)
    write_note(hass, entry, {old_id: noted for old_id, noted in takeover.items() if old_id not in moved})


async def async_delete_old_entries(hass: HomeAssistant, old_ids: Iterable[str]) -> None:
    """Delete old entries that are still switched off; one that the user enabled again is in use."""
    for old_id in old_ids:
        old = hass.config_entries.async_get_entry(old_id)
        if old is not None and old.domain == OLD_DOMAIN and old.disabled_by is not None:
            await hass.config_entries.async_remove(old_id)


def _is_to_be_finished(hass: HomeAssistant, entry: ConfigEntry, old: ElectricityPricesMovedHome) -> bool:
    """Return whether something of a home that moved is not here."""
    try:
        move = find_pending(hass, entry, old)
    except HomeAssistantError:
        return True
    return bool(move.entities or move.devices)


@callback
def _finish(hass: HomeAssistant, entry: ConfigEntry) -> Exception | None:
    """Move what is not here of the homes that moved, and return why that was not possible."""
    log = entry_log(entry, LOGGER)
    moved = ElectricityPricesMovedEntries()
    try:
        move_here(hass, entry, [find_pending(hass, entry, old) for old in moved_homes(hass, entry)], moved)
    except Exception as err:
        log.exception("Could not finish taking over the homes of the old integration")
        give_back(hass, entry, moved)
        return err
    return None


@callback
def prepare_takeover(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """
    Bring the entry in line with the old ones before its homes are set up.

    As long as nothing moved, the old integration is in use, so its settings and views count. After that, what a restart
    brought back moves again, before entities could be created a second time.

    Raises:
        ConfigEntryError: If something cannot be moved

    """
    if not (takeover := read_note(entry)):
        return
    pending = old_entries_in(hass, entry, ElectricityPricesTakeoverPhase.PENDING)
    left = {old.entry_id for old in pending}
    # Without the old entry, or without the home here, there is nothing to take over
    kept = {
        old_id: noted
        for old_id, noted in takeover.items()
        if noted["phase"] != ElectricityPricesTakeoverPhase.PENDING or old_id in left
    }
    if kept != takeover:
        write_note(hass, entry, kept)
    for old in pending:
        follow_old_entry(hass, entry, old)
    if err := _finish(hass, entry):
        raise takeover_failure(entry) from err


def takeover_failure(entry: ConfigEntry) -> ConfigEntryError:
    """Return the error that ends the setup of an entry whose homes could not be taken over."""
    return ConfigEntryError(
        translation_domain=DOMAIN,
        translation_key="takeover_failed",
        translation_placeholders={"title": entry.title},
    )


@callback
def follow_old_entry(hass: HomeAssistant, entry: ConfigEntry, old: ConfigEntry) -> bool:
    """Take the settings and views of an old entry over again and return whether they changed."""
    if (home := entry.subentries.get(old.entry_id)) is None:
        return False
    wanted, *views = translate_home(old)
    changed = hass.config_entries.async_update_subentry(
        entry, home, data={**wanted.data, CONF_HOME: home.data[CONF_HOME]}
    )
    for view in views:
        if (current := entry.subentries.get(view.subentry_id)) is None:
            changed |= hass.config_entries.async_add_subentry(entry, view)
        else:
            changed |= hass.config_entries.async_update_subentry(
                entry, current, data=view.data, title=view.title, unique_id=view.unique_id
            )
    for view_id in views_of_home(entry, home.subentry_id) - {view.subentry_id for view in views}:
        changed |= hass.config_entries.async_remove_subentry(entry, view_id)
    return changed


def views_of_home(entry: ConfigEntry, home_subentry_id: str) -> set[str]:
    """Return the time-travel views of a home."""
    return {
        view.subentry_id
        for view in iter_time_travel_subentries(entry)
        if (home := home_config_of_view(entry, view)) and home.subentry_id == home_subentry_id
    }
