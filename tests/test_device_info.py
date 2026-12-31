"""
Unit tests for the shared device info builder.

Covers what the Home Assistant 2026.8 device registry model requires: one device per
config subentry, be it a home or a view, with identifiers scoped per entry.
"""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry
import yaml

from custom_components.electricity_prices.const import CONF_HEADLESS, DOMAIN, INTEGRATION_VERSION
from custom_components.electricity_prices.entity_utils.device import (
    HEADLESS_VIEW_MODEL_ID,
    LIVE_MODEL_ID,
    VIEW_MODEL_ID,
    build_device_info,
    device_identifier,
)
from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig
from homeassistant.config_entries import ConfigSubentryDataWithId
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import EntityDescription
from tests.conftest import TEST_HOME_SUBENTRY_ID, TEST_USER_ID, home_subentry, make_home_config

HOME_ID = "c70dcbe5-4485-4821-933d-a8a86452737b"
HOME_DEVICE_ID = "home-device-id"
INTEGRATION = Path(__file__).parents[1] / "custom_components" / DOMAIN
HOME_UNIQUE_ID = f"tibber_{TEST_USER_ID}_{HOME_ID}"
_real_lookup = dr.async_get_device_id_by_identifier


@pytest.fixture(autouse=True)
def home_device_lookup() -> Iterator[Mock]:
    """Answer the home device lookup a view device makes, without a device registry."""
    with patch(
        "custom_components.electricity_prices.entity_utils.device.dr.async_get_device_id_by_identifier",
        return_value=HOME_DEVICE_ID,
    ) as lookup:
        yield lookup


def _make_coordinator() -> Mock:
    """Build a coordinator mock with just enough surface for device.py."""
    coordinator = Mock()
    coordinator.config_entry = Mock(entry_id="01JENTRYID")
    coordinator.home_config = make_home_config(
        home_id=HOME_ID, title="My House", home={"name": "Name at the source", "details": {"home_type": "HOUSE"}}
    )
    coordinator.hass.config.language = "en"
    coordinator.view = None
    return coordinator


def _make_subentry(
    subentry_id: str = "01JSUBENTRY",
    title: str = "My House (7 days ago)",
    *,
    headless: bool = False,
) -> Mock:
    """Build a config subentry mock.

    `data` must be a real dict: device.py reads the headless flag out of it, and a
    Mock would answer every lookup with a truthy Mock.
    """
    subentry = Mock()
    subentry.subentry_id = subentry_id
    subentry.title = title
    subentry.data = {CONF_HEADLESS: headless}
    return subentry


@pytest.mark.unit
def test_home_is_named_as_the_user_calls_it() -> None:
    """The title of the home's subentry names the device, the stored home gives its model and serial number."""
    device_info = build_device_info(_make_coordinator())

    assert device_info.name == "My House"
    assert device_info.manufacturer == "Tibber"
    assert device_info.model == "House"
    assert device_info.serial_number == HOME_ID
    assert device_info.identifiers == {(DOMAIN, HOME_UNIQUE_ID)}
    assert device_info.sw_version == INTEGRATION_VERSION


@pytest.mark.unit
def test_a_home_of_unknown_type_still_gets_a_device() -> None:
    """A source that knows no home type leaves the model out."""
    coordinator = _make_coordinator()
    coordinator.home_config = make_home_config(home={"details": {}})

    assert build_device_info(coordinator).model is None


@pytest.mark.unit
def test_subentry_gets_its_own_device() -> None:
    """
    Test a config subentry produces a device separate from its parent entry.

    Scenario: Same coordinator, once without and once with a subentry.
    Expected: Different identifiers (HA 2026.8 scopes identifiers per entry)
        and the subentry device is named after the subentry title.
    """
    coordinator = _make_coordinator()
    subentry = _make_subentry()

    parent = build_device_info(coordinator)
    child = build_device_info(coordinator, subentry)

    assert parent.identifiers != child.identifiers
    assert child.identifiers == {(DOMAIN, f"{HOME_UNIQUE_ID}_01JSUBENTRY")}
    assert child.name == "My House (7 days ago)"
    # Everything else stays inherited from the parent home
    assert child.serial_number == parent.serial_number
    assert child.model == parent.model


@pytest.mark.unit
def test_model_id_states_which_timeline_a_device_shows() -> None:
    """Test model_id distinguishes a view from the home it belongs to.

    Scenario: Same coordinator, once without and once with a subentry.
    Expected: The view reads VIEW_MODEL_ID, the home reads LIVE_MODEL_ID.

    This is what the device selector of the blueprints filters on - `model` is
    the home type and identical for both, so it cannot tell them apart. If the marker
    stopped being set, the picker would silently offer nothing to choose.
    """
    coordinator = _make_coordinator()

    home = build_device_info(coordinator)
    view = build_device_info(coordinator, _make_subentry())
    headless = build_device_info(coordinator, _make_subentry(headless=True))

    assert home.model_id == LIVE_MODEL_ID
    assert view.model_id == VIEW_MODEL_ID
    # A headless view is a different kind of device: diagnostics only, so nothing
    # that reads entities can work against it.
    assert headless.model_id == HEADLESS_VIEW_MODEL_ID
    assert len({home.model_id, view.model_id, headless.model_id}) == 3


@pytest.mark.unit
def test_model_ids_read_as_labels_not_slugs() -> None:
    """Test both markers are presentable, since the device page shows them.

    They double as a selector filter key, which invites writing them as slugs - but
    that filter is the only reason they are untranslated, not a reason to make them
    look internal.
    """
    for marker in (LIVE_MODEL_ID, VIEW_MODEL_ID, HEADLESS_VIEW_MODEL_ID):
        assert marker == marker.strip()
        assert "_" not in marker, f"{marker!r} reads as a slug"
        assert marker[0].isupper(), f"{marker!r} is not capitalised"


@pytest.mark.unit
def test_actions_offer_homes_and_views_alike() -> None:
    """The device selector of every action lists homes and views, and only that of a battery's plan a battery too."""
    services = yaml.safe_load((INTEGRATION / "services.yaml").read_text(encoding="utf-8"))

    def device_fields(node: dict) -> list[dict]:
        found = []
        for key, value in (node.get("fields") or {}).items():
            if isinstance(value, dict) and "fields" in value:
                found.extend(device_fields(value))
            elif key == "device_id":
                found.append(value)
        return found

    offered = {name: [field["selector"] for field in device_fields(service)] for name, service in services.items()}

    # Refreshing the user data concerns the account, not one home; an appliance belongs to no home either
    for name in ("refresh_user_data", "record_appliance_run", "get_appliance_estimate", "forget_appliance_runs"):
        assert offered.pop(name) == [], name
    # What an automation remembers concerns no home
    assert offered.pop("get_automation_memory") == offered.pop("change_automation_memory") == []
    assert offered.pop("plan_battery") == [{"device": {"filter": [{"integration": DOMAIN}]}}]
    timelines = [
        {"integration": DOMAIN, "model_id": model_id}
        for model_id in (LIVE_MODEL_ID, VIEW_MODEL_ID, HEADLESS_VIEW_MODEL_ID)
    ]
    assert all(selectors == [{"device": {"filter": timelines}}] for selectors in offered.values()), offered


@pytest.mark.unit
def test_the_card_editor_offers_homes_and_views_alike() -> None:
    """The markers are repeated in the cards, which cannot read them from here."""
    editor = (INTEGRATION / "frontend/cards/config.js").read_text(encoding="utf-8")
    markers = ", ".join(f'"{model_id}"' for model_id in (LIVE_MODEL_ID, VIEW_MODEL_ID, HEADLESS_VIEW_MODEL_ID))

    assert f"filter: [{markers}].map(" in editor


@pytest.mark.unit
def test_blueprints_offer_homes_only() -> None:
    """An appliance runs now, so its blueprint filters on the marker of a home, which lives in another file."""
    selector = f"model_id: {LIVE_MODEL_ID}\n"
    blueprints = [
        text
        for file in (INTEGRATION / "blueprints").rglob("*.yaml")
        if "home_device:" in (text := file.read_text(encoding="utf-8"))
    ]

    assert blueprints
    assert all(selector in text for text in blueprints)


@pytest.mark.unit
def test_device_identifier_scopes_unique_ids() -> None:
    """
    Test device_identifier() is usable as a unique_id prefix.

    Scenario: Parent entry and subentry ask for their identifier.
    Expected: The subentry identifier extends the parent's, so entity unique
        IDs built from it cannot collide.
    """
    coordinator = _make_coordinator()
    subentry = _make_subentry()

    parent_id = device_identifier(coordinator)
    child_id = device_identifier(coordinator, subentry)

    assert parent_id == HOME_UNIQUE_ID
    assert child_id.startswith(f"{parent_id}_")
    assert child_id != parent_id


@pytest.mark.unit
def test_all_platforms_share_one_device() -> None:
    """
    Test sensor, number and switch entities report the same device.

    Scenario: The three entity base classes build their device info for the
        same coordinator.
    Expected: Identical DeviceInfo - they must not create competing devices or
        overwrite each other's device name in the registry.
    """
    from custom_components.electricity_prices.entity import ElectricityPricesEntity  # noqa: PLC0415
    from custom_components.electricity_prices.number.core import ElectricityPricesConfigNumber  # noqa: PLC0415
    from custom_components.electricity_prices.number.definitions import NUMBER_ENTITY_DESCRIPTIONS  # noqa: PLC0415
    from custom_components.electricity_prices.switch.core import ElectricityPricesConfigSwitch  # noqa: PLC0415
    from custom_components.electricity_prices.switch.definitions import SWITCH_ENTITY_DESCRIPTIONS  # noqa: PLC0415

    coordinator = _make_coordinator()

    number = ElectricityPricesConfigNumber(coordinator, NUMBER_ENTITY_DESCRIPTIONS[0])
    switch = ElectricityPricesConfigSwitch(coordinator, SWITCH_ENTITY_DESCRIPTIONS[0])

    entity = ElectricityPricesEntity(coordinator, EntityDescription(key="sensor_like"))

    assert entity.device_info == number.device_info
    assert entity.device_info == switch.device_info
    assert entity.device_info == build_device_info(coordinator)


@pytest.mark.unit
def test_view_device_is_reached_through_its_home(home_device_lookup: Mock) -> None:
    """Test a view device links to the home device it belongs to.

    Scenario: Device info for the home and for one of its views.
    Expected: The view carries the home device's ID as via_device_id, looked up
        by the home's identifier within the same config entry; the home has none.
    """
    coordinator = _make_coordinator()

    home = build_device_info(coordinator)
    view = build_device_info(coordinator, _make_subentry())

    assert view.via_device_id == HOME_DEVICE_ID
    assert home.via_device_id is None
    home_device_lookup.assert_called_once_with(coordinator.hass, (DOMAIN, HOME_UNIQUE_ID), config_entry_id="01JENTRYID")


@pytest.mark.integration
async def test_view_device_links_to_the_registered_home_device(hass: HomeAssistant) -> None:
    """Test the via link against Home Assistant's real device registry.

    Scenario: The home device is registered the way setup does it, then a view
        device is registered from its DeviceInfo under a subentry.
    Expected: The view device points at the home device, and both stay owned by
        the same config entry.
    """
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"tibber_{TEST_USER_ID}",
        data={"provider": "tibber"},
        subentries_data=[
            home_subentry(home_id=HOME_ID),
            ConfigSubentryDataWithId(
                data={CONF_HEADLESS: False},
                subentry_id="01JSUBENTRY",
                subentry_type="time_travel",
                title="My House (7 days ago)",
                unique_id=None,
            ),
        ],
    )
    entry.add_to_hass(hass)
    coordinator = _make_coordinator()
    coordinator.hass = hass
    coordinator.config_entry = entry
    coordinator.home_config = ElectricityPricesHomeConfig(entry, entry.subentries[TEST_HOME_SUBENTRY_ID])
    registry = dr.async_get(hass)

    with patch(
        "custom_components.electricity_prices.entity_utils.device.dr.async_get_device_id_by_identifier",
        wraps=_real_lookup,
    ):
        home = registry.async_get_or_create_from_info(
            config_entry_id=entry.entry_id,
            config_subentry_id=TEST_HOME_SUBENTRY_ID,
            device_info=build_device_info(coordinator),
        )
        view = registry.async_get_or_create_from_info(
            config_entry_id=entry.entry_id,
            config_subentry_id="01JSUBENTRY",
            device_info=build_device_info(coordinator, entry.subentries["01JSUBENTRY"]),
        )

    assert view.via_device_id == home.id
    assert view.id != home.id
    assert view.config_entry_id == home.config_entry_id == entry.entry_id
