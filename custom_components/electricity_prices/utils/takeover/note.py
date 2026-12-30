"""The note in the entry of an account that says which old entries it takes over, and how far that is."""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import CONF_TAKEOVER, CONF_TAKEOVER_CONCLUSION, DOMAIN
from homeassistant.core import callback
from homeassistant.helpers import issue_registry as ir

from .identifiers import OLD_DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


type TakeoverNote = dict[str, dict[str, str]]


class ElectricityPricesTakeoverPhase(StrEnum):
    """How far the takeover of an old entry is."""

    PENDING = "pending"
    """Everything is still with the old entry."""
    MOVED = "moved"
    """The home is here and the old entry disabled, but a restart may bring back what was saved before."""


@dataclass(frozen=True, slots=True)
class ElectricityPricesMovedHome:
    """What the note remembers of an old entry."""

    entry_id: str
    unique_id: str


def read_note(entry: ConfigEntry) -> TakeoverNote:
    """Return the phase and the unique ID of each old entry that this entry takes over, by its ID."""
    return dict(entry.data.get(CONF_TAKEOVER) or {})


@callback
def write_note(
    hass: HomeAssistant, entry: ConfigEntry, takeover: TakeoverNote, *, needs_conclusion: bool | None = None
) -> None:
    """
    Store how far the takeover is; without anything left, no trace of it stays.

    Args:
        hass: Home Assistant.
        entry: The entry of the account.
        takeover: The note.
        needs_conclusion: Whether the notice for the user is still to be made, or None to leave that as it is.

    """
    if needs_conclusion is None:
        needs_conclusion = has_open_conclusion(entry)
    data = {key: value for key, value in entry.data.items() if key not in (CONF_TAKEOVER, CONF_TAKEOVER_CONCLUSION)}
    if takeover:
        data[CONF_TAKEOVER] = dict(takeover)
    if needs_conclusion:
        data[CONF_TAKEOVER_CONCLUSION] = True
    hass.config_entries.async_update_entry(entry, data=data)


def has_open_conclusion(entry: ConfigEntry) -> bool:
    """
    Return whether nobody knows for sure that the notice for the user was saved.

    That is so until a start finds it, or the user has confirmed it.
    """
    return bool(entry.data.get(CONF_TAKEOVER_CONCLUSION))


def notice_id(entry: ConfigEntry) -> str:
    """Return the ID of the notice that lists what to change by hand."""
    return f"takeover_done_{entry.entry_id}"


def has_notice(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Return whether the notice exists, also if the user ignores it."""
    return ir.async_get(hass).async_get_issue(DOMAIN, notice_id(entry)) is not None


@callback
def close_conclusion(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Note that the user has, or had, the notice."""
    if has_open_conclusion(entry):
        write_note(hass, entry, read_note(entry), needs_conclusion=False)


def old_entries_in(hass: HomeAssistant, entry: ConfigEntry, phase: ElectricityPricesTakeoverPhase) -> list[ConfigEntry]:
    """Return the old entries in a phase that still exist, and whose home does here."""
    return [
        old
        for old_id, noted in read_note(entry).items()
        if noted["phase"] == phase
        and old_id in entry.subentries
        and (old := hass.config_entries.async_get_entry(old_id))
        and old.domain == OLD_DOMAIN
    ]


def moved_homes(hass: HomeAssistant, entry: ConfigEntry) -> list[ElectricityPricesMovedHome]:
    """
    Return the old homes that moved, whose registry entries belong here wherever they are.

    An old entry that the user enabled again keeps what it has. One that the user deleted counts, because the registries
    may have been saved before the move and still name it.
    """
    return [
        ElectricityPricesMovedHome(old_id, noted["unique_id"])
        for old_id, noted in read_note(entry).items()
        if noted["phase"] == ElectricityPricesTakeoverPhase.MOVED
        and old_id in entry.subentries
        and ((old := hass.config_entries.async_get_entry(old_id)) is None or old.disabled_by is not None)
    ]
