"""A home whose price is the same all day starts without the entities that would only ever show one value."""

from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.api.octopus_germany.tariff import (
    ElectricityPricesOctopusAgreement,
    parse_grid_fees,
    price_varies as tariff_varies,
)
from custom_components.electricity_prices.config_flow_handler.entity_check import check_relevant_entities_enabled
from custom_components.electricity_prices.const import CONF_OPTIONS, CONF_PRICE_COMPONENTS, DOMAIN
from custom_components.electricity_prices.entity_utils.constant_price import KEYS_WITHOUT_MEANING, MARKER
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .test_octopus_germany import (
    GO,
    QUARTER,
    TODAY,
    TOMORROW,
    OctopusServer,
    agreement,
    dynamic,
    fixed,
    grid_fee,
    malo,
    place,
    server,
)
from .test_octopus_germany_setup import _sign_in

__all__ = ["server"]

FIXED = fixed(25, 29.75)
ENABLED_WITH_A_CONSTANT_PRICE = {
    "average_price_tomorrow",
    "chart_metadata",
    "connection",
    "current_interval_price",
    "current_interval_price_base",
    "data_lifecycle_status",
    "estimated_annual_consumption",
    "grid_company",
    "tomorrow_data_available",
}

pytestmark = pytest.mark.freeze_time("2026-12-29T14:05:00+01:00")


async def _add_home(hass: HomeAssistant) -> ConfigEntry:
    result = await _sign_in(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": ["10000000001"]})
    await hass.async_block_till_done()
    return result["result"]


@pytest.fixture
async def fixed_home(hass: HomeAssistant, server: OctopusServer) -> AsyncIterator[ConfigEntry]:
    """A home with a fixed tariff."""
    server.accounts["A-1"] = [place(malo(agreement(FIXED)))]
    entry = await _add_home(hass)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)


def _entities(hass: HomeAssistant, entry: ConfigEntry) -> list[er.RegistryEntry]:
    return er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)


def _enabled(hass: HomeAssistant, entry: ConfigEntry) -> set[str | None]:
    return {entity.translation_key for entity in _entities(hass, entry) if entity.disabled_by is None}


def _marked(hass: HomeAssistant, entry: ConfigEntry) -> list[er.RegistryEntry]:
    return [entity for entity in _entities(hass, entry) if entity.options.get(DOMAIN, {}).get(MARKER)]


def _one(hass: HomeAssistant, entry: ConfigEntry, translation_key: str) -> er.RegistryEntry:
    [entity] = [entity for entity in _entities(hass, entry) if entity.translation_key == translation_key]
    return entity


@pytest.mark.integration
async def test_a_fixed_tariff_enables_only_what_says_something(hass: HomeAssistant, fixed_home: ConfigEntry) -> None:
    """The rest is disabled by the integration and marked as disabled for the constant price."""
    assert _enabled(hass, fixed_home) == ENABLED_WITH_A_CONSTANT_PRICE

    marked = _marked(hass, fixed_home)
    assert {entity.translation_key for entity in marked} <= KEYS_WITHOUT_MEANING
    assert all(entity.disabled_by is er.RegistryEntryDisabler.INTEGRATION for entity in marked)
    # What is disabled for everybody carries no mark.
    rating = _one(hass, fixed_home, "current_interval_price_rating")
    assert rating.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert rating not in marked


@pytest.mark.integration
async def test_the_settings_do_not_warn_about_what_is_disabled_for_the_constant_price(
    hass: HomeAssistant, fixed_home: ConfigEntry
) -> None:
    """Nothing is wrong with a level or a period that has nothing to show."""
    [home] = fixed_home.subentries

    for step in ("price_level", "best_price", "peak_price", "price_trend", "volatility"):
        assert check_relevant_entities_enabled(hass, home, step)[0], step


@pytest.mark.integration
async def test_a_tariff_by_time_of_day_disables_nothing(hass: HomeAssistant, server: OctopusServer) -> None:
    """Such a price has levels and periods."""
    server.accounts["A-1"] = [place(malo(agreement(GO)))]
    entry = await _add_home(hass)

    assert not _marked(hass, entry)
    assert {"current_interval_price_level", "next_avg_3h", "best_price_period"} <= _enabled(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.integration
async def test_a_new_tariff_enables_them_again_but_not_what_the_user_disabled(
    hass: HomeAssistant, server: OctopusServer, fixed_home: ConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Also after a restart; what everybody starts without stays disabled."""
    registry = er.async_get(hass)
    mine = _one(hass, fixed_home, "next_avg_3h").entity_id
    registry.async_update_entity(mine, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.config_entries.async_unload(fixed_home.entry_id)

    server.accounts["A-1"] = [place(malo(agreement(GO)))]
    freezer.tick(timedelta(days=2))
    server.now += timedelta(days=2)
    await hass.config_entries.async_setup(fixed_home.entry_id)
    await hass.async_block_till_done()

    enabled = _enabled(hass, fixed_home)
    assert {"current_interval_price_level", "next_avg_1h", "best_price_period"} <= enabled
    assert registry.async_get(mine).disabled_by is er.RegistryEntryDisabler.USER
    assert "current_interval_price_rating" not in enabled
    assert not [
        entity for entity in _marked(hass, fixed_home) if entity.disabled_by is not None and entity.entity_id != mine
    ]


@pytest.mark.integration
async def test_a_component_with_a_time_window_enables_them_again(hass: HomeAssistant, fixed_home: ConfigEntry) -> None:
    """A surcharge in the evening makes the price differ."""
    [subentry_id] = fixed_home.subentries
    subentry = fixed_home.subentries[subentry_id]
    options = dict(subentry.data[CONF_OPTIONS])
    options[CONF_PRICE_COMPONENTS] = [{"kind": "other", "value": 0.05, "windows": ["17:00-20:00"]}]

    hass.config_entries.async_update_subentry(fixed_home, subentry, data={**subentry.data, CONF_OPTIONS: options})
    await hass.async_block_till_done()
    await fixed_home.runtime_data.homes[subentry_id].coordinator.async_refresh()
    await hass.async_block_till_done()

    assert "next_avg_3h" in _enabled(hass, fixed_home)


@pytest.mark.integration
async def test_a_source_that_cannot_say_changes_nothing(
    hass: HomeAssistant, server: OctopusServer, fixed_home: ConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Grid fees that cannot be read say neither that the price varies nor that it does not."""
    before = _enabled(hass, fixed_home)
    await hass.config_entries.async_unload(fixed_home.entry_id)

    server.grid = lambda: {"data": None, "errors": [{"message": "down"}]}
    freezer.tick(timedelta(days=2))
    server.now += timedelta(days=2)
    await hass.config_entries.async_setup(fixed_home.entry_id)
    await hass.async_block_till_done()

    assert _enabled(hass, fixed_home) == before


@pytest.mark.integration
async def test_a_removed_home_comes_back_as_it_was(hass: HomeAssistant, server: OctopusServer) -> None:
    """Home Assistant remembers removed entities, disabled or not, under the same unique IDs."""
    server.accounts["A-1"] = [place(malo(agreement(FIXED)))]
    first = await _add_home(hass)
    registry = er.async_get(hass)
    level = _one(hass, first, "current_interval_price_level").entity_id
    registry.async_update_entity(level, disabled_by=None)
    await hass.config_entries.async_remove(first.entry_id)
    await hass.async_block_till_done()

    entry = await _add_home(hass)

    assert registry.async_get(level).disabled_by is None
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.integration
async def test_new_entities_disabled_by_the_user_are_not_marked(hass: HomeAssistant, server: OctopusServer) -> None:
    """The entry's own setting disables them all, and a change of tariff must not undo that."""
    server.accounts["A-1"] = [place(malo(agreement(FIXED)))]
    added = await _add_home(hass)
    data, subentries = dict(added.data), [subentry.as_dict() for subentry in added.subentries.values()]
    await hass.config_entries.async_remove(added.entry_id)
    er.async_get(hass).deleted_entities.clear()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        unique_id=added.unique_id,
        subentries_data=subentries,
        pref_disable_new_entities=True,
    )
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert _entities(hass, entry)
    assert not _enabled(hass, entry)
    assert not _marked(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)


def _one_price(first_day: datetime, days: int) -> list[dict[str, Any]]:
    """Quarter hours of whole days that all cost the same."""
    return [
        {
            "startsAt": (first_day + index * QUARTER).isoformat(),
            "total": 0.30,
            "energy": 0.30,
            "tax": 0.0,
            "level": "NORMAL",
        }
        for index in range(days * 96)
    ]


@pytest.mark.integration
async def test_an_unknown_source_is_judged_by_its_prices(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock, freezer: FrozenDateTimeFactory
) -> None:
    """Tibber does not say what kind of contract it is: three days of one price are constant, one other is not."""
    with patch("tests.conftest._intervals", _one_price):
        config_entry.add_to_hass(hass)
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
    assert "next_avg_3h" not in _enabled(hass, config_entry)
    assert _marked(hass, config_entry)

    # Two days on, the source delivers prices that differ.
    freezer.tick(timedelta(days=2))
    [home] = config_entry.runtime_data.homes.values()
    # The first refresh of a new day only turns the data over, the next one fetches.
    await home.coordinator.async_refresh()
    await home.coordinator.async_refresh()
    await hass.async_block_till_done()

    assert "next_avg_3h" in _enabled(hass, config_entry)
    await hass.config_entries.async_unload(config_entry.entry_id)


@pytest.mark.integration
async def test_without_prices_an_unknown_source_counts_as_varying(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock
) -> None:
    """Nothing says the price is constant while there is none."""
    with patch("tests.conftest._intervals", lambda *_: []):
        config_entry.add_to_hass(hass)
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()

    assert not _marked(hass, config_entry)
    await hass.config_entries.async_unload(config_entry.entry_id)


def _fees(*nodes: dict[str, Any]) -> dict:
    fees = parse_grid_fees(nodes)
    return {TODAY.date(): fees, TOMORROW.date(): fees}


def _tariff(*nodes: dict[str, Any]) -> list[ElectricityPricesOctopusAgreement]:
    return [ElectricityPricesOctopusAgreement(node) for node in nodes]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("agreements", "fees", "expected"),
    [
        pytest.param([agreement(FIXED)], {}, False, id="fixed"),
        pytest.param([agreement(GO)], {}, True, id="time-of-use"),
        pytest.param([dynamic([20.0] * 96)], {}, True, id="dynamic"),
        pytest.param([agreement(FIXED)], None, None, id="grid-fees-unknown"),
        pytest.param(
            [agreement(FIXED)],
            _fees(
                grid_fee("STANDARD", "00:00:00", "00:00:00", 8.0),
                grid_fee("HIGH", "17:00:00", "20:00:00", 12.0),
            ),
            True,
            id="module-3",
        ),
        pytest.param(
            [agreement(FIXED, validTo="2026-12-30T00:00:00+01:00"), agreement(GO, "2026-12-30T00:00:00+01:00", id=2)],
            {},
            True,
            id="by-time-of-day-from-tomorrow",
        ),
        pytest.param(
            [agreement(FIXED, validTo="2027-02-01T00:00:00+01:00"), agreement(GO, "2027-02-01T00:00:00+01:00", id=2)],
            {},
            False,
            id="by-time-of-day-next-month",
        ),
        pytest.param([agreement(FIXED, "2027-02-01T00:00:00+01:00")], {}, None, id="not-started"),
    ],
)
def test_what_octopus_says_about_its_tariffs(
    agreements: list[dict[str, Any]], fees: dict | None, expected: bool | None
) -> None:
    """One rate without a window and no grid fee by time of day is one price."""
    assert tariff_varies(_tariff(*agreements), fees, TODAY + timedelta(hours=14)) is expected
