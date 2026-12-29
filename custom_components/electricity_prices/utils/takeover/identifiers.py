"""The unique IDs and device identifiers of the old integration, and what they become here."""

from typing import TYPE_CHECKING, Protocol

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.entity_utils.device import entity_unique_id
from homeassistant.helpers import device_registry as dr

if TYPE_CHECKING:
    from collections.abc import Iterable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.device_registry import DeviceEntry
    from homeassistant.helpers.entity_registry import RegistryEntry

OLD_DOMAIN = "tibber_prices"

# The old integration renames it when it sets up an entry, which it does not do for a disabled one
_RENAMED_KEYS = {"trend_change_in_minutes": "next_price_trend_change_in"}


class ElectricityPricesOldIds(Protocol):
    """What the IDs of an old home are made of: its config entry, or what is remembered of it."""

    @property
    def entry_id(self) -> str:
        """Return the ID of the entry."""
        ...

    @property
    def unique_id(self) -> str | None:
        """Return the unique ID of the entry, which names the account and the home."""
        ...


def account_of(entry: ConfigEntry) -> str | None:
    """Return the account an old entry belongs to, or None where its unique ID does not name one with the home."""
    home_id = entry.data.get("home_id")
    unique_id = entry.unique_id or ""
    if not home_id or not unique_id.endswith(f"_{home_id}"):
        return None
    return unique_id.removesuffix(f"_{home_id}") or None


def old_home_device(hass: HomeAssistant, entry: ConfigEntry) -> DeviceEntry | None:
    """Return the device of the home of an old entry, as long as it belongs to it."""
    identifier = (OLD_DOMAIN, entry.unique_id or entry.entry_id)
    return dr.async_get(hass).async_get_device_by_identifier(identifier, entry.entry_id)


def new_unique_ids(entry: ElectricityPricesOldIds, prefix: str, entities: Iterable[RegistryEntry]) -> dict[str, str]:
    """
    Return the unique ID each entity of an old entry gets here, by its registry ID.

    No two entities of a platform get the same one. An entity whose unique ID has another form than those of 1.1.0, or
    whose new one another entity has with more right, keeps its old one behind the prefix: it is nobody's any more, but
    it is still there.

    Args:
        entry: The old entry, or what is remembered of it.
        prefix: What the unique IDs of the home start with here.
        entities: Its registry entries.

    """
    # Until 0.41 numbers and switches had the unique ID of the entry in front, all others always its ID
    bases = [f"{entry.entry_id}_", f"{entry.unique_id}_"]

    def rank(entity: RegistryEntry) -> tuple[int, bool]:
        form = next((number for number, base in enumerate(bases) if entity.unique_id.startswith(base)), len(bases))
        return form, any(entity.unique_id.endswith(f"_{key}") for key in _RENAMED_KEYS)

    result: dict[str, str] = {}
    taken: set[tuple[str, str]] = set()
    for entity in sorted(entities, key=rank):
        base = next((base for base in bases if entity.unique_id.startswith(base)), None)
        unique_id = entity_unique_id(prefix, entity.unique_id)
        if base is not None:
            wanted = entity_unique_id(prefix, _renamed(entity.unique_id.removeprefix(base)))
            if (entity.domain, wanted) not in taken:
                unique_id = wanted
        taken.add((entity.domain, unique_id))
        result[entity.id] = unique_id
    return result


def _renamed(rest: str) -> str:
    """Return the key of an entity, behind the ID of its view if it has one, as 1.1.0 names it."""
    scope, separator, key = rest.partition("_") if rest not in _RENAMED_KEYS else ("", "", rest)
    if key in _RENAMED_KEYS:
        return f"{scope}{separator}{_RENAMED_KEYS[key]}"
    return rest


def new_identifiers(entry: ElectricityPricesOldIds, prefix: str, device: DeviceEntry) -> set[tuple[str, str]]:
    """Return the identifiers a device of an old entry gets here; those of other integrations stay."""

    def translate(value: str) -> str:
        if entry.unique_id and (value == entry.unique_id or value.startswith(f"{entry.unique_id}_")):
            return prefix + value.removeprefix(entry.unique_id)
        return entity_unique_id(prefix, value)

    return {
        (DOMAIN, translate(value)) if domain == OLD_DOMAIN else (domain, value) for domain, value in device.identifiers
    }
