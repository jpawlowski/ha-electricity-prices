"""
Moving the homes of the old integration here, and taking that back.

The entry of the account says in its data which old entries it takes over (`CONF_TAKEOVER`), and its setup does it once
there are prices for them here, right before their entities are created. Until then nothing has changed, and the old
integration keeps running. Then its entries are unloaded, and in one go, without giving anything else a turn, the
registry entries of the entities move, then the devices, the entry notes that they did, and the old entries are disabled.

Home Assistant saves the config entries after one second and each registry after ten or more. A restart in between can
bring back an older state of any of them, which is why the entry keeps the note until a start that finds everything
in its place: as long as it is there, every setup first moves what is still with a disabled old entry.
"""

import asyncio
from collections.abc import Iterable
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
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.entity import entity_sources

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


class ElectricityPricesTakeoverPhase(StrEnum):
    """How far the takeover of an old entry is."""

    PENDING = "pending"
    """Everything is still with the old entry."""
    MOVED = "moved"
    """The home is here and the old entry disabled, but a restart may bring back what was saved before."""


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


def _pending(account: ElectricityPricesOldAccount) -> dict[str, str]:
    return {home.entry.entry_id: ElectricityPricesTakeoverPhase.PENDING.value for home in account.homes}


def _new_subentries(
    account: ElectricityPricesOldAccount, homes: Mapping[str, ElectricityPricesHome] | None
) -> list[ConfigSubentry]:
    """Return the subentries of all homes of an account, which keep the names of their devices."""
    return [
        subentry
        for home in account.homes
        for subentry in translate_home(home.entry, title=home.name, home=(homes or {}).get(home.entry.data["home_id"]))
    ]


def _takeover(entry: ConfigEntry) -> dict[str, str]:
    """Return the phase of each old entry that this entry takes over."""
    return dict(entry.data.get(CONF_TAKEOVER) or {})


@callback
def _note(hass: HomeAssistant, entry: ConfigEntry, takeover: Mapping[str, str]) -> None:
    """Store how far the takeover is; without anything left, no trace of it stays."""
    data = {key: value for key, value in entry.data.items() if key != CONF_TAKEOVER}
    if takeover:
        data[CONF_TAKEOVER] = dict(takeover)
    hass.config_entries.async_update_entry(entry, data=data)


def _old_entries(hass: HomeAssistant, entry: ConfigEntry, phase: ElectricityPricesTakeoverPhase) -> list[ConfigEntry]:
    """Return the old entries in a phase that still exist, and whose home does here."""
    return [
        old
        for old_id, its_phase in _takeover(entry).items()
        if its_phase == phase
        and old_id in entry.subentries
        and (old := hass.config_entries.async_get_entry(old_id))
        and old.domain == OLD_DOMAIN
    ]


@callback
def forget_finished_takeovers(hass: HomeAssistant) -> None:
    """
    Drop the note of what was taken over and is in its place.

    Call it when Home Assistant starts, before the entries are set up: what is in the registries then was saved.
    """
    for entry in hass.config_entries.async_entries(DOMAIN):
        moved = {old.entry_id: old for old in _old_entries(hass, entry, ElectricityPricesTakeoverPhase.MOVED)}
        takeover = {
            old_id: phase
            for old_id, phase in _takeover(entry).items()
            if phase == ElectricityPricesTakeoverPhase.PENDING
            or ((old := moved.get(old_id)) and _is_to_be_finished(hass, entry, old))
        }
        if takeover != _takeover(entry):
            _note(hass, entry, takeover)


def _is_to_be_finished(hass: HomeAssistant, entry: ConfigEntry, old: ConfigEntry) -> bool:
    """Return whether a disabled old entry still has something of its home. One the user enabled keeps what it has."""
    if old.disabled_by is None:
        return False
    try:
        move = find_pending(hass, entry, old)
    except HomeAssistantError:
        return True
    return bool(move.entities or move.devices)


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
        old_id: phase
        for old_id, phase in takeover.items()
        if phase != ElectricityPricesTakeoverPhase.PENDING or old_id in left
    }
    if kept != takeover:
        _note(hass, entry, kept)
    for old in pending:
        _follow(hass, entry, old)

    moved = ElectricityPricesMovedEntries()
    try:
        moves = [
            find_pending(hass, entry, old)
            for old in _old_entries(hass, entry, ElectricityPricesTakeoverPhase.MOVED)
            if old.disabled_by is not None
        ]
        move_here(hass, entry, moves, moved)
    except Exception as err:
        entry_log(entry, LOGGER).exception("Could not finish taking over the homes of the old integration")
        give_back(hass, entry, moved)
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
        phases = {old.entry_id: phase.value for old in self._old}
        _note(self._hass, self._entry, _takeover(self._entry) | phases)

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

        if {home.subentry_id for home in iter_home_configs(entry)} - _takeover(entry).keys() and self._remove_homes():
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

    def _remove_homes(self) -> bool:
        """
        Remove the homes from the account again and return whether that was possible.

        Home Assistant removes the registry entries of a subentry with it, so one that still has any stays.
        """
        hass, entry = self._hass, self._entry
        homes = [old.entry_id for old in self._old if old.entry_id in entry.subentries]
        subentries = {view for home in homes for view in _views_of(entry, home)} | set(homes)
        registered = [
            *er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id),
            *dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id),
        ]
        if any(item.config_subentry_id in subentries for item in registered):
            return False
        for subentry_id in subentries:
            hass.config_entries.async_remove_subentry(entry, subentry_id)
        _note(hass, entry, {old_id: phase for old_id, phase in _takeover(entry).items() if old_id not in homes})
        return True
