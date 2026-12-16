"""Tests for when prices are fetched, and what happens when that fails."""

import base64
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
import logging
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.electricity_prices.const import DOMAIN, LOGGER
from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
from custom_components.electricity_prices.coordinator.price_store import ElectricityPricesPriceStore
from custom_components.electricity_prices.logic.clock import ElectricityPricesTimeShift
from custom_components.electricity_prices.sensor import ENTITY_DESCRIPTIONS, ElectricityPricesSensor
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .tibber import FakeTibber, cents_of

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
    assert float(hass.states.get(ENTITY_ID).state) == cents_of(datetime(2026, 12, 9, 7, 0, tzinfo=UTC))

    await _pass_time(hass, freezer, datetime(2026, 12, 9, 7, 15, 0, tzinfo=UTC))
    # Home Assistant fires clock-based listeners a fraction of a second late.
    freezer.tick(1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert float(hass.states.get(ENTITY_ID).state) == cents_of(datetime(2026, 12, 9, 7, 15, tzinfo=UTC))
    assert len(tibber.price_requests) == 1


@pytest.mark.usefixtures("init_integration")
async def test_known_prices_bridge_an_outage(
    hass: HomeAssistant, tibber: FakeTibber, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    """Tibber being away matters only once no price is known for now, and is logged once until then."""
    tibber.exception = TimeoutError()

    with caplog.at_level(logging.INFO, logger=LOGGER.name):
        await _pass_time(hass, freezer, datetime(2026, 12, 9, 22, 50, tzinfo=UTC))
        assert float(hass.states.get(ENTITY_ID).state) == cents_of(datetime(2026, 12, 9, 22, 45, tzinfo=UTC))
        assert caplog.text.count("Using the known prices") == 1

        await _pass_time(hass, freezer, datetime(2026, 12, 9, 23, 20, tzinfo=UTC))
    assert hass.states.get(ENTITY_ID).state == STATE_UNAVAILABLE

    tibber.exception = None
    await _pass_time(hass, freezer, datetime(2026, 12, 9, 23, 40, tzinfo=UTC))
    assert float(hass.states.get(ENTITY_ID).state) == cents_of(datetime(2026, 12, 9, 23, 30, tzinfo=UTC))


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


async def _shifted(
    hass: HomeAssistant, entry: MockConfigEntry, shift: ElectricityPricesTimeShift
) -> ElectricityPricesDataUpdateCoordinator:
    """Return a coordinator for the home of the entry that shows another time."""
    # Only the regular setup loads the channel's timezone, so this coordinator falls back to the default.
    await hass.config.async_set_time_zone("Europe/Berlin")
    coordinator = ElectricityPricesDataUpdateCoordinator(
        hass,
        entry,
        next(iter(entry.subentries.values())),
        entry.runtime_data.provider,
        ElectricityPricesPriceStore(hass, "another"),
        shift,
    )
    await coordinator.async_refresh()
    return coordinator


async def test_a_channel_can_show_another_time(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber: FakeTibber
) -> None:
    """A shifted clock moves the fetched range and the price shown, but not the wait between requests."""
    coordinator = await _shifted(hass, init_integration, ElectricityPricesTimeShift(days=1))

    cursor = base64.b64decode(tibber.price_requests[-1]["after"]).decode()
    assert cursor == "2026-12-06T00:00:00+01:00"
    sensor = ElectricityPricesSensor(coordinator, ENTITY_DESCRIPTIONS[0])
    assert sensor.native_value == cents_of(datetime(2026, 12, 8, 7, 0, tzinfo=UTC))

    tibber.has_prices = False
    coordinator.data = None
    await coordinator.async_refresh()
    requests = len(tibber.price_requests)
    await coordinator.async_refresh()
    assert len(tibber.price_requests) == requests


async def test_a_date_that_does_not_exist_makes_the_channel_unavailable(
    hass: HomeAssistant, init_integration: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """From midnight on 29 February a view of the year before has nothing to show, also between two updates."""
    freezer.move_to(datetime(2028, 2, 28, 22, 50, tzinfo=UTC))
    coordinator = await _shifted(hass, init_integration, ElectricityPricesTimeShift(years=1))
    assert coordinator.last_update_success
    stop = coordinator.async_start_clock()

    freezer.move_to(datetime(2028, 2, 28, 23, 0, 1, tzinfo=UTC))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    stop()

    assert not coordinator.last_update_success


async def test_the_time_stands_still_within_a_pass(
    hass: HomeAssistant, init_integration: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Whatever is computed after a pass began still sees the same day."""
    coordinator = next(iter(init_integration.runtime_data.coordinators.values()))
    before = coordinator.time.now()

    freezer.tick(60)

    assert coordinator.time.now() == before


@pytest.mark.usefixtures("init_integration")
async def test_prices_survive_a_restart_without_the_source(
    hass: HomeAssistant, config_entry: MockConfigEntry, tibber: FakeTibber
) -> None:
    """Known prices are used at once; complete ones cost no request."""
    shown = hass.states.get(ENTITY_ID).state
    tibber.exception = TimeoutError()

    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(ENTITY_ID).state == shown
    assert len(tibber.price_requests) == 1


async def test_outdated_prices_do_not_hide_that_the_source_is_away(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber: FakeTibber, freezer: FrozenDateTimeFactory
) -> None:
    """After some days without Home Assistant the stored prices no longer say anything about now."""
    await hass.config_entries.async_unload(init_integration.entry_id)
    freezer.tick(timedelta(days=3))
    tibber.exception = TimeoutError()

    await hass.config_entries.async_setup(init_integration.entry_id)

    assert init_integration.state is ConfigEntryState.SETUP_RETRY


async def test_stored_prices_go_with_the_home_and_the_entry(
    hass: HomeAssistant, init_integration: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Nothing about a home stays behind."""
    key = f"{DOMAIN}.{init_integration.entry_id}"
    subentry_id = next(iter(init_integration.subentries))
    assert len(hass_storage[key]["data"][subentry_id]) == 3 * 96

    hass.config_entries.async_remove_subentry(init_integration, subentry_id)
    await hass.async_block_till_done()
    assert hass_storage[key]["data"] == {}

    await hass.config_entries.async_remove(init_integration.entry_id)
    assert key not in hass_storage
