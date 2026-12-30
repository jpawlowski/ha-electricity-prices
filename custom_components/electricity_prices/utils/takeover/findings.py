"""What the search for things to change by hand finds, and how it is told."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum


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
    MAYBE_RENAMED_ATTRIBUTE = "maybe_renamed_attribute"
    """The same, where the entity is named elsewhere in the same place, so it may be another one's attribute."""
    MAYBE_MINUTES = "maybe_minutes"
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
    has_old_times: bool = True
    """Whether attributes for minutes held seconds and the time until a period was 0 without one, as in 1.1.0."""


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
    has_old_times: bool = True
