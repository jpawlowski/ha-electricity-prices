"""
Moving a home to another price source.

A home is a subentry of the entry of its source, so it moves to another entry. Its devices and the registry entries of
its entities move along and get the unique IDs of the new source. That keeps their entity IDs, and with them the history,
and everything the user set on them.

Where the target is a home that is set up already, the one that moves replaces it. It gets a key of its own there, so
both exist side by side until the new source has set up the moved one; only then is the other removed.

An account that is not set up yet gets its entry only when the user has confirmed the move, without a home of its own,
and loses it again if the home does not arrive.
"""

from copy import deepcopy
from dataclasses import dataclass, field, replace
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
    CONF_CREATED_FOR_MOVE,
    CONF_CURRENCY_DISPLAY_MODE,
    CONF_HOME,
    CONF_HOME_KEY,
    CONF_MIN_ADVANTAGE,
    CONF_OPTIONS,
    CONF_REPLACED,
    CONF_REPLACING,
    CONF_TOOK_OVER,
    DOMAIN,
    LOGGER,
    SUBENTRY_TYPE_BATTERY,
    SUBENTRY_TYPE_HOME,
    get_default_currency_display,
    get_default_currency_for_country,
)
from custom_components.electricity_prices.entity_utils.device import entity_unique_id
from custom_components.electricity_prices.logic.price.components import ElectricityPricesComponentKind
from custom_components.electricity_prices.time_travel import entry_log
from custom_components.electricity_prices.utils.battery_config import attached_to_home
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.home_config import (
    ElectricityPricesHomeConfig,
    country_of,
    home_reference,
    iter_home_configs,
    new_home_key,
)
from custom_components.electricity_prices.utils.providers import create_provider, get_provider, source_name
from custom_components.electricity_prices.utils.registry_move import ElectricityPricesUndoSteps, move_registry_entries
from custom_components.electricity_prices.utils.takeover.identifiers import OLD_DOMAIN
from custom_components.electricity_prices.utils.takeover.resume import settle_replaced_takeover
from homeassistant.components.automation import automations_with_device, automations_with_entity
from homeassistant.components.homeassistant.scene import scenes_with_entity
from homeassistant.components.script import scripts_with_device, scripts_with_entity
from homeassistant.config_entries import SOURCE_IMPORT, SOURCE_REAUTH, ConfigEntryState, ConfigSubentry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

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

# The most automations, scripts and scenes the warning names
MAX_USERS_NAMED = 10

# The unique IDs of the accounts a home is moving out of or into right now
MOVING: HassKey[set[str]] = HassKey(f"{DOMAIN}_moving")


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesNewAccount:
    """The entry an account that is not set up yet will get."""

    title: str
    unique_id: str
    data: dict[str, Any] = field(repr=False)
    """With the credentials, which nothing else may hold or log."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesSourceTarget:
    """A price zone or a home of an account, set up or not."""

    provider: type[ElectricityPricesProvider]
    home: ElectricityPricesHome
    entry: ConfigEntry | None = None
    """The entry of the account, None while it has none yet."""
    new_account: ElectricityPricesNewAccount | None = None
    replaces: str | None = None
    """The subentry of this home where it is set up already, which the home that moves there replaces."""
    renewed: dict[str, Any] | None = field(default=None, repr=False)
    """New credentials for an entry whose stored ones are refused."""

    @property
    def currency(self) -> str:
        """Return the currency of its prices."""
        return self.home.currency or get_default_currency_for_country(self.home.country)

    @property
    def price_basis(self) -> ElectricityPricesPriceBasis:
        """Return what its prices contain."""
        return self.provider.price_basis(country_of(self.home.as_dict(include_raw=False)))


def targets_of(
    provider: type[ElectricityPricesProvider],
    account: ElectricityPricesAccount,
    *,
    entry: ConfigEntry | None = None,
    new_account: ElectricityPricesNewAccount | None = None,
    renewed: dict[str, Any] | None = None,
) -> list[ElectricityPricesSourceTarget]:
    """Return the homes of an account as targets."""
    # Another home in a zone that is in use is a further home; a home of an account is there once
    used = (
        {}
        if entry is None or provider.offers_zones
        else {home.home_id: home.subentry_id for home in iter_home_configs(entry)}
    )
    return [
        ElectricityPricesSourceTarget(
            provider=provider,
            home=home,
            entry=entry,
            new_account=new_account,
            renewed=renewed,
            replaces=used.get(home.id),
        )
        for home in account.homes
    ]


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesReplacedHome:
    """What is lost with the home that gives way."""

    title: str
    views: tuple[str, ...]
    """The subentry IDs of its time-travel views and its battery."""
    batteries: tuple[str, ...]
    """The names of its batteries."""
    entities: int
    used_by: tuple[str, ...]
    """The names of the automations, scripts and scenes that use its entities or devices."""

    @property
    def lost(self) -> tuple[str, tuple[str, ...], int]:
        """Return what must still be as it was shown when the user confirmed."""
        return self.title, self.views, self.entities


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
    """What a page says about an account that did not answer."""

    name: str
    why: str
    last_known: bool = False
    """What was last known of the account stands in."""


async def async_get_account(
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
    lines = []
    for note in notes:
        text = texts[f"{key}.{'stale' if note.last_known else 'failed'}"]
        lines.append(f"- {text.format(source=note.name, reason=texts[f'{key}.reason_{note.why}'])}")
    return lines


def _accounts_of(entry: ConfigEntry, target: ElectricityPricesSourceTarget) -> set[str]:
    """Return what a move of a home of the entry to the target has to itself while it runs."""
    other = target.entry.unique_id if target.entry else target.new_account and target.new_account.unique_id
    return {each for each in (entry.unique_id, other) if each}


def is_moving(hass: HomeAssistant, entry: ConfigEntry, target: ElectricityPricesSourceTarget) -> bool:
    """Return whether a move that is running holds one of the two accounts."""
    return bool(_accounts_of(entry, target) & hass.data.get(MOVING, set()))


def check_can_change(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, target: ElectricityPricesSourceTarget
) -> str | None:
    """
    Return why the home cannot move to the target right now, or None if it can.

    Checked when the user confirms: since the page opened, an entry may have been reloaded, disabled or removed.
    """
    if target.entry is None:
        assert target.new_account is not None
        if hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, target.new_account.unique_id):
            return "source_account_added"
        return None if entry.state.recoverable else "source_change_not_now"
    current = hass.config_entries.async_get_entry(target.entry.entry_id)
    if (
        current is None
        or current is not target.entry
        # One that is not loaded for want of a sign-in loads with the new one
        or (current.state is not ConfigEntryState.LOADED and target.renewed is None)
        or not entry.state.recoverable
    ):
        return "source_change_not_now"
    if reason := _check_holder(current, target):
        return reason
    # Adding a subentry would silently replace one with the same ID
    ids = {subentry_id, *(view.subentry_id for view in attached_to_home(entry, subentry_id))}
    return "source_change_interrupted" if ids & current.subentries.keys() else None


def _check_holder(entry: ConfigEntry, target: ElectricityPricesSourceTarget) -> str | None:
    """
    Return why the target's place in the entry is no longer what the page showed, or None if it is.

    Only a home of an account is there once; a price zone can have any number of homes.
    """
    if get_provider(entry).offers_zones:
        return None
    holders = [home.subentry_id for home in iter_home_configs(entry) if home.home_id == target.home.id]
    if target.replaces is None:
        return "source_home_taken" if holders else None
    return None if target.replaces in holders else "source_replaced_changed"


def describe_replaced(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> ElectricityPricesReplacedHome:
    """Return what removing a home of the entry would lose."""
    attached = attached_to_home(entry, subentry_id)
    views = tuple(sorted(each.subentry_id for each in attached))
    batteries = tuple(each.title for each in attached if each.subentry_type == SUBENTRY_TYPE_BATTERY)
    ids = {subentry_id, *views}
    entities = [
        entity.entity_id
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.config_subentry_id in ids
    ]
    devices = [
        device.id
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if device.config_subentry_id in ids
    ]
    users = {
        user
        for entity_id in entities
        for find in (automations_with_entity, scripts_with_entity, scenes_with_entity)
        for user in find(hass, entity_id)
    } | {
        user
        for device_id in devices
        for find in (automations_with_device, scripts_with_device)
        for user in find(hass, device_id)
    }
    names = (state.name if (state := hass.states.get(user)) else user for user in users)
    return ElectricityPricesReplacedHome(
        title=entry.subentries[subentry_id].title,
        views=views,
        batteries=batteries,
        entities=len(entities),
        used_by=tuple(sorted(names)),
    )


async def async_check_prices(hass: HomeAssistant, target: ElectricityPricesSourceTarget) -> str | None:
    """
    Return why the source has no price for the target right now, or None if it has one.

    A source may send more than it is asked for, so prices of other days alone do not count.
    """
    zone = ZoneInfo(target.home.timezone) if target.home.timezone else dt_util.get_default_time_zone()
    now = dt_util.now(zone)
    start = datetime(now.year, now.month, now.day, tzinfo=zone)
    if target.new_account:
        credentials = target.new_account.data
    else:
        credentials = None if target.renewed is None or not target.entry else {**target.entry.data, **target.renewed}
    source = (
        target.entry.runtime_data.price_source
        if target.entry and credentials is None
        else create_provider(
            target.provider,
            credentials or {},
            session=async_get_clientsession(hass),
            integration=await async_get_integration(hass, DOMAIN),
        )
    )
    try:
        prices = await source.async_get_prices(target.home, start, start + timedelta(days=1))
    except ElectricityPricesApiClientError as err:
        LOGGER.debug("No prices from the new source: %s", err)
        # A missing day beside today does not keep the home from moving
        if not err.delivered:
            return _reason(err)
        prices = err.delivered
    return None if any(price.start <= now < price.end for price in prices) else "no_prices"


def _reason(error: ElectricityPricesApiClientError) -> str:
    """Return the key of the form error that says why the new source gave no prices."""
    if isinstance(error, ElectricityPricesApiClientAuthenticationError):
        return "new_auth"
    if isinstance(error, ElectricityPricesApiClientRateLimitError):
        return "new_rate_limited"
    return "new_connection" if isinstance(error, ElectricityPricesApiClientUnreachableError) else "new_service_error"


def describe_change(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, target: ElectricityPricesSourceTarget
) -> ElectricityPricesSourceChange:
    """Return what moving a home to the target would change."""
    home = ElectricityPricesHomeConfig(entry, entry.subentries[subentry_id])
    missing = HOME_DETAILS - target.provider.home_details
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
    replaced: ElectricityPricesReplacedHome | None = None,
) -> str:
    """
    Return what changes, one paragraph for each thing the user should know.

    Args:
        change: What changes.
        texts: The selector translations.
        entry: The entry the home leaves.
        target: Where it moves.
        language: The language of the texts, whose translations are loaded.
        replaced: The home that gives way, if the target is set up already.

    """
    key = f"component.{DOMAIN}.selector"
    values = {
        "provider": source_name(get_provider(entry), language),
        "new_provider": source_name(target.provider, language),
        "old_parts": _parts_names(texts, change.old_basis),
        "new_parts": _parts_names(texts, change.new_basis),
        "entities": ", ".join(change.missing_entities),
        "old_currency": change.old_currency,
        "new_currency": change.new_currency,
        "entry": entry.title,
    }
    if replaced:
        named = replaced.used_by[:MAX_USERS_NAMED]
        more = ["…"] if len(replaced.used_by) > len(named) else []
        values |= {
            "replaced": replaced.title,
            "replaced_entities": replaced.entities,
            "replaced_views": len(replaced.views) - len(replaced.batteries),
            "batteries": ", ".join(replaced.batteries),
            "used_by": ", ".join([*named, *more]),
        }
    notes = {
        "replace": replaced is not None,
        "replace_battery": bool(replaced and replaced.batteries),
        "replace_used_by": bool(replaced and replaced.used_by),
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


async def async_move_home(
    hass: HomeAssistant,
    entry: ConfigEntry,
    subentry_id: str,
    target: ElectricityPricesSourceTarget,
    answers: Mapping[str, Any] | None = None,
    replaced: ElectricityPricesReplacedHome | None = None,
) -> str | None:
    """
    Move a home to the target, creating the entry of an account that has none yet.

    Returns:
        Why the home did not move, in which case everything is as it was before, or None if it did.

    """
    # Taken without a pause, so that of two dialogs only one gets through
    if is_moving(hass, entry, target):
        return "source_change_running"
    held = _accounts_of(entry, target)
    hass.data.setdefault(MOVING, set()).update(held)
    try:
        if target.new_account:
            return await _async_move_to_new_account(hass, entry, subentry_id, target, answers, replaced)
        if target.renewed is not None and target.entry:
            await _async_renew_sign_in(hass, target.entry, target.renewed)
            target = replace(target, renewed=None)
        return await async_change_source(hass, entry, subentry_id, target, answers, replaced)
    finally:
        hass.data[MOVING] -= held


async def _async_renew_sign_in(hass: HomeAssistant, entry: ConfigEntry, credentials: Mapping[str, Any]) -> None:
    """Put new credentials into an entry whose own are refused, and end the request to renew them."""
    hass.config_entries.async_update_entry(entry, data={**entry.data, **credentials})
    await hass.config_entries.async_reload(entry.entry_id)
    for flow in list(entry.async_get_active_flows(hass, {SOURCE_REAUTH})):
        hass.config_entries.flow.async_abort(flow["flow_id"])


async def _async_move_to_new_account(
    hass: HomeAssistant,
    entry: ConfigEntry,
    subentry_id: str,
    target: ElectricityPricesSourceTarget,
    answers: Mapping[str, Any] | None,
    replaced: ElectricityPricesReplacedHome | None,
) -> str | None:
    """Create the entry of an account that has none, move the home there, and remove it again if that fails."""
    account = target.new_account
    assert account is not None
    if reason := check_can_change(hass, entry, subentry_id, target):
        return reason

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_IMPORT},
        data={
            "title": account.title,
            "unique_id": account.unique_id,
            "data": {**account.data, CONF_CREATED_FOR_MOVE: True},
            "subentries": [],
        },
    )
    if (created := result.get("result")) is None:
        return "source_change_failed"
    reason: str | None = "source_change_failed"
    try:
        target = replace(target, entry=created, new_account=None)
        reason = await async_change_source(hass, entry, subentry_id, target, answers, replaced)
    finally:
        await _async_settle_new_entry(hass, created, arrived=reason is None)
    return reason


async def _async_settle_new_entry(hass: HomeAssistant, entry: ConfigEntry, *, arrived: bool) -> None:
    """Keep the entry that was created for the move where the home arrived, else remove it."""
    # What stays of a move that could not be taken back keeps its entry, which the next start sorts out
    if not any(subentry.subentry_type == SUBENTRY_TYPE_HOME for subentry in entry.subentries.values()):
        if not arrived:
            await hass.config_entries.async_remove(entry.entry_id)
    elif arrived:
        data = {name: value for name, value in entry.data.items() if name != CONF_CREATED_FOR_MOVE}
        hass.config_entries.async_update_entry(entry, data=data)


async def async_change_source(
    hass: HomeAssistant,
    entry: ConfigEntry,
    subentry_id: str,
    target: ElectricityPricesSourceTarget,
    answers: Mapping[str, Any] | None = None,
    replaced: ElectricityPricesReplacedHome | None = None,
) -> str | None:
    """
    Move a home and its time-travel views to the target.

    The old subentries, and the home that gives way, are removed only once the new source has set up the home. Until
    then every step can be taken back, and is when one fails.

    Args:
        hass: Home Assistant.
        entry: The entry the home is in.
        subentry_id: The home.
        target: Where it moves.
        answers: Options that replace those of the home.
        replaced: What the user was told the home at the target loses, where the target has one.

    Returns:
        Why the home did not move, in which case everything is as it was before, or None if it did.

    """
    if reason := check_can_change(hass, entry, subentry_id, target):
        return reason
    if target.entry and target.replaces:
        # Once more: the home that gives way must lose no more than the user was told
        if replaced is None or describe_replaced(hass, target.entry, target.replaces).lost != replaced.lost:
            return "source_replaced_changed"

    new_entry = target.entry
    assert new_entry is not None
    old_home = entry.subentries[subentry_id]
    old_config = ElectricityPricesHomeConfig(entry, old_home)
    options = options_for_currency(old_config.options, get_home_currency(entry, old_config), target.currency)
    options.update(answers or {})

    key = new_home_key(new_entry, target.home.id)
    new_subentries = [
        _home_subentry(target, title=old_home.title, options=options, subentry_id=subentry_id, key=key),
        *(
            _attached_subentry(
                each,
                old_config.key,
                target.home.id,
                key,
                drop=() if target.currency == get_home_currency(entry, old_config) else (CONF_MIN_ADVANTAGE,),
            )
            for each in attached_to_home(entry, subentry_id)
        ),
    ]
    taken_over = list(old_home.data.get(CONF_TOOK_OVER, ()))
    lost_old_entries = _old_entries_of(hass, new_entry, target.replaces) if target.replaces else []
    extra: dict[str, Any] = {CONF_TOOK_OVER: [*taken_over, *lost_old_entries]} if taken_over or lost_old_entries else {}
    if target.replaces:
        extra[CONF_REPLACING] = target.replaces
    if extra:
        moved_home = new_subentries[0]
        new_subentries[0] = _with_data(moved_home, {**moved_home.data, **extra})
    prefixes = (old_config.unique_id, f"{new_entry.unique_id}_{key}")
    ids = {new.subentry_id for new in new_subentries}
    log = entry_log(entry, LOGGER)
    undo = ElectricityPricesUndoSteps()

    def removed() -> bool:
        """Whether the user removed the home that moves, but not its whole account."""
        return hass.config_entries.async_get_entry(entry.entry_id) is not None and subentry_id not in entry.subentries

    try:
        for unloading in (entry, new_entry):
            await _async_unload(hass, unloading)

        # Once more: unloading takes a while, and nothing must come between this and adding the subentries
        reason = "source_home_removed" if removed() else _check_holder(new_entry, target)
        if reason:
            await _async_take_back(hass, entry, new_entry, undo, subentry_id)
            return reason

        for new in new_subentries:
            hass.config_entries.async_add_subentry(new_entry, new)
        undo.subentries.append(partial(_remove_copies, hass, new_entry, ids))

        moved = move_registry_entries(hass, entry, new_entry, ids, prefixes)
        undo.entities, undo.devices = moved.entities, moved.devices

        await _async_set_up_target(hass, new_entry, subentry_id)
    except Exception:
        log.exception("Changing the price source failed, the home stays where it was")
        if not removed():
            back = await _async_take_back(hass, entry, new_entry, undo, subentry_id)
            return "source_change_failed" if back else "source_change_stopped"

    # Who removes the home that is moving wants to be rid of it, so nothing of it moves on
    if removed():
        await _async_drop_copies(hass, entry, new_entry, ids)
        return "source_home_removed"

    # What appeared while the home moved was not confirmed, and removing its home would take it along
    if _appeared(entry, subentry_id, ids) or (
        target.replaces and replaced and _appeared(new_entry, target.replaces, set(replaced.views))
    ):
        log.warning("A time-travel view or a battery was added while the home moved, the change is taken back")
        await _async_take_back(hass, entry, new_entry, undo, subentry_id)
        return "source_change_stopped"

    # Without a pause, so that the config entries are never saved with a part of this. A removed entry still has its
    # subentries, so whether it is there is asked of Home Assistant
    remains = hass.config_entries.async_get_entry(entry.entry_id) is not None
    for subentry in new_subentries if remains else ():
        # What the user removed meanwhile is gone already
        if subentry.subentry_id in entry.subentries:
            hass.config_entries.async_remove_subentry(entry, subentry.subentry_id)
    if target.replaces:
        _remove_replaced(hass, new_entry, target.replaces, subentry_id)
    settle_replaced_takeover(hass, new_entry, lost_old_entries)
    if remains:
        settle_replaced_takeover(hass, entry, [subentry_id])
        # Its setup also removes what the home and its views stored, which is of no use for the new source
        await hass.config_entries.async_setup(entry.entry_id)
    return None


async def _async_drop_copies(hass: HomeAssistant, source: ConfigEntry, target: ConfigEntry, ids: set[str]) -> None:
    """
    Remove what came along from a home that was removed while it moved, and set both entries up again.

    Removing the subentries at the target removes the registry entries that moved there with them.
    """
    if target.state is not ConfigEntryState.NOT_LOADED:
        await hass.config_entries.async_unload(target.entry_id)
    for subentry_id in ids & target.subentries.keys():
        hass.config_entries.async_remove_subentry(target, subentry_id)
    await hass.config_entries.async_setup(target.entry_id)
    await hass.config_entries.async_setup(source.entry_id)


def _remove_replaced(hass: HomeAssistant, entry: ConfigEntry, replaced: str, subentry_id: str) -> None:
    """
    Remove the home that gave way, with its views, and note on the one that moved that it did.

    The entry reloads for it, and Home Assistant removes the devices and entities.
    """
    for gone in (*(view.subentry_id for view in attached_to_home(entry, replaced)), replaced):
        if gone in entry.subentries:
            hass.config_entries.async_remove_subentry(entry, gone)
    moved = entry.subentries[subentry_id]
    data = {name: value for name, value in moved.data.items() if name != CONF_REPLACING}
    hass.config_entries.async_update_subentry(entry, moved, data={**data, CONF_REPLACED: replaced})


def _appeared(entry: ConfigEntry, subentry_id: str, known: set[str]) -> bool:
    """Return whether a home of the entry has a time-travel view beyond the known ones."""
    return subentry_id in entry.subentries and bool(
        {view.subentry_id for view in attached_to_home(entry, subentry_id)} - known
    )


def _old_entries_of(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> list[str]:
    """Return the entries of tibber_prices that a home was taken over from, itself or by replacing others."""
    if (home := entry.subentries.get(subentry_id)) is None:
        return []
    own = hass.config_entries.async_get_entry(subentry_id)
    return [*home.data.get(CONF_TOOK_OVER, ()), *([subentry_id] if own and own.domain == OLD_DOMAIN else [])]


def _remove_copies(hass: HomeAssistant, entry: ConfigEntry, ids: set[str]) -> bool:
    """
    Remove the subentries of a change that is taken back, unless one still has registry entries.

    Removing a subentry removes them. A view goes with its home, so then all of them stay, for the next start to sort out.
    """
    registered = (
        *er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id),
        *dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id),
    )
    if any(item.config_subentry_id in ids for item in registered):
        entry_log(entry, LOGGER).error("Not everything could be moved back; restart Home Assistant to finish")
        return False
    for subentry_id in ids & entry.subentries.keys():
        hass.config_entries.async_remove_subentry(entry, subentry_id)
    return True


def _with_data(subentry: ConfigSubentry, data: Mapping[str, Any]) -> ConfigSubentry:
    """Return the subentry with other data."""
    return ConfigSubentry(
        data=MappingProxyType(dict(data)),
        subentry_id=subentry.subentry_id,
        subentry_type=subentry.subentry_type,
        title=subentry.title,
        unique_id=subentry.unique_id,
    )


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
    if (
        subentry_id not in entry.subentries
        or home is None
        or not home.coordinator.last_update_success
        or home.coordinator.get_current_interval() is None
    ):
        msg = "The new source has no prices for the home"
        raise HomeAssistantError(msg)


async def _async_take_back(
    hass: HomeAssistant, source: ConfigEntry, target: ConfigEntry, undo: ElectricityPricesUndoSteps, subentry_id: str
) -> bool:
    """
    Take back the steps of a change and set both entries up again.

    Each step stands on its own, so that one that fails does not keep the old entry from being set up. The entities go
    back before the devices (see utils/registry_move.py).

    Returns:
        Whether the home is where it was, with nothing left at the target.

    """
    log = entry_log(source, LOGGER)

    async def attempt(step: Callable[[], Any]) -> bool:
        """Return whether the step did what it is there for."""
        try:
            result = step()
            if isawaitable(result):
                result = await result
        except Exception:
            log.exception("A step of taking the change back failed")
            return False
        # Removing the copies says when it kept them
        return result is not False

    if target.state is not ConfigEntryState.NOT_LOADED:
        await attempt(partial(hass.config_entries.async_unload, target.entry_id))
    complete = True
    for step in undo.entities:
        complete = await attempt(step) and complete
    # Moving a device removes the entities it leaves behind, so none moves while one of them could not go back
    for step in (*(undo.devices if complete else ()), *undo.subentries):
        complete = await attempt(step) and complete
    for entry in (target, source):
        set_up = (
            hass.config_entries.async_setup
            if entry.state is ConfigEntryState.NOT_LOADED
            else hass.config_entries.async_reload
        )
        await attempt(partial(set_up, entry.entry_id))
    return complete and subentry_id in source.subentries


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


def _attached_subentry(
    view: ConfigSubentry, old_key: str, home_id: str, key: str, *, drop: tuple[str, ...]
) -> ConfigSubentry:
    """Return a time-travel view or a battery for the new home, under the same ID."""
    unique_id = view.unique_id
    if unique_id is not None:
        unique_id = key + unique_id.removeprefix(old_key)
    data = {name: value for name, value in view.data.items() if name not in (CONF_HOME_KEY, *drop)}
    return ConfigSubentry(
        data=MappingProxyType(data | home_reference(home_id, key)),
        subentry_id=view.subentry_id,
        subentry_type=view.subentry_type,
        title=view.title,
        unique_id=unique_id,
    )
