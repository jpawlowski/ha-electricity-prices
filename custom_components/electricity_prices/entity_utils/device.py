"""
Device registry helpers for the Electricity Prices integration.

Single source of truth for the ``DeviceInfo`` of every Electricity Prices entity.
Sensors, binary sensors, numbers and switches all build their device through
:func:`build_device_info`, so all entities of an entry report exactly the same
device. Previously each platform carried its own copy of this logic and the
copies had drifted apart (different name composition, missing ``sw_version``).

Device model
------------
Home Assistant 2026.8 made a device belong to exactly one config entry and to
at most one config subentry, with identifiers scoped per config entry instead
of globally. See:
https://developers.home-assistant.io/blog/2026/07/21/device-registry-single-config-entry/

Mapped onto this integration:

* One service device per config entry, its home.
* One additional service device per config subentry (a time-travel view). It
  carries its own identifier derived from the parent entry, so it can never
  merge with the parent device.

Registering subentry entities
-----------------------------
Building a subentry ``DeviceInfo`` is only half of it: the entity itself must
be handed to Home Assistant with the owning subentry, otherwise the device ends
up on the config entry and HA reports "devices that don't belong to a
sub-entry"::

    async_add_entities(entities, config_subentry_id=subentry.subentry_id)

That heading is not a fault report on its own: Home Assistant renders it for
every entry that owns devices *and* has subentries, so the parent entry's home
device belongs there and always will. Only a *view* device showing up under it
points at a missing ``config_subentry_id``.

Entity ``unique_id``s of subentry entities must likewise be scoped with
:func:`entity_unique_id`, or they collide with the parent entry's entities.
"""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import CONF_HOME, CONF_HOME_ID, DOMAIN, INTEGRATION_VERSION
from custom_components.electricity_prices.time_travel import is_headless
from custom_components.electricity_prices.utils.providers import get_provider
from custom_components.electricity_prices.utils.translations import get_home_type_translation
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
    from homeassistant.config_entries import ConfigEntry, ConfigSubentry

UNKNOWN_MODEL = "Unknown"

# Which timeline a device shows, and for a view whether it carries entities. `model`
# carries the home type and is the same for a home and its views, so this is what tells
# them apart - both on the device page and to the `view_id` device selector in
# services.yaml, which filters on it to offer views without also listing every home
# device.
#
# These are shown to the user on the device page, so they read as labels rather than as
# the slug a filter key invites. They must stay untranslated: a selector filter is
# static configuration and cannot follow the user's language. The Data Mode diagnostic
# sensor reports the same distinction in translated form.
#
# The headless marker matches the one in the view's name, rather than introducing a
# second spelling for the same idea.
LIVE_MODEL_ID = "Live"
VIEW_MODEL_ID = "Time-Travel View"
HEADLESS_VIEW_MODEL_ID = "Time-Travel View [headless]"

# Every model_id a view can carry. The `view_id` selector must offer all of them, so it
# lists this set rather than a single value - see services.yaml.
VIEW_MODEL_IDS = (VIEW_MODEL_ID, HEADLESS_VIEW_MODEL_ID)


def device_identifier(
    coordinator: ElectricityPricesDataUpdateCoordinator,
    subentry: ConfigSubentry | None = None,
) -> str:
    """
    Return the identifier that scopes a device (and its entities) to an entry.

    Args:
        coordinator: Coordinator owning the config entry.
        subentry: Optional config subentry. When given, the identifier is
            scoped to that subentry so it never collides with the parent
            entry's device.

    Returns:
        Identifier string, used both as device identifier and as prefix for
        entity unique IDs.

    """
    config_entry = coordinator.config_entry
    base = config_entry.unique_id or config_entry.entry_id
    if subentry is None:
        return base
    return f"{base}_{subentry.subentry_id}"


def entity_unique_id(base: str, key: str, subentry: ConfigSubentry | None = None) -> str:
    """
    Compose an entity unique ID, scoped to a subentry when there is one.

    Args:
        base: Prefix of the unique ID, the config entry ID.
        key: Entity description key.
        subentry: Time-travel subentry, or None for the live entry.

    Returns:
        Collision-free unique ID.

    """
    if subentry is not None:
        base = f"{base}_{subentry.subentry_id}"
    return f"{base}_{key}"


def build_device_info(
    coordinator: ElectricityPricesDataUpdateCoordinator,
    subentry: ConfigSubentry | None = None,
) -> DeviceInfo:
    """
    Build the ``DeviceInfo`` for an entity of this config entry or subentry.

    Args:
        coordinator: Coordinator owning the config entry.
        subentry: Optional config subentry the entity belongs to. Its device is
            separate from the parent entry's device, named after the subentry
            title, and reached through the home device, which setup registers
            before the platforms.

    Returns:
        DeviceInfo for a service device.

    """
    home_name, home_id, home_type = resolve_home_identity(coordinator.config_entry)

    provider = get_provider(coordinator.config_entry)
    language = coordinator.hass.config.language or "en"
    model = get_home_type_translation(home_type, language) if home_type else UNKNOWN_MODEL

    via_device_id: str | None = None
    if subentry is not None:
        home_name = subentry.title or home_name
        via_device_id = dr.async_get_device_id_by_identifier(
            coordinator.hass,
            (DOMAIN, device_identifier(coordinator)),
            config_entry_id=coordinator.config_entry.entry_id,
        )

    return DeviceInfo(
        entry_type=DeviceEntryType.SERVICE,
        identifiers={(DOMAIN, device_identifier(coordinator, subentry))},
        name=home_name,
        manufacturer=provider.name,
        model=model,
        model_id=_view_model_id(subentry) if subentry is not None else LIVE_MODEL_ID,
        serial_number=home_id or None,
        sw_version=INTEGRATION_VERSION,
        configuration_url=provider.url,
        via_device_id=via_device_id,
    )


def _view_model_id(subentry: ConfigSubentry) -> str:
    """Return the model_id for a view, distinguishing a headless one.

    A headless view is a materially different device: it carries diagnostics only, so
    nothing that reads entities can work against it. Saying so on the device page - and
    in the value a selector filters on - beats leaving it to be inferred from an entity
    count.
    """
    return HEADLESS_VIEW_MODEL_ID if is_headless(subentry) else VIEW_MODEL_ID


def home_display_name(config_entry: ConfigEntry) -> str:
    """
    Return the name a home's device carries, from the config entry alone.

    Same source as :func:`build_device_info`, reachable without a coordinator so the
    subentry config flow can name a view after the home rather than after the config
    entry title. Those two differ whenever the home has an app nickname: the entry
    title is the address, while the device shows the nickname. A view named from the
    entry title therefore did not match the home device it belongs to.

    Args:
        config_entry: The home's config entry.

    Returns:
        The home's display name. Falls back to the entry title for an entry that is
        not a home - which cannot own views, so this is defensive only.

    """
    if config_entry.data.get(CONF_HOME_ID):
        return resolve_home_identity(config_entry)[0]
    return config_entry.title


def resolve_home_identity(config_entry: ConfigEntry) -> tuple[str, str | None, str | None]:
    """Return the display name, home ID and home type of an entry, as the price source named them at setup."""
    home = config_entry.data.get(CONF_HOME) or {}
    home_id = config_entry.data.get(CONF_HOME_ID)
    name = home.get("name") or " ".join(part for part in (get_provider(config_entry).name, "Home", home_id) if part)
    return name, home_id, (home.get("details") or {}).get("home_type")
