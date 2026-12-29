"""The actions answer for the home whose device they are given, with two homes running."""

from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, home_subentry

CABIN = "01JTESTHOME2"


@pytest.fixture
async def two_homes(
    hass: HomeAssistant, config_entry: MockConfigEntry, tibber_viewer: dict[str, Any], mock_api: AsyncMock
) -> Any:
    """Set up an account with two homes and unload it afterwards."""
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=config_entry.unique_id,
        minor_version=config_entry.minor_version,
        data=dict(config_entry.data),
        subentries_data=[home_subentry(), home_subentry(subentry_id=CABIN, home_id="home-2", title="Cabin")],
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, "persistent_notification", {})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)


def _device_id(hass: HomeAssistant, entry: MockConfigEntry, subentry_id: str) -> str:
    [device] = [
        device
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if device.config_subentry_id == subentry_id
    ]
    return device.id


async def _call(hass: HomeAssistant, action: str, data: dict[str, Any]) -> dict[str, Any]:
    result = await hass.services.async_call(DOMAIN, action, data, blocking=True, return_response=True)
    assert result is not None
    return dict(result)


@pytest.mark.integration
@pytest.mark.parametrize(("subentry_id", "home_id"), [(TEST_HOME_SUBENTRY_ID, TEST_HOME_ID), (CABIN, "home-2")])
async def test_actions_answer_for_the_home_of_the_device(
    hass: HomeAssistant, two_homes: MockConfigEntry, subentry_id: str, home_id: str
) -> None:
    """Prices, planning and generated cards all belong to the selected home."""
    device_id = _device_id(hass, two_homes, subentry_id)
    midnight = dt_util.start_of_local_day()

    prices = await _call(
        hass,
        "get_price",
        {"device_id": device_id, "start_time": midnight, "end_time": midnight + timedelta(hours=1)},
    )
    block = await _call(hass, "find_cheapest_block", {"device_id": device_id, "duration": "01:00:00"})
    card = await _call(hass, "get_apexcharts_yaml", {"device_id": device_id, "day": "today"})

    assert prices["home_id"] == home_id
    assert block["home_id"] == home_id
    assert f'"device_id": "{device_id}"' in card["series"][0]["data_generator"]


@pytest.mark.integration
async def test_without_a_device_a_home_has_to_be_selected(hass: HomeAssistant, two_homes: MockConfigEntry) -> None:
    """Guessing one of two homes would plan with the wrong prices."""
    with pytest.raises(ServiceValidationError) as raised:
        await _call(hass, "find_cheapest_block", {"duration": "01:00:00"})

    assert raised.value.translation_key == "several_homes_no_device_id"


@pytest.mark.integration
async def test_refreshing_the_account_reaches_every_home(
    hass: HomeAssistant, two_homes: MockConfigEntry, tibber_viewer: dict[str, Any]
) -> None:
    """The action takes the account, and each home's own copy of it is new afterwards."""
    tibber_viewer["name"] = "New Name"
    tibber_viewer["login"] = "new@example.com"

    result = await _call(hass, "refresh_user_data", {"entry_id": two_homes.entry_id})

    assert result["success"] is True
    accounts = [home.coordinator.account for home in two_homes.runtime_data.homes.values()]
    assert [account.name for account in accounts] == ["new@example.com", "new@example.com"]


@pytest.mark.integration
async def test_refreshing_only_some_homes_is_no_success(hass: HomeAssistant, two_homes: MockConfigEntry) -> None:
    """The home whose request failed keeps its old copy, and the answer says so."""
    coordinator = two_homes.runtime_data.homes[CABIN].coordinator

    with patch.object(coordinator, "refresh_user_data", return_value=False):
        result = await _call(hass, "refresh_user_data", {})

    assert result["success"] is False
    assert "1 of 2 homes" in result["message"]


@pytest.mark.integration
async def test_a_home_without_prices_gives_an_answer(hass: HomeAssistant, two_homes: MockConfigEntry) -> None:
    """Its first update may have failed while the other home runs; a card still shows the home's own currency."""
    two_homes.runtime_data.homes[CABIN].coordinator.data = None
    cabin = two_homes.subentries[CABIN]
    home = {**cabin.data["home"], "currency": "NOK"}
    hass.config_entries.async_update_subentry(two_homes, cabin, data={**cabin.data, "home": home})
    device_id = _device_id(hass, two_homes, CABIN)

    with pytest.raises(ServiceValidationError) as raised:
        await _call(hass, "get_chartdata", {"device_id": device_id})
    assert raised.value.translation_key == "no_prices_yet"
    card = await _call(hass, "get_apexcharts_yaml", {"device_id": device_id})
    assert "øre/kWh" in str(card)
    assert "ct/kWh" not in str(card)
