"""
Moving a home to another price source.

A home is a subentry of the entry of its source, so it moves to another entry. Its devices and the registry entries of
its entities move along and get the unique IDs of the new source. That keeps their entity IDs, and with them the history,
and everything the user set on them.
"""

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from inspect import isawaitable
from types import MappingProxyType
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api import (
    HOME_DETAILS,
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientUnreachableError,
)
from custom_components.electricity_prices.const import (
    CONF_CURRENCY_DISPLAY_MODE,
    CONF_HOME,
    CONF_HOME_KEY,
    CONF_OPTIONS,
    DOMAIN,
    LOGGER,
    get_default_currency_display,
    get_default_currency_for_country,
)
from custom_components.electricity_prices.entity_utils.device import entity_unique_id
from custom_components.electricity_prices.logic.price.components import ElectricityPricesComponentKind
from custom_components.electricity_prices.time_travel import entry_log, iter_time_travel_subentries
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.home_config import (
    ElectricityPricesHomeConfig,
    home_config_of_view,
    home_reference,
    iter_home_configs,
    new_home_key,
)
from custom_components.electricity_prices.utils.providers import find_provider, get_provider, source_name
from custom_components.electricity_prices.utils.registry_move import ElectricityPricesUndoSteps, move_registry_entries
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .schemas import kind_label
from .validators import async_check_credentials

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from custom_components.electricity_prices.api import (
        ElectricityPricesAccount,
        ElectricityPricesHome,
        ElectricityPricesPriceBasis,
        ElectricityPricesProvider,
    )
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


# The least time between two questions to a source about the homes of its account. The page is opened rarely
ASK_AGAIN_AFTER = timedelta(minutes=5)


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesSourceTarget:
    """A price zone of another source, or a home of one that Home Assistant does not use yet."""

    entry: ConfigEntry
    home: ElectricityPricesHome

    @property
    def key(self) -> str:
        """Return what tells this target apart from every other."""
        return f"{self.entry.entry_id}/{self.home.id}"

    @property
    def currency(self) -> str:
        """Return the currency of its prices."""
        return self.home.currency or get_default_currency_for_country(self.home.country)

    @property
    def price_basis(self) -> ElectricityPricesPriceBasis:
        """Return what its prices contain."""
        home = ElectricityPricesHomeConfig(self.entry, _home_subentry(self, title="", options={}))
        return home.price_basis


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesSourceChange:
    """What changes for a home that moves to another source."""

    missing_entities: tuple[str, ...]
    """The names of the entities in use that the new source has no data for."""
    old_basis: ElectricityPricesPriceBasis
    new_basis: ElectricityPricesPriceBasis
    old_currency: str
    new_currency: str
    leaves_entry_empty: bool

    @property
    def price_parts_differ(self) -> bool:
        """Return whether the price of the new source consists of other parts, so the components need a look."""
        return self.old_basis.includes != self.new_basis.includes

    @property
    def loses_exchange_price(self) -> bool:
        """Return whether the old source tells the price at the exchange and the new one does not."""
        return self.old_basis.has_exchange_price and not self.new_basis.has_exchange_price


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesSourceNote:
    """What the page says about another source: why it offers nothing to move to, or that it did not answer."""

    name: str
    why: str
    """`taken` or `no_homes`, else why it could not be asked."""
    last_known: bool = False
    """It could not be asked, and what was last known of its account stands in."""

    @property
    def failed(self) -> bool:
        """Return whether it could not be asked."""
        return self.why not in ("taken", "no_homes")


async def async_list_targets(
    hass: HomeAssistant, entry: ConfigEntry
) -> tuple[list[ElectricityPricesSourceTarget], list[ElectricityPricesSourceNote]]:
    """
    Return the homes of the other sources a home of this entry could move to, and what to say about the sources.

    The notes on those that were asked come first, so that the page says what is known before what is not.
    """
    targets: list[ElectricityPricesSourceTarget] = []
    notes: list[ElectricityPricesSourceNote] = []
    for other in hass.config_entries.async_entries(DOMAIN, include_ignore=False):
        if other.entry_id == entry.entry_id:
            continue
        # An entry of a source this version does not have cannot take a home
        if (provider := find_provider(other)) is None:
            continue
        name = source_name(provider, hass.config.language)
        if other.state is not ConfigEntryState.LOADED:
            notes.append(ElectricityPricesSourceNote(name=name, why="source_unavailable"))
            continue
        account, error = await _async_get_account(hass, other, provider)
        if account is None:
            notes.append(ElectricityPricesSourceNote(name=name, why=error or "unknown"))
            continue
        if error:
            notes.append(ElectricityPricesSourceNote(name=name, why=error, last_known=True))
        # Another home in a zone that is in use is a further home; a home of an account is there once
        used = set() if provider.offers_zones else {home.home_id for home in iter_home_configs(other)}
        free = [ElectricityPricesSourceTarget(entry=other, home=home) for home in account.homes if home.id not in used]
        if not free:
            notes.append(ElectricityPricesSourceNote(name=name, why="taken" if account.homes else "no_homes"))
        targets += free
    return targets, sorted(notes, key=lambda note: (note.failed, note.last_known))


async def _async_get_account(
    hass: HomeAssistant, entry: ConfigEntry, provider: type[ElectricityPricesProvider]
) -> tuple[ElectricityPricesAccount | None, str | None]:
    """
    Ask a source for its account, which may have a new home, but not more than once in a few minutes.

    Returns:
        The account and no error; where the source does not answer, what was last known and why it did not; or None
        and why, if nothing is known.

    """
    # Price zones are known without asking anybody
    if provider.offers_zones:
        return await async_check_credentials(hass, provider, entry.data)

    data = entry.runtime_data
    now = dt_util.utcnow()
    if data.asked_account_at is None or now - data.asked_account_at >= ASK_AGAIN_AFTER:
        data.asked_account_at = now
        account, data.asked_account_error = await async_check_credentials(hass, provider, entry.data)
        if account is not None:
            data.asked_account = (now, account)

    error = data.asked_account_error
    known = max(
        filter(None, [data.asked_account, *(home.coordinator.known_account for home in data.homes.values())]),
        key=lambda each: each[0],
        default=None,
    )
    if error is None and data.asked_account:
        return data.asked_account[1], None
    return (known[1] if known else None), error


def format_sources(notes: list[ElectricityPricesSourceNote], texts: Mapping[str, str]) -> list[str]:
    """Return a line for each note on a source."""
    key = f"component.{DOMAIN}.selector.move_source.options"
    return [
        "- "
        + texts[f"{key}.{'stale' if note.last_known else 'failed' if note.failed else note.why}"].format(
            source=note.name, reason=texts[f"{key}.reason_{note.why}"] if note.failed else ""
        )
        for note in notes
    ]


def format_no_target(notes: list[ElectricityPricesSourceNote], texts: Mapping[str, str]) -> str:
    """Return why there is nothing to move to, and what helps."""
    key = f"component.{DOMAIN}.selector.move_source.options"
    lines = "\n".join(format_sources(notes, texts)) or texts[f"{key}.none_set_up"]
    helps = ["help_taken"] if any(note.why == "taken" for note in notes) else []
    return "\n\n".join([lines, " ".join(texts[f"{key}.{each}"] for each in (*helps, "help_add"))])


def check_can_change(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, target: ElectricityPricesSourceTarget
) -> str | None:
    """
    Return why the home cannot move to the target right now, or None if it can.

    Checked when the user confirms: since the page opened, an entry may have been reloaded, disabled or removed.
    """
    current = hass.config_entries.async_get_entry(target.entry.entry_id)
    if (
        current is None
        or current is not target.entry
        or current.state is not ConfigEntryState.LOADED
        or not entry.state.recoverable
    ):
        return "source_change_not_now"
    # A home of an account may have been added while the page was open; only a price zone can be there twice
    if _is_taken(current, target):
        return "source_home_taken"
    # Adding a subentry would silently replace one with the same ID
    ids = {subentry_id, *(view.subentry_id for view in _views_of(entry, subentry_id))}
    return "source_change_interrupted" if ids & current.subentries.keys() else None


def _is_taken(entry: ConfigEntry, target: ElectricityPricesSourceTarget) -> bool:
    """Return whether the target is a home of an account that the entry holds by now."""
    return not get_provider(entry).offers_zones and any(
        home.home_id == target.home.id for home in iter_home_configs(entry)
    )


def _views_of(entry: ConfigEntry, subentry_id: str) -> list[ConfigSubentry]:
    """Return the time-travel views of a home."""
    return [
        view
        for view in iter_time_travel_subentries(entry)
        if (config := home_config_of_view(entry, view)) and config.subentry_id == subentry_id
    ]


async def async_check_prices(target: ElectricityPricesSourceTarget) -> str | None:
    """
    Return why the source has no price for the target right now, or None if it has one.

    A source may send more than it is asked for, so prices of other days alone do not count.
    """
    zone = ZoneInfo(target.home.timezone) if target.home.timezone else dt_util.get_default_time_zone()
    now = dt_util.now(zone)
    start = datetime(now.year, now.month, now.day, tzinfo=zone)
    try:
        prices = await target.entry.runtime_data.price_source.async_get_prices(
            target.home, start, start + timedelta(days=1)
        )
    except ElectricityPricesApiClientError as err:
        entry_log(target.entry, LOGGER).debug("No prices from the new source: %s", err)
        # A missing day beside today does not keep the home from moving
        if not err.delivered:
            return _reason(err)
        prices = err.delivered
    return None if any(price.start <= now < price.end for price in prices) else "no_prices"


def _reason(error: ElectricityPricesApiClientError) -> str:
    """Return the key of the form error that says why the new source gave no prices."""
    if isinstance(error, ElectricityPricesApiClientAuthenticationError):
        return "auth"
    if isinstance(error, ElectricityPricesApiClientRateLimitError):
        return "rate_limited"
    return "connection" if isinstance(error, ElectricityPricesApiClientUnreachableError) else "service_error"


def describe_change(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, target: ElectricityPricesSourceTarget
) -> ElectricityPricesSourceChange:
    """Return what moving a home to the target would change."""
    home = ElectricityPricesHomeConfig(entry, entry.subentries[subentry_id])
    missing = HOME_DETAILS - get_provider(target.entry).home_details
    prefix = entity_unique_id(home.unique_id, "")
    names = [
        entity.name or entity.original_name or entity.entity_id
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.config_subentry_id == subentry_id
        and not entity.disabled
        and entity.unique_id.removeprefix(prefix) in missing
    ]
    return ElectricityPricesSourceChange(
        missing_entities=tuple(sorted(names)),
        old_basis=home.price_basis,
        new_basis=target.price_basis,
        old_currency=get_home_currency(entry, home),
        new_currency=target.currency,
        leaves_entry_empty=len(list(iter_home_configs(entry))) == 1,
    )


def format_change(
    change: ElectricityPricesSourceChange,
    texts: Mapping[str, str],
    entry: ConfigEntry,
    target: ElectricityPricesSourceTarget,
    language: str,
) -> str:
    """
    Return what changes, one paragraph for each thing the user should know.

    Args:
        change: What changes.
        texts: The selector translations.
        entry: The entry the home leaves.
        target: Where it moves.
        language: The language of the texts, whose translations are loaded.

    """
    key = f"component.{DOMAIN}.selector"
    values = {
        "provider": source_name(get_provider(entry), language),
        "new_provider": source_name(get_provider(target.entry), language),
        "old_parts": _parts_names(texts, change.old_basis),
        "new_parts": _parts_names(texts, change.new_basis),
        "entities": ", ".join(change.missing_entities),
        "old_currency": change.old_currency,
        "new_currency": change.new_currency,
        "entry": entry.title,
    }
    notes = {
        "missing_entities": bool(change.missing_entities),
        "price_parts": change.price_parts_differ,
        "no_exchange_price": change.loses_exchange_price,
        "currency": change.old_currency != change.new_currency,
        "empty_entry": change.leaves_entry_empty,
    }
    return "\n\n".join(
        texts[f"{key}.source_change.options.{note}"].format(**values) for note, applies in notes.items() if applies
    )


def _parts_names(texts: Mapping[str, str], basis: ElectricityPricesPriceBasis) -> str:
    """Return what a price contains, by the names of the components."""
    parts = [kind_label(texts, kind) for kind in ElectricityPricesComponentKind if kind in basis.includes]
    return ", ".join(parts) or texts[f"component.{DOMAIN}.selector.price_basis.options.nothing"]


def options_for_currency(options: Mapping[str, Any], old: str, new: str) -> dict[str, Any]:
    """Return a copy of the options of a home that moves to prices in another currency, or stays with its own."""
    result = deepcopy(dict(options))
    if old != new:
        # The display unit that suits the old currency need not suit the new one
        result[CONF_CURRENCY_DISPLAY_MODE] = get_default_currency_display(new)
    return result


async def async_change_source(
    hass: HomeAssistant,
    entry: ConfigEntry,
    subentry_id: str,
    target: ElectricityPricesSourceTarget,
    answers: Mapping[str, Any] | None = None,
) -> str | None:
    """
    Move a home and its time-travel views to the target.

    The old subentries are removed only once the new source has set up the home. Until then every step can be taken back,
    and is when one fails.

    Returns:
        Why the home did not move, in which case everything is as it was before, or None if it did.

    """
    if reason := check_can_change(hass, entry, subentry_id, target):
        return reason

    old_home = entry.subentries[subentry_id]
    old_config = ElectricityPricesHomeConfig(entry, old_home)
    options = options_for_currency(old_config.options, get_home_currency(entry, old_config), target.currency)
    options.update(answers or {})

    key = new_home_key(target.entry, target.home.id)
    new_subentries = [
        _home_subentry(target, title=old_home.title, options=options, subentry_id=subentry_id, key=key),
        *(_view_subentry(view, old_config.key, target.home.id, key) for view in _views_of(entry, subentry_id)),
    ]
    prefixes = (old_config.unique_id, f"{target.entry.unique_id}_{key}")
    log = entry_log(entry, LOGGER)
    undo = ElectricityPricesUndoSteps()

    try:
        for unloading in (entry, target.entry):
            await _async_unload(hass, unloading)

        # Once more: unloading takes a while, and nothing must come between this and adding the subentries
        if _is_taken(target.entry, target):
            await _async_take_back(hass, entry, target.entry, undo)
            return "source_home_taken"

        for new in new_subentries:
            hass.config_entries.async_add_subentry(target.entry, new)
            undo.subentries.append(partial(hass.config_entries.async_remove_subentry, target.entry, new.subentry_id))

        ids = {new.subentry_id for new in new_subentries}
        moved = move_registry_entries(hass, entry, target.entry, ids, prefixes)
        undo.entities, undo.devices = moved.entities, moved.devices

        await _async_set_up_target(hass, target.entry, subentry_id)
    except Exception:
        log.exception("Changing the price source failed, the home stays where it was")
        await _async_take_back(hass, entry, target.entry, undo)
        return "source_change_failed"

    for subentry in new_subentries:
        hass.config_entries.async_remove_subentry(entry, subentry.subentry_id)
    # Its setup also removes what the home and its views stored, which is of no use for the new source
    await hass.config_entries.async_setup(entry.entry_id)
    return None


async def _async_unload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """
    Unload an entry before its subentries change.

    Raises:
        HomeAssistantError: If Home Assistant could not unload it

    """
    if not await hass.config_entries.async_unload(entry.entry_id):
        msg = f"An entry could not be unloaded: {entry.state.value}"
        raise HomeAssistantError(msg)


async def _async_set_up_target(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> None:
    """
    Set up the entry of the new source with the home that moved there.

    The entry loads as long as any of its homes has prices, so the moved home is checked on its own.

    Raises:
        HomeAssistantError: If the home is not there with prices

    """
    await hass.config_entries.async_setup(entry.entry_id)
    if entry.state is not ConfigEntryState.LOADED:
        msg = f"The entry of the new source is {entry.state.value}"
        raise HomeAssistantError(msg)
    home = entry.runtime_data.homes.get(subentry_id)
    if home is None or not home.coordinator.last_update_success or home.coordinator.get_current_interval() is None:
        msg = "The new source has no prices for the home"
        raise HomeAssistantError(msg)


async def _async_take_back(
    hass: HomeAssistant, source: ConfigEntry, target: ConfigEntry, undo: ElectricityPricesUndoSteps
) -> None:
    """
    Take back the steps of a change and set both entries up again.

    Each step stands on its own, so that one that fails does not keep the old entry from being set up. The entities go
    back before the devices (see utils/registry_move.py).
    """
    log = entry_log(source, LOGGER)

    async def attempt(step: Callable[[], Any]) -> None:
        try:
            if (result := step()) is not None and isawaitable(result):
                await result
        except Exception:
            log.exception("A step of taking the change back failed")

    if target.state is not ConfigEntryState.NOT_LOADED:
        await attempt(partial(hass.config_entries.async_unload, target.entry_id))
    for step in (*undo.entities, *undo.devices, *undo.subentries):
        await attempt(step)
    for entry in (target, source):
        set_up = (
            hass.config_entries.async_setup
            if entry.state is ConfigEntryState.NOT_LOADED
            else hass.config_entries.async_reload
        )
        await attempt(partial(set_up, entry.entry_id))


def _home_subentry(
    target: ElectricityPricesSourceTarget,
    *,
    title: str,
    options: Mapping[str, Any],
    subentry_id: str | None = None,
    key: str | None = None,
) -> ConfigSubentry:
    """Return the subentry of the target's home, with the settings of the home that moves there."""
    data = {
        **home_reference(target.home.id, key or target.home.id),
        CONF_HOME: target.home.as_dict(include_raw=False),
        CONF_OPTIONS: dict(options),
    }
    ids = {"subentry_id": subentry_id} if subentry_id else {}
    return ConfigSubentry(
        data=MappingProxyType(data),
        subentry_type="home",
        title=title,
        unique_id=key or target.home.id,
        **ids,
    )


def _view_subentry(view: ConfigSubentry, old_key: str, home_id: str, key: str) -> ConfigSubentry:
    """Return a time-travel view for the new home, under the same ID."""
    unique_id = view.unique_id
    if unique_id is not None:
        unique_id = key + unique_id.removeprefix(old_key)
    data = {name: value for name, value in view.data.items() if name != CONF_HOME_KEY}
    return ConfigSubentry(
        data=MappingProxyType(data | home_reference(home_id, key)),
        subentry_id=view.subentry_id,
        subentry_type=view.subentry_type,
        title=view.title,
        unique_id=unique_id,
    )
