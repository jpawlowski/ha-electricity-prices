"""
What a user wrote that needs a change: in automations, scripts, dashboards and helpers kept by Home Assistant.

Entities and devices keep their IDs, so what names one goes on working. Two things do not: what names the integration
itself, such as its actions, cards, blueprints, event, color variables, and templates or filters that ask for its
entities; and what reads one of the few values that are other ones here than in 1.1.0.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
import re
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.home_config import iter_home_configs
from homeassistant.components.automation.const import DATA_COMPONENT as AUTOMATIONS
from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_STORAGE, ConfigNotFound
from homeassistant.components.script.const import DOMAIN as SCRIPT_DOMAIN
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .identifiers import OLD_DOMAIN, old_home_device

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

# What there is under the same name here. Everything else of the old integration has no counterpart.
ACTIONS = frozenset(
    {
        "debug_clear_tomorrow",
        "find_cheapest_block",
        "find_cheapest_hours",
        "find_cheapest_schedule",
        "find_most_expensive_block",
        "find_most_expensive_hours",
        "get_apexcharts_yaml",
        "get_chartdata",
        "get_dashboard_yaml",
        "get_price",
        "plan_charging",
        "refresh_user_data",
    }
)
BLUEPRINTS = frozenset(
    {
        "appliance_home_connect",
        "appliance_home_connect_alt",
        "appliance_home_connect_local",
        "appliance_smart_plug",
        "ev_charging",
        "heat_pump_price_level",
        "heat_pump_smart_boost",
        "home_battery",
        "laundry_day_pipeline",
        "water_heater",
    }
)
CARDS = frozenset({"chart-card", "energy-card", "forecast-card", "now-card", "outlook-feature"})
COLORS = frozenset({"cheap", "expensive", "normal", "very-cheap", "very-expensive"})

# The action of an account, which names its config entry; every other one names the device of a home or view
_ACCOUNT_ACTION = "refresh_user_data"
_ACTION_KEYS = ("action", "service", "perform_action")
_DATA_KEYS = ("data", "service_data", "data_template")
# Inputs of a blueprint that have another name here. The sensor is another one, too, which the user has to choose.
_RENAMED_INPUTS = {
    **dict.fromkeys((name for name in BLUEPRINTS if name.startswith("appliance_")), ("entry_id", "home_device")),
    **dict.fromkeys((name for name in BLUEPRINTS if name.startswith("heat_pump_")), ("price_sensor", "level_sensor")),
}

_BEFORE = r"(?<![\w./-])"
_ACTION = re.compile(rf"{_BEFORE}{OLD_DOMAIN}\.([a-z_]+)")
_BLUEPRINT = re.compile(rf"{_BEFORE}{OLD_DOMAIN}/([\w-]+)\.yaml")
_CARD = re.compile(r"custom:tibber-prices-([a-z-]+)")
_COLOR = re.compile(r"--tibber-prices-([a-z-]+?)-color")
_EVENT = re.compile(rf"{_BEFORE}{OLD_DOMAIN}_data_updated\b")
_TEMPLATE = re.compile(rf"integration_entities\(\s*(['\"]){OLD_DOMAIN}\1\s*\)")
_DOMAIN = re.compile(rf"^{OLD_DOMAIN}$|(?<=['\"]){OLD_DOMAIN}(?=['\"])")


# What some entities say in another way than 1.1.0 did, by the end of their keys
_RATING = "_price_rating"
_RATING_ATTRIBUTE = re.compile(r"\blevel_(id|value)\b")
_MINUTES = ("_period_duration", "_phase_duration", "_remaining_minutes", "_in_minutes")
_MINUTES_ATTRIBUTE = re.compile(r"\b(?:period_duration|phase_duration|remaining|next_in)_minutes\b")
_STARTS_IN = "_price_next_in_minutes"


class ElectricityPricesReferencePlace(StrEnum):
    """Where something is written."""

    AUTOMATION = "automation"
    SCRIPT = "script"
    DASHBOARD = "dashboard"
    HELPER = "helper"


class ElectricityPricesReferenceKind(StrEnum):
    """What of the old integration is named."""

    ACTION = "action"
    BLUEPRINT = "blueprint"
    CARD = "card"
    COLOR = "color"
    EVENT = "event"
    TEMPLATE = "template"
    DOMAIN = "domain"
    """The name of the integration alone, such as in the filter of a card or in JavaScript."""
    RENAMED_ATTRIBUTE = "renamed_attribute"
    """An attribute of an entity that has another name here."""
    MINUTES = "minutes"
    """An attribute in minutes that held seconds in 1.1.0."""
    NO_PERIOD = "no_period"
    """The time until a period starts, which is unknown without one and was 0 in 1.1.0."""


@dataclass(frozen=True, slots=True, order=True)
class ElectricityPricesFieldChange:
    """A field of an action or an input of a blueprint that has another name here."""

    old: str
    new: str
    value: str | None = None
    """What to enter, or None where the user has to choose."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesReference:
    """A place that names the old integration, and what to write there instead."""

    place: ElectricityPricesReferencePlace
    owner: str
    """The entity ID of an automation or script, the path of a dashboard, or the ID of the config entry of a helper."""
    owner_name: str
    kind: ElectricityPricesReferenceKind
    found: str
    use: str | None
    """What to write instead, or None where there is no counterpart."""
    fields: tuple[ElectricityPricesFieldChange, ...] = ()
    entity_id: str | None = None
    """The entity whose value is another one here."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesReferences:
    """What was found, and where nothing could be read."""

    found: tuple[ElectricityPricesReference, ...]
    unread: tuple[str, ...]
    """Entity IDs of disabled automations and scripts, and paths of dashboards kept in YAML."""


@dataclass(frozen=True, slots=True)
class ElectricityPricesFinding:
    """A name of the old integration, and what to write instead."""

    kind: ElectricityPricesReferenceKind
    found: str
    use: str | None
    fields: tuple[ElectricityPricesFieldChange, ...] = ()
    entity_id: str | None = None


@dataclass(frozen=True, slots=True)
class ElectricityPricesNewIds:
    """What to enter for the config entry of an old home: its device, and the entry of its account."""

    devices: Mapping[str, str]
    accounts: Mapping[str, str]
    entities: Mapping[str, str] = field(default_factory=dict)
    """The unique IDs, which end in the key, of the entities that have another value here, by their entity ID."""


async def async_find_references(hass: HomeAssistant) -> ElectricityPricesReferences:
    """
    Return what names the old integration, before homes are taken over as well as after.

    Dashboards in YAML, templates in the configuration, packages and themes are not searched, and Home Assistant does
    not load an automation or a script that is disabled as an entity. A value that changed is found where the entity ID
    is written in the same automation, script, dashboard or helper.
    """
    ids = _new_ids(hass)
    found: list[ElectricityPricesReference] = []
    unread: list[str] = []
    components = {
        ElectricityPricesReferencePlace.AUTOMATION: hass.data.get(AUTOMATIONS),
        ElectricityPricesReferencePlace.SCRIPT: hass.data.get(SCRIPT_DOMAIN),
    }
    for place, component in components.items():
        for entity in component.entities if component else ():
            name = str(entity.name or entity.entity_id)
            found += _describe(place, entity.entity_id, name, _config_of(entity), ids)
    unread += [
        entity.entity_id
        for entity in er.async_get(hass).entities.values()
        if entity.domain in ("automation", SCRIPT_DOMAIN) and entity.disabled
    ]

    dashboards = data.dashboards if (data := hass.data.get(LOVELACE_DATA)) else {}
    for path, dashboard in dashboards.items():
        name = path or "lovelace"
        if dashboard.mode != MODE_STORAGE:
            unread.append(name)
            continue
        try:
            config = await dashboard.async_load(force=False)
        except ConfigNotFound:
            # Home Assistant puts it together itself
            continue
        title = (dashboard.config or {}).get("title") or config.get("title") or name
        found += _describe(ElectricityPricesReferencePlace.DASHBOARD, name, str(title), config, ids)

    for entry in hass.config_entries.async_entries(include_ignore=False):
        if entry.domain not in (DOMAIN, OLD_DOMAIN):
            config = [entry.options, *(subentry.data for subentry in entry.subentries.values())]
            found += _describe(ElectricityPricesReferencePlace.HELPER, entry.entry_id, entry.title, config, ids)
    return ElectricityPricesReferences(found=tuple(found), unread=tuple(sorted(unread)))


def _config_of(entity: Any) -> Any:
    """
    Return what the user wrote for an automation or script.

    With a blueprint of the old integration that is only the choice of the blueprint and its inputs. Any other
    blueprint may be a copy the user made, so what came out of it counts too.
    """
    inputs, config = entity.raw_blueprint_inputs, entity.raw_config
    if inputs is None:
        return config
    if _BLUEPRINT.search(str(inputs.get("use_blueprint", {}).get("path"))):
        return inputs
    return [inputs, config]


def _new_ids(hass: HomeAssistant) -> ElectricityPricesNewIds:
    """Return the device and the account of every home, by the ID of its old entry, wherever the home is now."""
    device_ids: dict[str, str] = {}
    accounts: dict[str, str] = {}
    for entry in hass.config_entries.async_entries(OLD_DOMAIN, include_ignore=False):
        if device := old_home_device(hass, entry):
            device_ids[entry.entry_id] = device.id
    # The subentry of a home that was taken over has the ID of its old entry
    for entry in hass.config_entries.async_entries(DOMAIN):
        for home in iter_home_configs(entry):
            identifier = (DOMAIN, home.unique_id)
            if device := dr.async_get(hass).async_get_device_by_identifier(identifier, entry.entry_id):
                device_ids[home.subentry_id] = device.id
                accounts[home.subentry_id] = entry.entry_id
    entities = {
        entity.entity_id: entity.unique_id
        for entity in er.async_get(hass).entities.values()
        if entity.platform in (DOMAIN, OLD_DOMAIN) and entity.unique_id.endswith((_RATING, *_MINUTES))
    }
    return ElectricityPricesNewIds(device_ids, accounts, entities)


def _describe(
    place: ElectricityPricesReferencePlace, owner: str, name: str, config: Any, ids: ElectricityPricesNewIds
) -> list[ElectricityPricesReference]:
    """Return each different thing once that a configuration names, in the order it stands there."""
    findings = [*find_in_config(config, ids), *_find_changed_values("\n".join(_texts(config)), ids.entities)]
    return [
        ElectricityPricesReference(
            place=place,
            owner=owner,
            owner_name=name,
            kind=finding.kind,
            found=finding.found,
            use=finding.use,
            fields=finding.fields,
            entity_id=finding.entity_id,
        )
        for finding in dict.fromkeys(findings)
    ]


def _texts(config: Any) -> Iterator[str]:
    """Yield every key and value of a configuration."""
    if isinstance(config, Mapping):
        for key, value in config.items():
            yield str(key)
            yield from _texts(value)
    elif isinstance(config, (list, tuple)):
        for item in config:
            yield from _texts(item)
    elif config is not None:
        yield str(config)


def _find_changed_values(text: str, entities: Mapping[str, str]) -> Iterator[ElectricityPricesFinding]:
    """Yield what a text reads of the entities that have another value here."""
    kind = ElectricityPricesReferenceKind
    used = {
        entity_id: unique_id
        for entity_id, unique_id in entities.items()
        if entity_id in text and re.search(rf"(?<![\w]){re.escape(entity_id)}(?!\w)", text)
    }
    # The ID of an entity may contain the name of an attribute
    for entity_id in sorted(used, key=len, reverse=True):
        text = text.replace(entity_id, "")
    for entity_id, unique_id in used.items():
        if unique_id.endswith(_RATING):
            for match in _RATING_ATTRIBUTE.finditer(text):
                yield ElectricityPricesFinding(
                    kind.RENAMED_ATTRIBUTE, match[0], f"rating_{match[1]}", entity_id=entity_id
                )
        else:
            for match in _MINUTES_ATTRIBUTE.finditer(text):
                yield ElectricityPricesFinding(kind.MINUTES, match[0], match[0], entity_id=entity_id)
        if unique_id.endswith(_STARTS_IN):
            yield ElectricityPricesFinding(kind.NO_PERIOD, entity_id, None, entity_id=entity_id)


def find_in_config(config: Any, ids: ElectricityPricesNewIds) -> Iterator[ElectricityPricesFinding]:
    """Yield what a configuration of nested dicts and lists names of the old integration."""
    if isinstance(config, Mapping):
        done = set()
        for key in _ACTION_KEYS:
            if isinstance(name := config.get(key), str) and (match := _ACTION.fullmatch(name)):
                yield _action(match, _action_fields(match[1], config, ids))
                done.add(key)
        use = config.get("use_blueprint")
        if isinstance(use, Mapping) and (match := _BLUEPRINT.fullmatch(str(use.get("path")))):
            inputs = use.get("input") or {}
            yield _blueprint(match, _input_fields(match[1], inputs, ids))
            yield from find_in_config(inputs, ids)
            done.add("use_blueprint")
        for key, value in config.items():
            yield from _find_in_text(str(key), ids)
            if key not in done:
                yield from find_in_config(value, ids)
    elif isinstance(config, (list, tuple)):
        for item in config:
            yield from find_in_config(item, ids)
    elif isinstance(config, str):
        yield from _find_in_text(config, ids)


def _find_in_text(text: str, ids: ElectricityPricesNewIds) -> Iterator[ElectricityPricesFinding]:
    """Yield what a text names, which may be a whole template or a piece of JavaScript."""
    kind = ElectricityPricesReferenceKind
    # The home stands somewhere in the same text, if at all
    fields = tuple(
        ElectricityPricesFieldChange("entry_id", "device_id", device)
        for entry_id, device in ids.devices.items()
        if entry_id in text
    )
    for match in _ACTION.finditer(text):
        yield _action(match, fields)
    for match in _BLUEPRINT.finditer(text):
        yield _blueprint(match, ())
    for match in _CARD.finditer(text):
        use = f"custom:electricity-prices-{match[1]}" if match[1] in CARDS else None
        yield ElectricityPricesFinding(kind.CARD, match[0], use)
    for match in _COLOR.finditer(text):
        use = f"--electricity-prices-{match[1]}-color" if match[1] in COLORS else None
        yield ElectricityPricesFinding(kind.COLOR, match[0], use)
    for match in _EVENT.finditer(text):
        yield ElectricityPricesFinding(kind.EVENT, match[0], f"{DOMAIN}_data_updated")
    for match in _TEMPLATE.finditer(text):
        yield ElectricityPricesFinding(kind.TEMPLATE, match[0], match[0].replace(OLD_DOMAIN, DOMAIN))
    if _DOMAIN.search(_TEMPLATE.sub("", text)):
        yield ElectricityPricesFinding(kind.DOMAIN, OLD_DOMAIN, DOMAIN, fields)


def _action(match: re.Match[str], fields: tuple[ElectricityPricesFieldChange, ...]) -> ElectricityPricesFinding:
    """Return the finding of an action."""
    use = f"{DOMAIN}.{match[1]}" if match[1] in ACTIONS else None
    return ElectricityPricesFinding(ElectricityPricesReferenceKind.ACTION, match[0], use, fields)


def _blueprint(match: re.Match[str], fields: tuple[ElectricityPricesFieldChange, ...]) -> ElectricityPricesFinding:
    """Return the finding of a blueprint."""
    use = f"{DOMAIN}/{match[1]}.yaml" if match[1] in BLUEPRINTS else None
    return ElectricityPricesFinding(ElectricityPricesReferenceKind.BLUEPRINT, match[0], use, fields)


def _action_fields(
    action: str, call: Mapping[str, Any], ids: ElectricityPricesNewIds
) -> tuple[ElectricityPricesFieldChange, ...]:
    """Return the fields of an action call that name a home or a view, which one field does here."""
    data = {
        name: value
        for key in _DATA_KEYS
        if isinstance(fields := call.get(key), Mapping)
        for name, value in fields.items()
        if name in ("entry_id", "view_id") and value
    }
    if action == _ACCOUNT_ACTION:
        return tuple(
            ElectricityPricesFieldChange(name, name, ids.accounts.get(str(value))) for name, value in data.items()
        )
    # A view was named by its device, which stays the same; it says more than the home beside it
    device = data.get("view_id") or ids.devices.get(str(data.get("entry_id")))
    return tuple(ElectricityPricesFieldChange(name, "device_id", device) for name in data)


def _input_fields(
    blueprint: str, inputs: Mapping[str, Any], ids: ElectricityPricesNewIds
) -> tuple[ElectricityPricesFieldChange, ...]:
    """Return the inputs in use that have another name in the blueprint here."""
    old, new = _RENAMED_INPUTS.get(blueprint, ("", ""))
    if not inputs.get(old):
        return ()
    return (ElectricityPricesFieldChange(old, new, ids.devices.get(str(inputs[old]))),)
