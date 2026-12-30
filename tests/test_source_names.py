"""What a price source is called."""

import logging
from typing import TYPE_CHECKING

import pytest

from custom_components.electricity_prices.api import PROVIDERS
from custom_components.electricity_prices.utils.providers import source_name
from custom_components.electricity_prices.utils.translations import async_load_translations

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


async def test_a_brand_is_not_reported_as_a_missing_translation(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Brands have no translation on purpose; entities ask for the name with every update, which filled the log."""
    await async_load_translations(hass, "de")
    with caplog.at_level(logging.DEBUG, logger="custom_components.electricity_prices"):
        names = {key: source_name(provider, "de") for key, provider in PROVIDERS.items()}

    assert names["tibber"] == "Tibber"
    assert names["exchange"] == "Börsenpreise"
    assert "not found" not in caplog.text
