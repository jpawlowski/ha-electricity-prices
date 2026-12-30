"""
Finding what reads one of the few values that are other ones here than in tibber_prices.

Which entity an attribute belongs to shows where both stand together: in one template, or beside each other in a trigger,
a condition or a card. An attribute without any entity beside it may belong to each one named in the same place, and so
may one that is read through `trigger` or `this`, which stand for an entity named elsewhere.
"""

from collections.abc import Iterator, Mapping
import re
from typing import Any

from .findings import ElectricityPricesFinding, ElectricityPricesNewIds, ElectricityPricesReferenceKind as Kind

# By the end of the keys of the entities
RATING = "_price_rating"
MINUTES = ("_period_duration", "_phase_duration", "_remaining_minutes", "_in_minutes")
_STARTS_IN = "_price_next_in_minutes"

_ATTRIBUTE = re.compile(r"\b(?:level_(?:id|value)|(?:period_duration|phase_duration|remaining|next_in)_minutes)\b")
_ENTITY_ID = re.compile(r"(?<!\w)(?:sensor|binary_sensor|number|switch)\.[a-z0-9_]+")
# Such as trigger.to_state.attributes.level_id, this.attributes['level_id'] and state_attr(trigger.entity_id, 'level_id')
_THROUGH_VARIABLE = re.compile(
    r"(?<![\w.])(?:trigger|this)(?:\.\w+|\[\s*['\"]\w+['\"]\s*\])+(?:\s*[,(]\s*['\"]\w+['\"])?"
)


def find_changed_values(config: Any, ids: ElectricityPricesNewIds) -> Iterator[ElectricityPricesFinding]:
    """Yield what a configuration of nested dicts and lists reads of the entities that have another value here."""
    named: list[str] = []
    alone: list[str] = []
    certain: set[tuple[str, str]] = set()
    for text in _units(config):
        entity_ids = _ENTITY_ID.findall(text)
        # The ID of an entity may contain the name of an attribute
        text = _ENTITY_ID.sub("", text)
        for variable in _THROUGH_VARIABLE.findall(text):
            alone += _ATTRIBUTE.findall(variable)
        attributes = _ATTRIBUTE.findall(_THROUGH_VARIABLE.sub("", text))
        named += entity_ids
        if not entity_ids:
            alone += attributes
        for entity_id in entity_ids:
            for attribute in attributes:
                certain.add((entity_id, attribute))
                yield from _read(entity_id, attribute, ids, is_certain=True)
    for entity_id in dict.fromkeys(named):
        for attribute in alone:
            if (entity_id, attribute) not in certain:
                yield from _read(entity_id, attribute, ids, is_certain=False)
        if ids.has_old_times and ids.entities.get(entity_id, "").endswith(_STARTS_IN):
            yield ElectricityPricesFinding(Kind.NO_PERIOD, entity_id, None, entity_id=entity_id)


def _units(config: Any) -> Iterator[str]:
    """
    Yield the texts that belong together: a text that names an entity itself, and else what stands beside each other.

    Beside each other are the plain values of a dict, and those of the lists in it.
    """
    if isinstance(config, Mapping):
        beside: list[str] = []
        for value in config.values():
            for item in value if isinstance(value, (list, tuple)) else [value]:
                if isinstance(item, (Mapping, list, tuple)):
                    yield from _units(item)
                elif _ENTITY_ID.search(text := str(item)) and not _ENTITY_ID.fullmatch(text):
                    yield text
                else:
                    beside.append(text)
        yield "\n".join(beside)
    elif isinstance(config, (list, tuple)):
        for item in config:
            yield from _units(item)
    elif config is not None:
        yield str(config)


def _read(
    entity_id: str, attribute: str, ids: ElectricityPricesNewIds, *, is_certain: bool
) -> Iterator[ElectricityPricesFinding]:
    """Yield the finding if this attribute of this entity is another one here."""
    unique_id = ids.entities.get(entity_id, "")
    if unique_id.endswith(RATING) and attribute.startswith("level_"):
        kind = Kind.RENAMED_ATTRIBUTE if is_certain else Kind.MAYBE_RENAMED_ATTRIBUTE
        use = attribute.replace("level_", "rating_")
    elif unique_id.endswith(MINUTES) and attribute.endswith("_minutes") and ids.has_old_times:
        kind = Kind.MINUTES if is_certain else Kind.MAYBE_MINUTES
        use = attribute
    else:
        return
    yield ElectricityPricesFinding(kind, attribute, use, entity_id=entity_id)
