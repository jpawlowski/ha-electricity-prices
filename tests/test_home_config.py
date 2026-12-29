"""The settings and identity of a home have one place that knows where they are stored."""

from pathlib import Path
import re
from unittest.mock import Mock

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.api import ElectricityPricesTibberProvider
from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.home_config import (
    ElectricityPricesHomeConfig,
    home_config_of_view,
    iter_home_configs,
)
from homeassistant.core import HomeAssistant
from tests.conftest import TEST_HOME_ID, home_subentry

INTEGRATION = Path(__file__).parents[1] / "custom_components" / "electricity_prices"

# Setup and the flows write what is stored, and diagnostics show it as it is; the takeover reads the entries of another
# integration
STORAGE_CODE = ("__init__.py", "diagnostics.py", "utils/home_config.py", "utils/takeover/", "config_flow_handler/")
DIRECT_READ = re.compile(r"entry\.options\b|entry\.data(\.get\(|\[)(\"home|CONF_HOME)")


@pytest.mark.unit
def test_only_storage_code_reads_a_homes_settings_from_the_entry() -> None:
    """Everything else goes through ElectricityPricesHomeConfig, so the settings can move."""
    direct = [
        f"{path}:{number}"
        for file in sorted(INTEGRATION.rglob("*.py"))
        if not (path := file.relative_to(INTEGRATION).as_posix()).startswith(STORAGE_CODE)
        for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), start=1)
        if DIRECT_READ.search(line)
    ]

    assert direct == []


@pytest.mark.unit
def test_a_changed_setting_shows_at_once(
    hass: HomeAssistant, config_entry: MockConfigEntry, home_config: ElectricityPricesHomeConfig
) -> None:
    """A home config kept by a coordinator follows the home's subentry, which Home Assistant changes in place."""
    config_entry.add_to_hass(hass)
    subentry = config_entry.subentries[home_config.subentry_id]

    hass.config_entries.async_update_subentry(
        config_entry, subentry, data={**subentry.data, "options": {"extended_descriptions": True}}, title="Cabin"
    )

    assert dict(home_config.options) == {"extended_descriptions": True}
    assert home_config.title == "Cabin"
    assert home_config.home_id == TEST_HOME_ID
    assert home_config.home["name"] == "Teststraße 1, Berlin"
    assert home_config.provider is ElectricityPricesTibberProvider
    assert home_config.unique_id == f"{config_entry.unique_id}_{TEST_HOME_ID}"


@pytest.mark.unit
def test_a_view_reads_its_own_home() -> None:
    """With several homes, a view belongs to the one it names; without it, to none."""
    cabin = home_subentry(subentry_id="01JTESTHOME2", home_id="home-2", title="Cabin")
    entry = MockConfigEntry(domain=DOMAIN, subentries_data=[home_subentry(), cabin])

    home_config = home_config_of_view(entry, Mock(data={"home_id": "home-2"}))

    assert [home.title for home in iter_home_configs(entry)] == ["Teststraße 1, Berlin", "Cabin"]
    assert home_config is not None
    assert home_config.subentry_id == "01JTESTHOME2"
    assert home_config_of_view(entry, Mock(data={"home_id": "gone"})) is None
