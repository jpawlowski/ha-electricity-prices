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
from contextlib import suppress
from typing import TYPE_CHECKING, Any, NoReturn

from custom_components.electricity_prices.api import ElectricityPricesTibberProvider
from custom_components.electricity_prices.const import (
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_NAME,
    CONF_PROVIDER,
    CONF_TAKEOVER,
    DOMAIN,
    LOGGER,
)
from custom_components.electricity_prices.time_travel import entry_log
from custom_components.electricity_prices.utils.battery_config import iter_batteries
from custom_components.electricity_prices.utils.home_config import home_config_of_view, iter_home_configs
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState, ConfigSubentryDataWithId
from homeassistant.const import ATTR_RESTORED, CONF_ACCESS_TOKEN
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.entity import entity_sources

from .identifiers import OLD_DOMAIN
from .note import (
    ElectricityPricesTakeoverPhase,
    TakeoverNote,
    has_notice,
    has_open_conclusion,
    old_entries_in,
    read_note,
    write_note,
)
from .old_entries import translate_home
from .registry import ElectricityPricesMovedEntries, find_pending, give_back, move_here
from .resume import follow_old_entry, takeover_failure, views_of_home

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesHome
    from homeassistant.config_entries import ConfigEntry, ConfigSubentry
    from homeassistant.const import Platform
    from homeassistant.core import HomeAssistant

    from .old_entries import ElectricityPricesOldAccount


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
        write_note(hass, entry, read_note(entry) | _pending(account))
    except Exception:
        for subentry_id in added:
            hass.config_entries.async_remove_subentry(entry, subentry_id)
        raise
    finally:
        await hass.config_entries.async_setup(entry.entry_id)


def _pending(account: ElectricityPricesOldAccount) -> TakeoverNote:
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


def _remove_homes(hass: HomeAssistant, entry: ConfigEntry, old_ids: Iterable[str]) -> bool:
    """
    Remove homes that did not move from the account again, and return whether that was possible.

    Home Assistant removes the registry entries of a subentry with it, so one that still has any stays.
    """
    homes = [old_id for old_id in old_ids if old_id in entry.subentries]
    subentries = {view for home in homes for view in views_of_home(entry, home)} | set(homes)
    # Not part of what moved, so what it has registered does not keep its home here
    batteries = {
        battery.subentry_id
        for battery in iter_batteries(entry)
        if (of := home_config_of_view(entry, battery)) and of.subentry_id in homes
    }
    registered = [
        *er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id),
        *dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id),
    ]
    if any(item.config_subentry_id in subentries for item in registered):
        return False
    for subentry_id in subentries | batteries:
        hass.config_entries.async_remove_subentry(entry, subentry_id)
    write_note(hass, entry, {old_id: noted for old_id, noted in read_note(entry).items() if old_id not in homes})
    return True


def has_taken_over(entry: ConfigEntry, account: ElectricityPricesOldAccount) -> bool:
    """Return whether every home of an account moved to its entry, and the entry works."""
    takeover = read_note(entry)
    return entry.state is ConfigEntryState.LOADED and all(
        takeover.get(home.entry.entry_id, {}).get("phase") == ElectricityPricesTakeoverPhase.MOVED
        for home in account.homes
    )


async def async_abandon_takeover(
    hass: HomeAssistant, entry: ConfigEntry, account: ElectricityPricesOldAccount, *, is_new: bool
) -> bool:
    """
    Remove what was to be taken over and did not move, so that the user can start again from the beginning.

    Args:
        hass: Home Assistant.
        entry: The entry of the account here.
        account: The account.
        is_new: Whether the entry was created for this takeover, so that it goes, too.

    Returns:
        Whether everything is with the old integration. If not, the next start goes on with the takeover.

    """
    takeover = read_note(entry)
    old_ids = [home.entry.entry_id for home in account.homes]
    if any(
        takeover.get(old_id, {}).get("phase") == ElectricityPricesTakeoverPhase.MOVED for old_id in old_ids
    ) or not _remove_homes(hass, entry, old_ids):
        return False
    if is_new:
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
        self._old = old_entries_in(hass, entry, ElectricityPricesTakeoverPhase.PENDING)
        self._disabled: list[ConfigEntry] = []
        self._has_moved = False
        self._had_open_conclusion = has_open_conclusion(entry)

    @property
    def has_moved(self) -> bool:
        """Return whether this setup moved the homes, so that it has to give them back if it fails."""
        return self._has_moved

    @property
    def needs_conclusion(self) -> bool:
        """Return whether the notice for the user is to be made, for this takeover or for one before a restart."""
        return self._has_moved or (has_open_conclusion(self._entry) and not has_notice(self._hass, self._entry))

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
            changed = [follow_old_entry(self._hass, self._entry, old) for old in self._old]
            if not any(changed):
                await self._async_move()
        except BaseException as err:
            log.exception("Taking over the homes failed, they stay where they were")
            await self.async_give_up(err)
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
        is_moved = phase is ElectricityPricesTakeoverPhase.MOVED
        write_note(
            self._hass,
            self._entry,
            read_note(self._entry) | noted,
            needs_conclusion=is_moved or self._had_open_conclusion,
        )

    def check_entities(self, offered: Mapping[str, set[str]]) -> None:
        """
        See whether the entities that moved are in use, because Home Assistant only logs what fails while it adds them.

        Args:
            offered: The unique IDs that each platform handed over to Home Assistant, without one that failed.

        Raises:
            HomeAssistantError: If an entity is missing

        """
        registry = er.async_get(self._hass)
        missing = []
        for moved in self._moved.entities:
            entity = registry.async_get(moved.entity_id)
            if entity is None or entity.disabled:
                continue
            state = self._hass.states.get(entity.entity_id)
            in_use = state is not None and not state.attributes.get(ATTR_RESTORED)
            # What a home does not have at the moment, such as prices before its contract starts, is not offered
            if entity.domain not in offered or (entity.unique_id in offered[entity.domain] and not in_use):
                missing.append(entity.entity_id)
        if missing:
            msg = f"{len(missing)} entities are missing after the takeover, such as {missing[0]}"
            raise HomeAssistantError(msg)

    async def async_give_up(self, err: BaseException, platforms: Iterable[Platform] = ()) -> NoReturn:
        """
        Give everything back, also when the setup was cancelled, and raise.

        While Home Assistant stops, nothing goes back: the note is consistent, and the next start goes on from it.

        Args:
            err: Why.
            platforms: What the entry has set up already, whose entities must not be in use.

        """
        if isinstance(err, Exception):
            await self.async_take_back(err, platforms)
        if isinstance(err, asyncio.CancelledError) and not self._hass.is_stopping:

            async def take_back() -> None:
                with suppress(ConfigEntryError, ConfigEntryNotReady):
                    await self.async_take_back(HomeAssistantError("The setup was cancelled"), platforms)

            await asyncio.shield(self._hass.async_create_task(take_back()))
        raise err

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
            raise takeover_failure(entry) from err
        give_back(hass, entry, self._moved)
        self._moved = ElectricityPricesMovedEntries()
        self._has_moved = False
        self._note_phase(ElectricityPricesTakeoverPhase.PENDING)
        await self._async_start_old_entries()

        if {home.subentry_id for home in iter_home_configs(entry)} - read_note(entry).keys() and _remove_homes(
            hass, entry, [old.entry_id for old in self._old]
        ):
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN,
                translation_key="takeover_failed",
                translation_placeholders={"title": entry.title},
            ) from err
        raise takeover_failure(entry) from err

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
