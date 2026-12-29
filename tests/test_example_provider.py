"""
A second price source runs from its own class and the registration alone.

The example differs from Tibber wherever a source may: no login, no contract, hourly prices in UTC, no price level,
few home details. Whoever adds a source can read it as the smallest complete one.
"""

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Any, override

import aiohttp
import pytest

from custom_components.electricity_prices.api import (
    PROVIDERS,
    ElectricityPricesAccount,
    ElectricityPricesHome,
    ElectricityPricesInterval,
    ElectricityPricesPriceBasis,
    ElectricityPricesProvider,
    ElectricityPricesSourceProfile,
)
from custom_components.electricity_prices.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

HOUR = timedelta(hours=1)


class ElectricityPricesExampleProvider(ElectricityPricesProvider):
    """Day-ahead prices of one price area, free of charge and without login."""

    key = "example"
    name = "Example"
    url = "https://example.com"
    offers_zones = True
    home_details = frozenset({"price_area_code"})
    profile = ElectricityPricesSourceProfile(zones=frozenset({"DK1"}))

    @override
    @classmethod
    def price_basis(cls, country: str | None) -> ElectricityPricesPriceBasis:
        return ElectricityPricesPriceBasis()

    @override
    def __init__(
        self,
        credentials: Mapping[str, Any],
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        self.requests: list[tuple[datetime, datetime]] = []

    @override
    async def async_get_account(self) -> ElectricityPricesAccount:
        home = ElectricityPricesHome(
            id="DK1",
            name="Western Denmark",
            timezone="Europe/Copenhagen",
            country="DK",
            currency="DKK",
            details={"price_area_code": "DK1"},
        )
        return ElectricityPricesAccount(id="public", name="Public", homes=(home,))

    @override
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        first = dt_util.as_utc(start).replace(minute=0, second=0, microsecond=0)
        hours = int((dt_util.as_utc(end) - first) / HOUR)
        return [
            ElectricityPricesInterval(
                start=first + HOUR * step, end=first + HOUR * (step + 1), total=1.0 + (first + HOUR * step).hour / 10
            )
            for step in range(hours)
        ]


async def _set_up_example(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> ConfigEntry:
    """Register the example and add its home through the config flow."""
    monkeypatch.setitem(PROVIDERS, "example", ElectricityPricesExampleProvider)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == [
        "advisor",
        "tibber",
        "octopus_germany",
        "energy_charts",
        "entsoe",
        "nord_pool",
        "example",
    ]

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "example"})
    assert result["step_id"] == "example"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "zones"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": ["DK1"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-14T11:20:00+00:00")
async def test_the_example_is_set_up_and_shows_prices(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """The entry loads with the example's name, currency and price, on its device and in its attribution."""
    entry = await _set_up_example(hass, monkeypatch)

    assert entry.state is ConfigEntryState.LOADED
    assert entry.unique_id == "example_public"
    assert entry.data["provider"] == "example"

    entities = {
        entity.translation_key: entity.entity_id
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }
    # 12:20 in Copenhagen lies in the hour from 11:00 UTC: 1.0 + 11 / 10
    price = hass.states.get(entities["current_interval_price"])
    assert price is not None
    assert float(price.state) == pytest.approx(2.1)
    assert price.attributes["attribution"] == "Data provided by Example"
    connection = hass.states.get(entities["connection"])
    assert connection is not None
    assert connection.state == STATE_ON

    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, "example_public_DK1"), entry.entry_id)
    assert device is not None
    assert device.manufacturer == "Example"

    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-14T11:20:00+00:00")
async def test_only_the_details_the_example_knows_become_entities(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The price area is there; the meter and contract details the source never has are not."""
    entry = await _set_up_example(hass, monkeypatch)

    keys = {entity.translation_key for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}
    assert "price_area_code" in keys
    assert keys.isdisjoint({"grid_company", "subscription_status", "consumption_ean", "has_ventilation_system"})

    await hass.config_entries.async_unload(entry.entry_id)
