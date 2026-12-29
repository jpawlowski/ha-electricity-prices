"""Config entries and registry entries as version 1.1.0 of tibber_prices writes them."""

from collections.abc import Mapping, Sequence
from typing import Any

from pytest_homeassistant.common import MockConfigEntry, load_json_object_fixture

from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler, ConfigSubentryDataWithId
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from tests.conftest import TEST_HOME, TEST_HOME_ID, TEST_TOKEN, TEST_USER_ID, TEST_VIEWER

OLD_DOMAIN = "tibber_prices"
OLD_ENTRY_ID = "01JOLDENTRY1"
VIEW_ID = "01JOLDVIEW1"
HOME_DEVICE_NAME = "Teststraße 1, BERLIN"


def old_options(**changes: Any) -> dict[str, Any]:
    """Return the options a new entry gets in 1.1.0."""
    return {**load_json_object_fixture("tibber_prices_options_1_1_0.json"), **changes}


def old_view(
    view_id: str = VIEW_ID, *, home_id: str = TEST_HOME_ID, user_id: str = TEST_USER_ID, days: int = -7
) -> ConfigSubentryDataWithId:
    """Return a time-travel view."""
    return ConfigSubentryDataWithId(
        subentry_id=view_id,
        subentry_type="time_travel",
        unique_id=f"{user_id}_{home_id}_hist_d{days}h0m0",
        title=f"{HOME_DEVICE_NAME} (7 days ago)",
        data={
            "virtual_time_offset_mode": "days",
            "virtual_time_offset_days": days,
            "virtual_time_offset_years": 0,
            "virtual_time_offset_hours": 0,
            "virtual_time_offset_minutes": 0,
            "headless": False,
            "realistic_tomorrow": True,
            "tomorrow_arrival_hour": 13,
        },
    )


def old_entry(
    entry_id: str = OLD_ENTRY_ID,
    *,
    home_id: str = TEST_HOME_ID,
    user_id: str = TEST_USER_ID,
    token: str = TEST_TOKEN,
    options: Mapping[str, Any] | None = None,
    views: Sequence[ConfigSubentryDataWithId] = (),
    version: tuple[int, int] = (1, 3),
    disabled_by: ConfigEntryDisabler | None = None,
) -> MockConfigEntry:
    """Return the entry of a home, not yet added to hass."""
    home = {**TEST_HOME, "id": home_id}
    return MockConfigEntry(
        domain=OLD_DOMAIN,
        entry_id=entry_id,
        title="Teststraße 1, Berlin",
        version=version[0],
        minor_version=version[1],
        unique_id=f"{user_id}_{home_id}",
        data={
            CONF_ACCESS_TOKEN: token,
            "home_id": home_id,
            "home_data": home,
            "homes": [home],
            "user_login": TEST_VIEWER["login"],
        },
        options=old_options() if options is None else dict(options),
        subentries_data=list(views),
        disabled_by=disabled_by,
    )


def register_device(
    hass: HomeAssistant, entry: ConfigEntry, view_id: str | None = None, sw_version: str = "1.1.0"
) -> dr.DeviceEntry:
    """Register the device of a home, or of a view of it."""
    suffix = f"_{view_id}" if view_id else ""
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        config_subentry_id=view_id,
        identifiers={(OLD_DOMAIN, f"{entry.unique_id}{suffix}")},
        name=entry.subentries[view_id].title if view_id else HOME_DEVICE_NAME,
        sw_version=sw_version,
    )


def register_entity(
    hass: HomeAssistant,
    entry: ConfigEntry,
    unique_id: str,
    *,
    domain: str = "sensor",
    device: dr.DeviceEntry | None = None,
) -> er.RegistryEntry:
    """Register an entity under the unique ID given."""
    return er.async_get(hass).async_get_or_create(
        domain,
        OLD_DOMAIN,
        unique_id,
        config_entry=entry,
        config_subentry_id=device.config_subentry_id if device else None,
        device_id=device.id if device else None,
    )
