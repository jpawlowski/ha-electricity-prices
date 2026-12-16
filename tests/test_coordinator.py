"""Tests for when prices are fetched, and what happens when that fails."""

import base64
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
import logging

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.electricity_prices.const import LOGGER
from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
from custom_components.electricity_prices.sensor import ENTITY_DESCRIPTIONS, ElectricityPricesSensor
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .tibber import FakeTibber, price_of

ENTITY_ID = "sensor.cabin_current_electricity_price"


async def _pass_time(hass: HomeAssistant, freezer: FrozenDateTimeFactory, until: datetime) -> None:
    """Let the clock run in minutes, so that every timer fires when it is due."""
    while (now := datetime.now(UTC)) < until:
        freezer.move_to(min(now + timedelta(minutes=1), until))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


@pytest.mark.usefixtures("init_integration")
async def test_prices_are_fetched_once_until_the_next_ones_are_published(
    hass: HomeAssistant, tibber: FakeTibber, freezer: FrozenDateTimeFactory
) -> None:
    """A complete day costs one request; from 13:00 market time on, tomorrow is asked for until it is there."""
    assert len(tibber.price_requests) == 1

    await _pass_time(hass, freezer, datetime(2026, 12, 9, 11, 59, tzinfo=UTC))
    assert len(tibber.price_requests) == 1

    await _pass_time(hass, freezer, datetime(2026, 12, 9, 12, 35, tzinfo=UTC))
    assert len(tibber.price_requests) in {3, 4}

    tibber.tomorrow_published = True
    await _pass_time(hass, freezer, datetime(2026, 12, 9, 12, 55, tzinfo=UTC))
    fetched = len(tibber.price_requests)
    await _pass_time(hass, freezer, datetime(2026, 12, 10, 0, 30, tzinfo=UTC))
    assert len(tibber.price_requests) == fetched


@pytest.mark.usefixtures("init_integration")
async def test_the_price_changes_on_the_quarter_hour(
    hass: HomeAssistant, tibber: FakeTibber, freezer: FrozenDateTimeFactory
) -> None:
    """The state follows the clock without a request."""
    assert float(hass.states.get(ENTITY_ID).state) == price_of(datetime(2026, 12, 9, 7, 0, tzinfo=UTC))

    await _pass_time(hass, freezer, datetime(2026, 12, 9, 7, 15, 0, tzinfo=UTC))
    # Home Assistant fires clock-based listeners a fraction of a second late.
    freezer.tick(1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert float(hass.states.get(ENTITY_ID).state) == price_of(datetime(2026, 12, 9, 7, 15, tzinfo=UTC))
    assert len(tibber.price_requests) == 1


@pytest.mark.usefixtures("init_integration")
async def test_known_prices_bridge_an_outage(
    hass: HomeAssistant, tibber: FakeTibber, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    """Tibber being away matters only once no price is known for now, and is logged once until then."""
    tibber.exception = TimeoutError()

    with caplog.at_level(logging.INFO, logger=LOGGER.name):
        await _pass_time(hass, freezer, datetime(2026, 12, 9, 22, 50, tzinfo=UTC))
        assert float(hass.states.get(ENTITY_ID).state) == price_of(datetime(2026, 12, 9, 22, 45, tzinfo=UTC))
        assert caplog.text.count("Using the known prices") == 1

        await _pass_time(hass, freezer, datetime(2026, 12, 9, 23, 20, tzinfo=UTC))
    assert hass.states.get(ENTITY_ID).state == STATE_UNAVAILABLE

    tibber.exception = None
    await _pass_time(hass, freezer, datetime(2026, 12, 9, 23, 40, tzinfo=UTC))
    assert float(hass.states.get(ENTITY_ID).state) == price_of(datetime(2026, 12, 9, 23, 30, tzinfo=UTC))


@pytest.mark.usefixtures("init_integration")
async def test_a_rate_limit_holds_back_the_next_request(
    hass: HomeAssistant, tibber: FakeTibber, freezer: FrozenDateTimeFactory
) -> None:
    """After a 429 the coordinator asks no sooner than Tibber wants it to."""
    tibber.status = HTTPStatus.TOO_MANY_REQUESTS
    tibber.headers = {"Retry-After": "3000"}

    await _pass_time(hass, freezer, datetime(2026, 12, 9, 12, 45, tzinfo=UTC))

    assert len(tibber.price_requests) == 2


@pytest.mark.usefixtures("init_integration")
async def test_a_rejected_token_starts_reauth(
    hass: HomeAssistant, tibber: FakeTibber, freezer: FrozenDateTimeFactory
) -> None:
    """Known prices do not hide that the token has to be replaced."""
    tibber.error_code = "UNAUTHENTICATED"

    await _pass_time(hass, freezer, datetime(2026, 12, 9, 12, 20, tzinfo=UTC))

    assert [flow["context"]["source"] for flow in hass.config_entries.flow.async_progress()] == [SOURCE_REAUTH]


async def test_a_contract_that_has_not_started_does_not_fail_the_setup(
    hass: HomeAssistant, config_entry: MockConfigEntry, tibber: FakeTibber, freezer: FrozenDateTimeFactory
) -> None:
    """Without prices the sensors are unknown, and Tibber is asked hourly instead of every quarter hour."""
    tibber.has_prices = False
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(ENTITY_ID).state == STATE_UNKNOWN

    await _pass_time(hass, freezer, datetime(2026, 12, 9, 10, 0, tzinfo=UTC))
    assert len(tibber.price_requests) == 3


async def test_setup_is_retried_while_tibber_is_unreachable(
    hass: HomeAssistant, config_entry: MockConfigEntry, tibber: FakeTibber
) -> None:
    """Without any known price the entry waits for Tibber."""
    tibber.exception = TimeoutError()
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_a_channel_can_run_on_its_own_clock(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber: FakeTibber
) -> None:
    """A shifted clock moves the fetched range and the price shown, but not the wait between requests."""
    # Only the regular setup loads the channel's timezone, so this coordinator falls back to the default.
    await hass.config.async_set_time_zone("Europe/Berlin")
    runtime_data = init_integration.runtime_data
    coordinator = ElectricityPricesDataUpdateCoordinator(
        hass,
        init_integration,
        next(iter(init_integration.subentries.values())),
        runtime_data.provider,
        clock=lambda: dt_util.utcnow() - timedelta(days=1),
    )
    await coordinator.async_refresh()

    cursor = base64.b64decode(tibber.price_requests[-1]["after"]).decode()
    assert cursor == "2026-12-06T00:00:00+01:00"
    sensor = ElectricityPricesSensor(coordinator, ENTITY_DESCRIPTIONS[0])
    assert sensor.native_value == price_of(datetime(2026, 12, 8, 7, 0, tzinfo=UTC))

    tibber.has_prices = False
    coordinator.data = None
    await coordinator.async_refresh()
    requests = len(tibber.price_requests)
    await coordinator.async_refresh()
    assert len(tibber.price_requests) == requests
