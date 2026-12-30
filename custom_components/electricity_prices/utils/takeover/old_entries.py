"""
The config entries of the old integration, and what they become here.

It has an entry for each home, with the settings of the home as its options and a subentry for each time-travel view.
Here the account is the entry, and homes and views are its subentries. The entry of the home gives its ID to the
subentry of the home, which is how a home that was taken over is recognised for good.
"""

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from awesomeversion import AwesomeVersion, AwesomeVersionException

from custom_components.electricity_prices.api import ElectricityPricesTibberProvider
from custom_components.electricity_prices.api.tibber.provider import parse_home
from custom_components.electricity_prices.const import (
    CONF_CURRENCY_DISPLAY_MODE,
    CONF_HOME,
    CONF_OPTIONS,
    CONF_PRICE_TREND_MIN_PRICE_CHANGE,
    CONF_PRICE_TREND_MIN_PRICE_CHANGE_STRONGLY,
    CONF_TOOK_OVER,
    DISPLAY_MODE_SUBUNIT,
    DOMAIN,
    MAX_PRICE_TREND_MIN_PRICE_CHANGE,
    MAX_PRICE_TREND_MIN_PRICE_CHANGE_STRONGLY,
    SUBENTRY_TYPE_HOME,
    get_default_options,
)
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from custom_components.electricity_prices.utils.home_config import home_reference, iter_home_configs
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .identifiers import OLD_DOMAIN, account_of, new_identifiers, new_unique_ids, old_home_device

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesHome
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

# The format of the entries this can read, which 1.1.0 writes
_VERSION = 1
_MINOR_VERSION = 3
_MIN_RELEASE = AwesomeVersion("1.1.0")


class ElectricityPricesOldHomeProblem(StrEnum):
    """Why a home cannot be taken over."""

    OUTDATED = "outdated"
    """An older version of the old integration wrote the entry, or set it up last."""
    TOO_NEW = "too_new"
    """A version of the old integration wrote the entry that this one does not know."""
    UNREADABLE = "unreadable"
    """The entry lacks something every entry has, or holds something no known version writes."""
    ALREADY_SET_UP = "already_set_up"
    """The home is set up here already, on its own."""
    IDS_TAKEN = "ids_taken"
    """Entities or devices here already have the unique IDs of this home."""
    ACCOUNT_DISABLED = "account_disabled"
    """The account is set up here, but disabled."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesOldHome:
    """A home as the old integration has it: one config entry."""

    entry: ConfigEntry
    name: str
    problem: ElectricityPricesOldHomeProblem | None = None

    @property
    def is_disabled(self) -> bool:
        """Return whether the user disabled it; here it would run, as a home cannot be disabled on its own."""
        return self.entry.disabled_by is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesOldAccount:
    """The homes of one account, which are taken over together."""

    account_id: str | None
    """None for entries that do not say which account they belong to."""
    name: str
    homes: tuple[ElectricityPricesOldHome, ...]
    target: ConfigEntry | None
    """The entry of this account here, if the user set it up already."""

    @property
    def unique_id(self) -> str:
        """Return the unique ID of the account's entry here."""
        return account_unique_id(self.account_id or "")

    @property
    def tokens(self) -> tuple[str, ...]:
        """
        Return the different access tokens of the account, those of running homes first.

        Every old entry keeps its own, and a new one was only entered where the user was asked for it.
        """
        entries = sorted(
            (home.entry for home in self.homes), key=lambda entry: entry.state is not ConfigEntryState.LOADED
        )
        return tuple(dict.fromkeys(token for entry in entries if (token := entry.data.get(CONF_ACCESS_TOKEN))))

    @property
    def can_be_taken_over(self) -> bool:
        """Return whether nothing is in the way of any home."""
        return self.account_id is not None and all(home.problem is None for home in self.homes)


def account_unique_id(account_id: str) -> str:
    """Return the unique ID an account has here."""
    return f"{ElectricityPricesTibberProvider.key}_{account_id}"


def home_prefix(entry: ConfigEntry) -> str:
    """Return what the unique IDs of the home of an old entry start with here."""
    return f"{account_unique_id(account_of(entry) or '')}_{entry.data['home_id']}"


def find_old_accounts(hass: HomeAssistant) -> list[ElectricityPricesOldAccount]:
    """Return the accounts of the old integration with the homes that are not taken over yet."""
    here = hass.config_entries.async_entries(DOMAIN)
    known = {subentry_id for entry in here for subentry_id in entry.subentries}
    # A home that replaced one which had been taken over remembers that
    known |= {old for entry in here for home in entry.subentries.values() for old in home.data.get(CONF_TOOK_OVER, ())}
    accounts: dict[str | None, list[ConfigEntry]] = {}
    for entry in hass.config_entries.async_entries(OLD_DOMAIN, include_ignore=False):
        if entry.entry_id not in known:
            accounts.setdefault(account_of(entry), []).append(entry)
    return [_describe_account(hass, account_id, entries) for account_id, entries in accounts.items()]


def _describe_account(
    hass: HomeAssistant, account_id: str | None, entries: list[ConfigEntry]
) -> ElectricityPricesOldAccount:
    """Return an account with what is in the way of each home."""
    target = None
    if account_id is not None:
        target = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, account_unique_id(account_id))
    logins = (entry.data.get("user_login") for entry in entries)
    return ElectricityPricesOldAccount(
        account_id=account_id,
        name=next((login for login in logins if login and login != "N/A"), ""),
        homes=tuple(
            ElectricityPricesOldHome(
                entry=entry,
                name=device_name(hass, entry) or entry.title,
                problem=_problem_of(hass, entry, target),
            )
            for entry in sorted(entries, key=lambda entry: entry.entry_id)
        ),
        target=target,
    )


def _problem_of(
    hass: HomeAssistant, entry: ConfigEntry, target: ConfigEntry | None
) -> ElectricityPricesOldHomeProblem | None:
    """Return why the home of an old entry cannot be taken over, or None if it can."""
    if problem := _format_problem(hass, entry):
        return problem
    if target is not None:
        if target.disabled_by is not None:
            return ElectricityPricesOldHomeProblem.ACCOUNT_DISABLED
        if any(home.home_id == entry.data["home_id"] for home in iter_home_configs(target)):
            return ElectricityPricesOldHomeProblem.ALREADY_SET_UP
    return ElectricityPricesOldHomeProblem.IDS_TAKEN if _has_taken_ids(hass, entry, target) else None


def _format_problem(hass: HomeAssistant, entry: ConfigEntry) -> ElectricityPricesOldHomeProblem | None:
    """Return what is wrong with an entry in itself."""
    version = (entry.version, entry.minor_version)
    if version > (_VERSION, _MINOR_VERSION):
        return ElectricityPricesOldHomeProblem.TOO_NEW
    if version < (_VERSION, _MINOR_VERSION) or _was_run_by_older_release(hass, entry):
        return ElectricityPricesOldHomeProblem.OUTDATED
    if (
        account_of(entry) is None
        or not isinstance(entry.data.get("home_data") or {}, Mapping)
        or any(subentry.subentry_type != SUBENTRY_TYPE_TIME_TRAVEL for subentry in entry.subentries.values())
    ):
        return ElectricityPricesOldHomeProblem.UNREADABLE
    return None


def _was_run_by_older_release(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Return whether the release that last set up the home, which its device names, is older than 1.1.0."""
    device = old_home_device(hass, entry)
    if device is None or not device.sw_version:
        return False
    try:
        return AwesomeVersion(device.sw_version) < _MIN_RELEASE
    except AwesomeVersionException:
        return False


def _has_taken_ids(hass: HomeAssistant, entry: ConfigEntry, target: ConfigEntry | None) -> bool:
    """Return whether something here has a unique ID or identifier the home would get."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    prefix = home_prefix(entry)
    old_entities = er.async_entries_for_config_entry(entities, entry.entry_id)
    unique_ids = new_unique_ids(entry, prefix, old_entities)
    return any(
        entities.async_get_entity_id(entity.domain, DOMAIN, unique_ids[entity.id]) for entity in old_entities
    ) or (
        target is not None
        and any(
            devices.async_get_device_by_identifier(identifier, target.entry_id)
            for device in dr.async_entries_for_config_entry(devices, entry.entry_id)
            for identifier in new_identifiers(entry, prefix, device)
        )
    )


def device_name(hass: HomeAssistant, entry: ConfigEntry) -> str | None:
    """Return the name of the home's device, which the names of its entities start with."""
    device = old_home_device(hass, entry)
    return device.name if device else None


def translate_home(
    entry: ConfigEntry, *, title: str | None = None, home: ElectricityPricesHome | None = None
) -> list[ConfigSubentry]:
    """
    Return the subentries an old entry becomes: the home, then its time-travel views.

    The home gets the ID of the entry, the views keep theirs.

    Args:
        entry: The old entry.
        title: What to call the home, or None for the name the price source gives it.
        home: The home as the price source describes it now, or None for how it did when the entry was created.

    """
    home_id = entry.data["home_id"]
    home = home or parse_home({**_stored_home(entry), "id": home_id})
    reference = home_reference(home_id, home_id)
    account_id = account_of(entry)
    return [
        ConfigSubentry(
            data=MappingProxyType(
                {
                    **reference,
                    CONF_HOME: home.as_dict(include_raw=False),
                    CONF_OPTIONS: translate_options(entry.options),
                }
            ),
            subentry_id=entry.entry_id,
            subentry_type=SUBENTRY_TYPE_HOME,
            title=title or home.name or entry.title,
            unique_id=home_id,
        ),
        *(
            ConfigSubentry(
                data=MappingProxyType({**view.data, **reference}),
                subentry_id=view.subentry_id,
                subentry_type=SUBENTRY_TYPE_TIME_TRAVEL,
                title=view.title,
                unique_id=view.unique_id and view.unique_id.removeprefix(f"{account_id}_"),
            )
            for view in sorted(entry.subentries.values(), key=lambda view: view.subentry_id)
        ),
    ]


def _stored_home(entry: ConfigEntry) -> Mapping[str, Any]:
    """Return what the old integration stored of Tibber's answer about the home."""
    if home := entry.data.get("home_data"):
        return home
    homes = entry.data.get("homes") or []
    return next((home for home in homes if home.get("id") == entry.data["home_id"]), {})


def translate_options(options: Mapping[str, Any]) -> dict[str, Any]:
    """
    Return the settings of a home from the options of its old entry.

    They have the same keys and sections. What this integration does not know is left out: the time offset, which became
    a view of its own, and what older versions left behind. A setting that is missing stays missing, because both
    integrations read the same default for it.
    """
    known = get_default_options(None)
    result: dict[str, Any] = {}
    for key, value in options.items():
        if key not in known:
            continue
        if isinstance(known[key], dict):
            result[key] = {name: deepcopy(item) for name, item in dict(value or {}).items() if name in known[key]}
        else:
            result[key] = deepcopy(value)

    # The old integration does both when it sets up an entry, which a disabled one may never have been since
    result.setdefault(CONF_CURRENCY_DISPLAY_MODE, DISPLAY_MODE_SUBUNIT)
    limits = {
        CONF_PRICE_TREND_MIN_PRICE_CHANGE: MAX_PRICE_TREND_MIN_PRICE_CHANGE,
        CONF_PRICE_TREND_MIN_PRICE_CHANGE_STRONGLY: MAX_PRICE_TREND_MIN_PRICE_CHANGE_STRONGLY,
    }
    if any((result.get(key) or 0) > limit for key, limit in limits.items()):
        result |= {key: round(result[key] / 100, 6) for key in limits if result.get(key)}
    return result
