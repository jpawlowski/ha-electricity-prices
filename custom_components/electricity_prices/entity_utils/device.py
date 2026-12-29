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

* One service device per home, under the home's subentry.
* One additional service device per time-travel view, under the view's
  subentry. Its identifier extends that of its home, so the two never merge.

Registering subentry entities
-----------------------------
Building a subentry ``DeviceInfo`` is only half of it: the entity itself must
be handed to Home Assistant with the owning subentry, otherwise the device ends
up on the config entry and HA reports "devices that don't belong to a
sub-entry"::

    async_add_entities(entities, config_subentry_id=subentry.subentry_id)

Every device belongs to a subentry, so any device under that heading points at
a missing ``config_subentry_id``.

Entity ``unique_id``s of subentry entities must likewise be scoped with
:func:`entity_unique_id`, or those of a view collide with those of its home.
"""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import DOMAIN, INTEGRATION_VERSION
from custom_components.electricity_prices.time_travel import is_headless
from custom_components.electricity_prices.utils.translations import get_home_type_translation
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
    from homeassistant.config_entries import ConfigSubentry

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
    view: ConfigSubentry | None = None,
) -> str:
    """
    Return the identifier that scopes a device (and its entities) to a home.

    Args:
        coordinator: Coordinator of the home or of the view.
        view: Time-travel view. When given, the identifier is
            scoped to that view so it never collides with the home's device.

    Returns:
        Identifier string, used both as device identifier and as prefix for
        entity unique IDs.

    """
    base = coordinator.home_config.unique_id
    if view is None:
        return base
    return f"{base}_{view.subentry_id}"


def entity_unique_id(base: str, key: str, view: ConfigSubentry | None = None) -> str:
    """
    Compose an entity unique ID, scoped to a time-travel view when there is one.

    Args:
        base: What every unique ID of the home starts with (`home_config.unique_id`).
        key: Entity description key.
        view: Time-travel view, or None for the home itself.

    Returns:
        Collision-free unique ID.

    """
    if view is not None:
        base = f"{base}_{view.subentry_id}"
    return f"{base}_{key}"


def build_device_info(
    coordinator: ElectricityPricesDataUpdateCoordinator,
    view: ConfigSubentry | None = None,
) -> DeviceInfo:
    """
    Build the ``DeviceInfo`` for an entity of a home or view.

    Args:
        coordinator: Coordinator of the home or of the view.
        view: Time-travel view the entity belongs to. Its device is
            separate from the home's device, named after the subentry
            title, and reached through the home device, which setup registers
            before the platforms.

    Returns:
        DeviceInfo for a service device.

    """
    home_config = coordinator.home_config
    provider = home_config.provider
    home_type = home_config.home["details"].get("home_type")
    language = coordinator.hass.config.language or "en"
    model = get_home_type_translation(home_type, language) if home_type else UNKNOWN_MODEL

    via_device_id: str | None = None
    if view is not None:
        via_device_id = dr.async_get_device_id_by_identifier(
            coordinator.hass,
            (DOMAIN, device_identifier(coordinator)),
            config_entry_id=coordinator.config_entry.entry_id,
        )

    return DeviceInfo(
        entry_type=DeviceEntryType.SERVICE,
        identifiers={(DOMAIN, device_identifier(coordinator, view))},
        name=view.title if view is not None else home_config.title,
        manufacturer=provider.name,
        model=model,
        model_id=_view_model_id(view) if view is not None else LIVE_MODEL_ID,
        serial_number=home_config.home_id,
        sw_version=INTEGRATION_VERSION,
        configuration_url=provider.url,
        via_device_id=via_device_id,
    )


def _view_model_id(view: ConfigSubentry) -> str:
    """Return the model_id for a view, distinguishing a headless one.

    A headless view is a materially different device: it carries diagnostics only, so
    nothing that reads entities can work against it. Saying so on the device page - and
    in the value a selector filters on - beats leaving it to be inferred from an entity
    count.
    """
    return HEADLESS_VIEW_MODEL_ID if is_headless(view) else VIEW_MODEL_ID
