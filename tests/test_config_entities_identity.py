"""The runtime setting entities build their unique IDs on account and home and sit on the home's device."""

from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.entity_utils.device import build_device_info
from custom_components.electricity_prices.number.core import ElectricityPricesConfigNumber
from custom_components.electricity_prices.number.definitions import NUMBER_ENTITY_DESCRIPTIONS
from custom_components.electricity_prices.switch.core import ElectricityPricesConfigSwitch
from custom_components.electricity_prices.switch.definitions import SWITCH_ENTITY_DESCRIPTIONS
from tests.conftest import TEST_HOME_ID, TEST_USER_ID, make_home_config

HOME_UNIQUE_ID = f"tibber_{TEST_USER_ID}_{TEST_HOME_ID}"
SUBENTRY_ID = "01JSUBENTRY"
HOME_DEVICE_ID = "home-device-id"

KEYS = [
    "best_price_flex_override",
    "best_price_min_distance_override",
    "best_price_min_period_length_override",
    "best_price_min_periods_override",
    "best_price_relaxation_attempts_override",
    "best_price_gap_count_override",
    "peak_price_flex_override",
    "peak_price_min_distance_override",
    "peak_price_min_period_length_override",
    "peak_price_min_periods_override",
    "peak_price_relaxation_attempts_override",
    "peak_price_gap_count_override",
    "best_price_enable_relaxation_override",
    "peak_price_enable_relaxation_override",
]


@pytest.fixture(autouse=True)
def home_device_lookup() -> Iterator[Mock]:
    """Answer the home device lookup a view device makes, without a device registry."""
    with patch(
        "custom_components.electricity_prices.entity_utils.device.dr.async_get_device_id_by_identifier",
        return_value=HOME_DEVICE_ID,
    ) as lookup:
        yield lookup


def _coordinator() -> Mock:
    coordinator = Mock()
    coordinator.hass.config.language = "en"
    coordinator.home_config = make_home_config(title="My House")
    coordinator.data = None
    coordinator.last_update_success = False
    return coordinator


def _subentry() -> Mock:
    subentry = Mock()
    subentry.subentry_id = SUBENTRY_ID
    subentry.title = "My House (7 days ago)"
    subentry.data = {}
    return subentry


def _entities(
    coordinator: Mock, subentry: Mock | None = None
) -> list[ElectricityPricesConfigNumber | ElectricityPricesConfigSwitch]:
    coordinator.view = subentry
    return [
        *(ElectricityPricesConfigNumber(coordinator, description) for description in NUMBER_ENTITY_DESCRIPTIONS),
        *(ElectricityPricesConfigSwitch(coordinator, description) for description in SWITCH_ENTITY_DESCRIPTIONS),
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("with_subentry", "prefix"),
    [
        pytest.param(False, f"{HOME_UNIQUE_ID}_", id="home"),
        pytest.param(True, f"{HOME_UNIQUE_ID}_01JSUBENTRY_", id="view"),
    ],
)
def test_unique_ids_are_built_on_account_and_home(with_subentry: bool, prefix: str) -> None:
    """Number and switch unique IDs name source, account and home, so they are the same after a new setup."""
    entities = _entities(_coordinator(), _subentry() if with_subentry else None)

    assert [entity.unique_id for entity in entities] == [f"{prefix}{key}" for key in KEYS]


@pytest.mark.unit
def test_live_entities_sit_on_the_home_device() -> None:
    """Every number and switch of a home reports the home device."""
    coordinator = _coordinator()

    for entity in _entities(coordinator):
        assert entity.device_info == build_device_info(coordinator)
        assert entity.device_info is not None
        assert entity.device_info["identifiers"] == {(DOMAIN, HOME_UNIQUE_ID)}


@pytest.mark.unit
def test_view_entities_sit_on_the_view_device() -> None:
    """Every number and switch of a view reports the view device, reached through the home device."""
    coordinator = _coordinator()
    subentry = _subentry()

    for entity in _entities(coordinator, subentry):
        assert entity.device_info is not None
        assert entity.device_info["identifiers"] == {(DOMAIN, f"{HOME_UNIQUE_ID}_{SUBENTRY_ID}")}
        assert entity.device_info["via_device_id"] == HOME_DEVICE_ID


@pytest.mark.unit
def test_settings_stay_available_without_price_data() -> None:
    """The settings stay changeable while the Tibber API is down."""
    for entity in _entities(_coordinator()):
        assert entity.available is True
