"""The settings and identity of a home have one place that knows where they are stored."""

from pathlib import Path
import re

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.api import ElectricityPricesTibberProvider
from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig
from homeassistant.core import HomeAssistant

INTEGRATION = Path(__file__).parents[1] / "custom_components" / "electricity_prices"

# Setup, migration and the flows write what is stored, and diagnostics show it as it is
STORAGE_CODE = ("__init__.py", "migrations.py", "diagnostics.py", "utils/home_config.py", "config_flow_handler/")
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
def test_a_changed_setting_shows_at_once(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """A home config kept by a coordinator follows the entry, whose options Home Assistant replaces."""
    config_entry.add_to_hass(hass)
    home_config = ElectricityPricesHomeConfig(config_entry)

    hass.config_entries.async_update_entry(config_entry, options={"extended_descriptions": True}, title="Cabin")

    assert dict(home_config.options) == {"extended_descriptions": True}
    assert home_config.title == "Cabin"
    assert home_config.home_id == config_entry.data["home_id"]
    assert home_config.home["name"] == config_entry.data["home"]["name"]
    assert home_config.provider is ElectricityPricesTibberProvider


@pytest.mark.unit
def test_an_entry_without_a_home_reads_as_empty() -> None:
    """Setup rejects such an entry, but the log prefix and the title are asked for before that."""
    home_config = ElectricityPricesHomeConfig(MockConfigEntry(domain=DOMAIN, data={}))

    assert home_config.home_id == ""
    assert home_config.home == {}
