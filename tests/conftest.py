"""Shared fixtures for the electricity_prices tests."""

from collections.abc import Generator
import logging

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.const import (
    CONF_CHANNEL_ID,
    CONF_PROVIDER,
    CONF_TIMEZONE,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
)
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import HomeAssistant

from .tibber import HOME_ID, NOW, USER_ID, FakeTibber


@pytest.fixture(autouse=True)
def fail_on_deprecation_report(caplog: pytest.LogCaptureFixture) -> Generator[None]:
    """Fail a test when Home Assistant logs a deprecation this integration caused."""
    yield
    reports = [
        message
        for record in [*caplog.get_records("setup"), *caplog.get_records("call")]
        if record.levelno >= logging.WARNING
        and DOMAIN in (message := record.getMessage())
        and message.startswith(("Detected that custom integration", "The deprecated"))
    ]
    assert not reports, "\n".join(reports)


@pytest.fixture
def tibber(aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory) -> FakeTibber:
    """Stand in for Tibber's API, on the morning of a normal day."""
    freezer.move_to(NOW)
    return FakeTibber(aioclient_mock)


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return a connected Tibber account with one home."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Tibber",
        unique_id=f"tibber_{USER_ID}",
        data={CONF_PROVIDER: "tibber", CONF_ACCESS_TOKEN: "test-token"},
        subentries_data=[
            ConfigSubentryData(
                data={CONF_CHANNEL_ID: HOME_ID, CONF_TIMEZONE: "Europe/Berlin"},
                subentry_type=SUBENTRY_TYPE_HOME,
                title="Cabin",
                unique_id=HOME_ID,
            )
        ],
    )


@pytest.fixture
async def init_integration(
    hass: HomeAssistant,
    tibber: FakeTibber,
    config_entry: MockConfigEntry,
) -> MockConfigEntry:
    """
    Set up the integration from a config entry.

    Returns:
        The config entry, now loaded.

    """
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
