"""
Moving the homes of the old integration here, and taking that back.

The entry of the account says in its data which old entries it takes over (`CONF_TAKEOVER`), and its setup does it once
there are prices for them here, right before their entities are created. Until then nothing has changed, and the old
integration keeps running. Then its entries are unloaded, and in one go, without giving anything else a turn, the
registry entries of the entities move, then the devices, the entry notes that they did, and the old entries are disabled.

Home Assistant saves the config entries after one second and each registry after ten or more. A restart in between can
bring back an older state of any of them, which is why the entry keeps the note until a start that finds everything
in its place: as long as it is there, every start first moves what is still with an old entry, even one that is deleted.
"""

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, NoReturn

from custom_components.electricity_prices.api import ElectricityPricesTibberProvider
from custom_components.electricity_prices.const import (
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_NAME,
    CONF_HOME,
    CONF_PROVIDER,
    CONF_TAKEOVER,
    DOMAIN,
    LOGGER,
)
from custom_components.electricity_prices.time_travel import entry_log, iter_time_travel_subentries
from custom_components.electricity_prices.utils.home_config import home_config_of_view, iter_home_configs
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState, ConfigSubentryDataWithId
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.entity import entity_sources
from homeassistant.util.hass_dict import HassKey

from .identifiers import OLD_DOMAIN
from .old_entries import translate_home
from .registry import ElectricityPricesMovedEntries, find_pending, give_back, move_here

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesHome
    from homeassistant.config_entries import ConfigEntry, ConfigSubentry
    from homeassistant.const import Platform
    from homeassistant.core import HomeAssistant

    from .old_entries import ElectricityPricesOldAccount


# The entries whose takeover went on after a restart, which may have come before their notice was saved, too
_RESUMED: HassKey[set[str]] = HassKey(f"{DOMAIN}_resumed_takeovers")

type _Takeover = dict[str, dict[str, str]]


class ElectricityPricesTakeoverPhase(StrEnum):
    """How far the takeover of an old entry is."""

    PENDING = "pending"
    """Everything is still with the old entry."""
    MOVED = "moved"
    """The home is here and the old entry disabled, but a restart may bring back what was saved before."""


@dataclass(frozen=True, slots=True)
class _OldHome:
    """What the note remembers of an old entry."""

    entry_id: str
    unique_id: str


def takeover_entry(
    account: ElectricityPricesOldAccount, *, token: str, homes: Mapping[str, ElectricityPricesHome] | None = None
) -> tuple[dict[str, Any], list[ConfigSubentryDataWithId]]:
    """
    Return the data and the subentries of a new entry that takes over an account.

    Args:
        account: The account, with nothing in the way.
        token: The access token to use for all its homes.
        homes: Its homes by their ID, as the price source describes them now, where that is known.

    """
    data = {
        CONF_PROVIDER: ElectricityPricesTibberProvider.key,
        CONF_ACCESS_TOKEN: token,
        CONF_ACCOUNT_ID: account.account_id,
        CONF_ACCOUNT_NAME: account.name,
        CONF_TAKEOVER: _pending(account),
    }
    subentries = [
        ConfigSubentryDataWithId(
            data=subentry.data,
            subentry_id=subentry.subentry_id,
            subentry_type=subentry.subentry_type,
            title=subentry.title,
            unique_id=subentry.unique_id,
        )
        for subentry in _new_subentries(account, homes)
    ]
    return data, subentries


async def async_take_over_into(
    hass: HomeAssistant,
    entry: ConfigEntry,
    account: ElectricityPricesOldAccount,
    homes: Mapping[str, ElectricityPricesHome] | None = None,
) -> None:
    """
    Take over the homes of an account into its entry, which has other homes already.

    Raises:
        HomeAssistantError: If the entry could not be unloaded, in which case nothing changed

    """
    if not await hass.config_entries.async_unload(entry.entry_id):
        msg = f"An entry could not be unloaded: {entry.state.value}"
        raise HomeAssistantError(msg)
    added: list[str] = []
    try:
        for subentry in _new_subentries(account, homes):
            hass.config_entries.async_add_subentry(entry, subentry)
            added.append(subentry.subentry_id)
        _note(hass, entry, _takeover(entry) | _pending(account))
    except Exception:
        for subentry_id in added:
            hass.config_entries.async_remove_subentry(entry, subentry_id)
        raise
    finally:
        await hass.config_entries.async_setup(entry.entry_id)


def _pending(account: ElectricityPricesOldAccount) -> _Takeover:
    return {
        home.entry.entry_id: {
            "phase": ElectricityPricesTakeoverPhase.PENDING.value,
            "unique_id": str(home.entry.unique_id),
        }
        for home in account.homes
    }


def _new_subentries(
    account: ElectricityPricesOldAccount, homes: Mapping[str, ElectricityPricesHome] | None
) -> list[ConfigSubentry]:
    """Return the subentries of all homes of an account, which keep the names of their devices."""
    return [
        subentry
        for home in account.homes
        for subentry in translate_home(home.entry, title=home.name, home=(homes or {}).get(home.entry.data["home_id"]))
    ]


def _takeover(entry: ConfigEntry) -> _Takeover:
    """Return the phase and the unique ID of each old entry that this entry takes over, by its ID."""
    return dict(entry.data.get(CONF_TAKEOVER) or {})


@callback
def _note(hass: HomeAssistant, entry: ConfigEntry, takeover: _Takeover) -> None:
    """Store how far the takeover is; without anything left, no trace of it stays."""
    data = {key: value for key, value in entry.data.items() if key != CONF_TAKEOVER}
    if takeover:
        data[CONF_TAKEOVER] = dict(takeover)
    hass.config_entries.async_update_entry(entry, data=data)


def _old_entries(hass: HomeAssistant, entry: ConfigEntry, phase: ElectricityPricesTakeoverPhase) -> list[ConfigEntry]:
    """Return the old entries in a phase that still exist, and whose home does here."""
    return [
        old
        for old_id, noted in _takeover(entry).items()
        if noted["phase"] == phase
        and old_id in entry.subentries
        and (old := hass.config_entries.async_get_entry(old_id))
        and old.domain == OLD_DOMAIN
    ]


def _moved_homes(hass: HomeAssistant, entry: ConfigEntry) -> list[_OldHome]:
    """
    Return the old homes that moved, whose registry entries belong here wherever they are.

    An old entry that the user enabled again keeps what it has. One that the user deleted counts, because the registries
    may have been saved before the move and still name it.
    """
    return [
        _OldHome(old_id, noted["unique_id"])
        for old_id, noted in _takeover(entry).items()
        if noted["phase"] == ElectricityPricesTakeoverPhase.MOVED
        and old_id in entry.subentries
        and ((old := hass.config_entries.async_get_entry(old_id)) is None or old.disabled_by is not None)
    ]


@callback
def resume_takeovers(hass: HomeAssistant) -> None:
    """
    Drop the note of what was taken over and is in its place, and finish what a restart brought back.

    Call it when Home Assistant starts, before the entries are set up and before it clears away what belongs to no entry
    any more. What is in the registries then was saved, so the note stays until a start that finds nothing to do.
    """
    for entry in hass.config_entries.async_entries(DOMAIN):
        unfinished = {old.entry_id for old in _moved_homes(hass, entry) if _is_to_be_finished(hass, entry, old)}
        takeover = {
            old_id: noted
            for old_id, noted in _takeover(entry).items()
            if noted["phase"] == ElectricityPricesTakeoverPhase.PENDING or old_id in unfinished
        }
        if takeover != _takeover(entry):
            finished = [old for old in _moved_homes(hass, entry) if old.entry_id not in takeover]
            _offer_to_delete(hass, entry, [old.entry_id for old in finished])
            _note(hass, entry, takeover)
        if unfinished:
            hass.data.setdefault(_RESUMED, set()).add(entry.entry_id)
            _finish(hass, entry)


def _offer_to_delete(hass: HomeAssistant, entry: ConfigEntry, old_ids: Iterable[str]) -> None:
    """Offer to delete the old entries whose homes are here for good (see repairs.py)."""
    left = [old for old_id in old_ids if (old := hass.config_entries.async_get_entry(old_id))]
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
        translation_key="takeover_old_entries",
        translation_placeholders={"homes": ", ".join(old.title for old in left)},
        data={"old_entries": ",".join(old.entry_id for old in left)},
    )


async def async_delete_old_entries(hass: HomeAssistant, old_ids: Iterable[str]) -> None:
    """Delete old entries that are still switched off; one that the user enabled again is in use."""
    for old_id in old_ids:
        old = hass.config_entries.async_get_entry(old_id)
        if old is not None and old.domain == OLD_DOMAIN and old.disabled_by is not None:
            await hass.config_entries.async_remove(old_id)


def _is_to_be_finished(hass: HomeAssistant, entry: ConfigEntry, old: _OldHome) -> bool:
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
        move_here(hass, entry, [find_pending(hass, entry, old) for old in _moved_homes(hass, entry)], moved)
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
    if not (takeover := _takeover(entry)):
        return
    pending = _old_entries(hass, entry, ElectricityPricesTakeoverPhase.PENDING)
    left = {old.entry_id for old in pending}
    # Without the old entry, or without the home here, there is nothing to take over
    kept = {
        old_id: noted
        for old_id, noted in takeover.items()
        if noted["phase"] != ElectricityPricesTakeoverPhase.PENDING or old_id in left
    }
    if kept != takeover:
        _note(hass, entry, kept)
    for old in pending:
        _follow(hass, entry, old)
    if err := _finish(hass, entry):
        raise _failure(entry) from err


def _failure(entry: ConfigEntry) -> ConfigEntryError:
    return ConfigEntryError(
        translation_domain=DOMAIN,
        translation_key="takeover_failed",
        translation_placeholders={"title": entry.title},
    )


@callback
def _follow(hass: HomeAssistant, entry: ConfigEntry, old: ConfigEntry) -> bool:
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
    for view_id in _views_of(entry, home.subentry_id) - {view.subentry_id for view in views}:
        changed |= hass.config_entries.async_remove_subentry(entry, view_id)
    return changed


def _views_of(entry: ConfigEntry, home_subentry_id: str) -> set[str]:
    """Return the time-travel views of a home."""
    return {
        view.subentry_id
        for view in iter_time_travel_subentries(entry)
        if (home := home_config_of_view(entry, view)) and home.subentry_id == home_subentry_id
    }


def _remove_homes(hass: HomeAssistant, entry: ConfigEntry, old_ids: Iterable[str]) -> bool:
    """
    Remove homes that did not move from the account again, and return whether that was possible.

    Home Assistant removes the registry entries of a subentry with it, so one that still has any stays.
    """
    homes = [old_id for old_id in old_ids if old_id in entry.subentries]
    subentries = {view for home in homes for view in _views_of(entry, home)} | set(homes)
    registered = [
        *er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id),
        *dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id),
    ]
    if any(item.config_subentry_id in subentries for item in registered):
        return False
    for subentry_id in subentries:
        hass.config_entries.async_remove_subentry(entry, subentry_id)
    _note(hass, entry, {old_id: noted for old_id, noted in _takeover(entry).items() if old_id not in homes})
    return True


def has_taken_over(entry: ConfigEntry, account: ElectricityPricesOldAccount) -> bool:
    """Return whether every home of an account moved to its entry, and the entry works."""
    takeover = _takeover(entry)
    return entry.state is ConfigEntryState.LOADED and all(
        takeover.get(home.entry.entry_id, {}).get("phase") == ElectricityPricesTakeoverPhase.MOVED
        for home in account.homes
    )


async def async_abandon_takeover(hass: HomeAssistant, entry: ConfigEntry, account: ElectricityPricesOldAccount) -> bool:
    """
    Remove what was to be taken over and did not move, so that the user can start again from the beginning.

    Returns:
        Whether everything is with the old integration. If not, the next start goes on with the takeover.

    """
    takeover = _takeover(entry)
    old_ids = [home.entry.entry_id for home in account.homes]
    if any(
        takeover.get(old_id, {}).get("phase") == ElectricityPricesTakeoverPhase.MOVED for old_id in old_ids
    ) or not _remove_homes(hass, entry, old_ids):
        return False
    if not entry.subentries:
        await hass.config_entries.async_remove(entry.entry_id)
    elif entry.state is not ConfigEntryState.LOADED:
        hass.config_entries.async_schedule_reload(entry.entry_id)
    return True


class ElectricityPricesTakeover:
    """The takeover of the pending old entries of an account, as part of the setup of its entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Remember what is taken over; nothing happens yet."""
        self._hass = hass
        self._entry = entry
        self._moved = ElectricityPricesMovedEntries()
        self._old = _old_entries(hass, entry, ElectricityPricesTakeoverPhase.PENDING)
        self._disabled: list[ConfigEntry] = []
        self._has_moved = False

    @property
    def has_moved(self) -> bool:
        """Return whether this setup moved the homes, so that it has to give them back if it fails."""
        return self._has_moved

    @property
    def needs_conclusion(self) -> bool:
        """Return whether the homes have just arrived, in this setup or before a restart that interrupted it."""
        return self._has_moved or self._entry.entry_id in self._hass.data.get(_RESUMED, ())

    def conclude(self) -> None:
        """Note that nothing is left to do."""
        self._hass.data.get(_RESUMED, set()).discard(self._entry.entry_id)

    async def async_run(self) -> None:
        """
        Move the homes here and disable their old entries.

        Raises:
            ConfigEntryNotReady: If the user changed the old entries since the setup began, so it has to start over
            ConfigEntryError: If a step failed, in which case everything is as it was before

        """
        if not self._old:
            return
        log = entry_log(self._entry, LOGGER)
        try:
            await self._async_load_old_integration()
            for old in self._old:
                await self._async_unload(old)
            changed = [_follow(self._hass, self._entry, old) for old in self._old]
            if not any(changed):
                await self._async_move()
        except Exception as err:
            log.exception("Taking over the homes failed, they stay where they were")
            await self.async_take_back(err)
        if any(changed):
            await self._async_start_old_entries()
            raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="takeover_changed")
        log.info("Took over %d home(s) of the old integration", len(self._old))

    async def _async_load_old_integration(self) -> None:
        """
        Have the old integration loaded before any of its entries is disabled.

        Disabling the first one would load it otherwise, and it would set up the others, whose homes are here by then.
        """
        enabled = [old for old in self._old if old.disabled_by is None]
        if enabled and OLD_DOMAIN not in self._hass.config.components:
            await self._hass.config_entries.async_reload(enabled[0].entry_id)

    async def _async_unload(self, old: ConfigEntry) -> None:
        """Unload an old entry, which Home Assistant may be setting up at this moment."""
        async with old.setup_lock:
            pass
        if not await self._hass.config_entries.async_unload(old.entry_id):
            msg = f"An old entry could not be unloaded: {old.state.value}"
            raise HomeAssistantError(msg)

    async def _async_move(self) -> None:
        """Move everything and disable the old entries, up to the first `await` without a turn for anything else."""
        hass, entry = self._hass, self._entry
        self._has_moved = True
        move_here(hass, entry, [find_pending(hass, entry, old) for old in self._old], self._moved)
        self._note_phase(ElectricityPricesTakeoverPhase.MOVED)
        self._disabled = [old for old in self._old if old.disabled_by is None]
        # Eager tasks run until they wait, by when each entry is marked as disabled
        results = await asyncio.gather(
            *(
                hass.async_create_task(
                    hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER), eager_start=True
                )
                for old in self._disabled
            ),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, Exception):
                raise result

    def _note_phase(self, phase: ElectricityPricesTakeoverPhase) -> None:
        noted = {old.entry_id: {"phase": phase.value, "unique_id": str(old.unique_id)} for old in self._old}
        _note(self._hass, self._entry, _takeover(self._entry) | noted)

    async def async_take_back(self, err: Exception, platforms: Iterable[Platform] = ()) -> NoReturn:
        """
        Give everything back to the old entries and set them up again.

        In an account with other homes, those that were to be taken over are removed again, so that it works.

        Args:
            err: Why.
            platforms: What the entry has set up already, whose entities must not be in use.

        Raises:
            ConfigEntryNotReady: In an account with other homes, to set it up without those of the old integration
            ConfigEntryError: Otherwise

        """
        hass, entry = self._hass, self._entry
        await hass.config_entries.async_unload_platforms(entry, platforms)
        in_use = entity_sources(hass)
        if any(entity.entity_id in in_use for entity in self._moved.entities):
            # They cannot move while they are loaded. The takeover stands, and the next setup goes on from here.
            raise _failure(entry) from err
        give_back(hass, entry, self._moved)
        self._moved = ElectricityPricesMovedEntries()
        self._has_moved = False
        self._note_phase(ElectricityPricesTakeoverPhase.PENDING)
        await self._async_start_old_entries()

        if {home.subentry_id for home in iter_home_configs(entry)} - _takeover(entry).keys() and _remove_homes(
            hass, entry, [old.entry_id for old in self._old]
        ):
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN,
                translation_key="takeover_failed",
                translation_placeholders={"title": entry.title},
            ) from err
        raise _failure(entry) from err

    async def _async_start_old_entries(self) -> None:
        """Set up the old entries again that were not disabled before."""
        log = entry_log(self._entry, LOGGER)
        entries = self._hass.config_entries
        for old in self._old:
            try:
                if old in self._disabled:
                    await entries.async_set_disabled_by(old.entry_id, None)
                elif old.disabled_by is None and old.state is ConfigEntryState.NOT_LOADED:
                    await entries.async_setup(old.entry_id)
            except Exception:
                log.exception("An old entry could not be set up again")
        self._disabled = []
