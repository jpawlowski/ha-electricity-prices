"""A home with exchange prices, from the setup to the actions, with the real flow, coordinator and pool."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api import ElectricityPricesApiClientAuthenticationError
from custom_components.electricity_prices.config_flow_handler import home_flow
from custom_components.electricity_prices.const import DOMAIN, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.coordinator.interval_pool.storage import async_remove_pool_storage
from custom_components.electricity_prices.logic.price.level import LEVEL_WINDOW
from custom_components.electricity_prices.time_travel import subentry_storage_id
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .fees_question import answer_fees, enter_components
from .test_smard import serve_smard

BERLIN = ZoneInfo("Europe/Berlin")
FIRST_DAY = datetime(2026, 12, 23, tzinfo=BERLIN)
PRICE = "sensor.germany_and_luxembourg_current_electricity_price"
SUPPLIER = [{"kind": "margin", "name": "My supplier", "value": 0.05, "vat": True}]
GRID = [
    {"kind": "grid_fee", "value": 0.1, "vat": True},
    {"kind": "grid_fee", "value": 0.02, "vat": True, "windows": ["0:00-6:00"]},
    {"kind": "grid_fee", "value": 0.2, "vat": True, "windows": ["12:00-13:00"], "months": ["10", "11", "12"]},
]
VAT = {"kind": "vat", "value": 19}

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]


async def _connect(hass: HomeAssistant) -> dict[str, Any]:
    """Choose exchange prices, take the preselected zone and SMARD."""
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert list(result["menu_options"]) == ["tibber", "octopus_germany", "exchange"]
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zones"
    [zones] = result["data_schema"].schema
    assert zones.description == {"suggested_value": ["DE-LU"]}
    result = await flow.async_configure(result["flow_id"], {"homes": ["DE-LU"]})
    assert result["step_id"] == "exchange"
    [first, *_] = result["data_schema"].schema
    assert first.description == {"suggested_value": "smard"}
    return await answer_fees(flow, await flow.async_configure(result["flow_id"], {"service_1": "smard"}))


@pytest.fixture
async def entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> AsyncIterator[ConfigEntry]:
    """An account-less entry for DE-LU: 10 ct at the exchange all week, 5 ct from noon to 1 p.m. today."""
    today = 6 * 96
    prices = [100.0] * (7 * 96)
    prices[today + 48 : today + 52] = [50.0] * 4
    serve_smard(aioclient_mock, FIRST_DAY, list(prices))
    hass.config.country = "DE"

    result = await _connect(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Exchange prices"
    await hass.async_block_till_done()
    created = result["result"]
    assert created.state is ConfigEntryState.LOADED
    yield created
    await hass.config_entries.async_unload(created.entry_id)


async def _open(hass: HomeAssistant, entry: ConfigEntry, *pages: str) -> dict[str, Any]:
    """Open the menu of the price components, and a page of it."""
    [home] = entry.subentries
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": home}
    )
    for page in ("price_components", *pages):
        assert page in result["menu_options"]
        result = await subentries.async_configure(result["flow_id"], {"next_step_id": page})
    return dict(result)


def _price(hass: HomeAssistant) -> float:
    state = hass.states.get(PRICE)
    assert state is not None
    return float(state.state)


async def test_exchange_prices_get_a_level_and_name_their_origin(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Without price components, the price is that of the exchange; half the usual price is very cheap."""
    state = hass.states.get(PRICE)
    assert state is not None
    assert float(state.state) == 5.0
    assert "SMARD.de (CC BY 4.0)" in state.attributes["attribution"]

    levels = {
        entity.translation_key: hass.states.get(entity.entity_id)
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.translation_key in ("current_interval_price_level", "price_area_code")
    }
    level = levels["current_interval_price_level"]
    assert level is not None
    assert level.state == "very_cheap"
    data = entry.runtime_data.homes[next(iter(entry.subentries))].coordinator.data["priceInfo"]
    assert data[0]["startsAt"].astimezone(BERLIN) == datetime(2026, 12, 27, tzinfo=BERLIN), "history stays inside"
    assert all("level" in interval for interval in data)


async def test_price_components_apply_at_once_and_only_once(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Saving calculates again from the exchange price, without a request and however often it happens."""
    requests = aioclient_mock.call_count
    subentries = hass.config_entries.subentries
    for vat in (0, 19):
        await enter_components(hass, entry, supplier=SUPPLIER, taxes=[{"kind": "vat", "value": vat}])
        result = await _open(hass, entry, "grid_components")
        result = await subentries.async_configure(result["flow_id"], {"grid_components": GRID})
        assert result["type"] is FlowResultType.MENU
        await hass.async_block_till_done()

    # (5 ct + 5 ct + 20 ct in the high window) * 1.19
    assert _price(hass) == pytest.approx(35.7)
    assert aioclient_mock.call_count == requests
    state = hass.states.get(PRICE)
    assert state is not None
    assert state.attributes["energy_price"] == pytest.approx(5.0)
    assert state.attributes["tax"] == pytest.approx(30.7)

    midnight = datetime(2026, 12, 29, tzinfo=BERLIN)
    answer = await hass.services.async_call(
        DOMAIN,
        "get_price",
        {"start_time": midnight, "end_time": midnight + timedelta(minutes=15)},
        blocking=True,
        return_response=True,
    )
    assert answer is not None
    [interval] = answer["price_info"]
    # (10 ct + 5 ct + 2 ct in the low window) * 1.19
    assert interval["total"] == pytest.approx(0.2023)


def _shown(result: dict[str, Any], field: str) -> list[dict[str, Any]]:
    """Return a list the form shows."""
    [key] = [key for key in result["data_schema"].schema if key == field]
    return key.description["suggested_value"]


async def test_the_forms_start_with_the_components_of_the_country(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """What the supplier and the grid charge is for the user to enter; the price basis is said in the menu."""
    result = await _open(hass, entry, "grid_components")

    assert [(each["name"], each.get("value")) for each in _shown(result, "grid_components")] == [
        ("✏️ Grid fee", None),
        ("✏️ Konzessionsabgabe", None),
    ]
    [selector] = result["data_schema"].schema.values()
    assert selector.config["fields"]["vat"]["default"] is True, "a new entry shows the switch the way it counts"
    menu = await _open(hass, entry)
    assert menu["description_placeholders"]["included"] == "nothing beyond the exchange price"


async def test_the_form_shows_what_was_entered(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Amounts are entered, stored and shown in euro, also where the sensors show cents, and add up line by line."""
    await enter_components(hass, entry, supplier=SUPPLIER, taxes=[VAT])
    result = await _open(hass, entry, "grid_components")
    gross = {"kind": "other", "name": "Fee", "value": 0.0119, "vat": False}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"grid_components": [*GRID, gross]}
    )
    await hass.async_block_till_done()
    [home] = entry.subentries.values()
    stored = home.data["options"]["grid_components"]
    assert stored[1] == {"kind": "grid_fee", "value": 0.02, "vat": True, "windows": ["0:00-6:00"]}

    assert [
        (each["name"], each["value"]) for each in _shown(await _open(hass, entry, "grid_components"), "grid_components")
    ] == [
        ("Grid fee", 0.1),
        ("Grid fee, 0:00-6:00", 0.02),
        ("Grid fee, 12:00-13:00, October – December", 0.2),
        ("Fee", 0.0119),
    ]
    assert result["description_placeholders"]["example"].splitlines() == [
        "- Exchange prices: 0.05 €/kWh",
        "",
        "**🔌 Electricity Supplier**",
        "",
        "- My supplier: 0.05 €/kWh",
        "",
        "**🏠 Grid and Location**",
        "",
        "- Grid fee: 0.2 €/kWh",
        "- Fee (with VAT): 0.0119 €/kWh",
        "",
        "**🏛️ Taxes and Levies**",
        "",
        "- VAT (19 %): 0.057 €/kWh",
        "",
        "**= 0.3689 €/kWh**",
    ]


async def test_the_currency_display_does_not_change_what_an_entry_means(
    hass: HomeAssistant, entry: ConfigEntry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same form gives the same price, whether the sensors show cents or euro.

    So does the feed-in price, from the fixed payment the Energy dashboard counts, which is in euro already.
    """
    monkeypatch.setattr(home_flow, "async_suggest_feed_in_price", AsyncMock(return_value=0.0811))
    subentries = hass.config_entries.subentries
    seen = []
    for mode, factor in (("subunit", 100), ("base", 1)):
        [home] = entry.subentries.values()
        options = {**home.data["options"], "currency_display_mode": mode}
        options.pop("feed_in", None)
        hass.config_entries.async_update_subentry(entry, home, data={**home.data, "options": options})
        await hass.async_block_till_done()
        await enter_components(hass, entry, supplier=[{"kind": "margin", "value": 0.0205}])
        result = await _open(hass, entry, "grid_components")
        components = [{"kind": "grid_fee", "value": 0.0005}]
        result = await subentries.async_configure(result["flow_id"], {"grid_components": components})
        result = await subentries.async_configure(result["flow_id"], {"next_step_id": "reconfigure"})
        result = await subentries.async_configure(result["flow_id"], {"next_step_id": "feed_in"})
        assert result["description_placeholders"]["unit"] == "€/kWh"
        _, listed, *_ = result["data_schema"].schema
        payment = listed.description["suggested_value"]
        assert [(each["kind"], each["value"]) for each in payment] == [("fixed_energy", 0.0811)], mode
        await subentries.async_configure(result["flow_id"], {"enabled": True, "components": payment})
        await hass.async_block_till_done()

        [home] = entry.subentries.values()
        stored = home.data["options"]
        page = await _open(hass, entry, "grid_components")
        menu = await _open(hass, entry)
        feed_in = float(hass.states.get(PRICE.replace("current_electricity_price", "feed_in_price")).state)
        seen.append(
            (
                stored["grid_components"],
                stored["feed_in"]["components"],
                [each["value"] for each in _shown(page, "grid_components")],
                menu["description_placeholders"]["example"],
                round(_price(hass) / factor, 4),
                round(feed_in / factor, 4),
            )
        )

    assert seen[0] == seen[1]
    assert seen[0][2] == [0.0005]
    assert seen[0][3].endswith("**= 0.071 €/kWh**")
    assert seen[0][4:] == (0.071, 0.0811)


async def test_a_percentage_goes_through_the_form(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """What it refers to is stored with it."""
    components = [{"kind": "grid_fee", "value": 0.08}, {"kind": "percentage", "value": 7, "base": ["grid_fee"]}]
    await enter_components(hass, entry)
    result = await _open(hass, entry, "grid_components")
    await hass.config_entries.subentries.async_configure(result["flow_id"], {"grid_components": components})
    await hass.async_block_till_done()

    [home] = entry.subentries.values()
    assert home.data["options"]["grid_components"][1] == {
        "kind": "percentage",
        "value": 7,
        "base": ["grid_fee"],
        "vat": True,
    }
    assert _price(hass) == pytest.approx(5 + 8 * 1.07)


async def test_a_contract_that_bills_by_the_hour(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Every quarter hour costs the mean of its hour, also where an action asks for a part of it only."""
    today = 6 * 96
    prices = [100.0] * (7 * 96)
    prices[today + 48 : today + 52] = [40.0, 80.0, 120.0, 160.0]
    await hass.config_entries.async_unload(entry.entry_id)
    aioclient_mock.clear_requests()
    serve_smard(aioclient_mock, FIRST_DAY, list(prices))
    [subentry] = entry.subentries
    await async_remove_pool_storage(hass, subentry_storage_id(entry.entry_id, subentry))
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _price(hass) == pytest.approx(4.0)

    components = [
        {"kind": "grid_fee", "value": 0.01, "vat": False},
        {"kind": "grid_fee", "value": 0.03, "vat": False, "windows": ["12:30-13:00"]},
    ]
    await enter_components(hass, entry, grid=components)
    result = await _open(hass, entry, "supplier_components")
    await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"supplier_components": [], "hourly_billing": True}
    )
    await hass.async_block_till_done()
    assert _price(hass) == pytest.approx(10.0 + 1)
    assert "0.1 €" in (await _open(hass, entry))["description_placeholders"]["example"]

    answer = await hass.services.async_call(
        DOMAIN,
        "get_price",
        {
            "start_time": datetime(2026, 12, 29, 12, 15, tzinfo=BERLIN),
            "end_time": datetime(2026, 12, 29, 12, 45, tzinfo=BERLIN),
        },
        blocking=True,
        return_response=True,
    )
    assert answer is not None
    assert [round(each["total"], 6) for each in answer["price_info"]] == [0.11, 0.13]

    requests = aioclient_mock.call_count
    unpublished = {
        "start_time": datetime(2026, 12, 29, 23, 30, tzinfo=BERLIN),
        "end_time": datetime(2026, 12, 31, tzinfo=BERLIN),
    }
    await hass.services.async_call(DOMAIN, "get_price", unpublished, blocking=True, return_response=True)
    hourly = aioclient_mock.call_count - requests

    await enter_components(hass, entry, grid=components)
    assert _price(hass) == pytest.approx(4.0 + 1), "the quarter hours are still known"
    requests = aioclient_mock.call_count
    await hass.services.async_call(DOMAIN, "get_price", unpublished, blocking=True, return_response=True)
    assert aioclient_mock.call_count - requests == hourly, "billing by the hour needs no further request"


async def test_billing_by_the_hour_with_a_quarter_missing(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The hour has no price then, and its quarters are back as soon as the switch is off."""
    pool = entry.runtime_data.homes[next(iter(entry.subentries))].coordinator.interval_pool
    cached = pool.get_cached_sensor_data

    def without_a_quarter() -> list[dict[str, Any]]:
        return [each for each in cached() if not each["startsAt"].startswith("2026-12-29T12:45")]

    with patch.object(pool, "get_cached_sensor_data", without_a_quarter):
        for hourly, expected in ((True, "unknown"), (False, "5.0")):
            await enter_components(hass, entry, hourly=hourly)
            state = hass.states.get(PRICE)
            assert state is not None
            assert state.state == expected


async def test_a_mistake_keeps_the_form_open(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Nothing is stored, and what was entered is still there."""
    result = await _open(hass, entry, "grid_components")
    entered = [*GRID, {"kind": "grid_fee", "value": 0.01, "windows": ["5:00-7:00"]}]

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"grid_components": entered})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "overlapping_components"}
    assert _shown(result, "grid_components") == entered
    [home] = entry.subentries.values()
    assert "grid_components" not in home.data["options"]


async def test_a_reset_keeps_the_price_components(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """They describe a contract; there is no default to go back to."""
    await enter_components(hass, entry, supplier=SUPPLIER, grid=GRID, taxes=[VAT])
    result = await _open(hass, entry)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"next_step_id": "reconfigure"})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"next_step_id": "reset_to_defaults"}
    )
    await hass.config_entries.subentries.async_configure(result["flow_id"], {"confirm_reset": True})
    await hass.async_block_till_done()

    assert _price(hass) == pytest.approx(35.7)


async def test_the_source_is_set_up_only_once(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """There is no second account; another zone is another home."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "source_already_configured"

    result = dict(
        await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER}
        )
    )
    assert result["step_id"] == "zone"
    subentries = hass.config_entries.subentries
    result = await answer_fees(subentries, await subentries.async_configure(result["flow_id"], {"home_id": "AT"}))
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert [home.title for home in entry.subentries.values()] == ["Germany and Luxembourg", "Austria"]


async def test_reconfigure_offers_the_services(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """With the ones in use filled in."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )

    assert result["step_id"] == "reconfigure_exchange"
    [first, *_] = result["data_schema"].schema
    assert first.description == {"suggested_value": "smard"}


async def test_the_history_covers_72_hours_when_summer_time_begins(entry: ConfigEntry) -> None:
    """The three local days before 30 March 2026 have only 71 hours."""
    [home] = entry.runtime_data.homes.values()
    midnight = datetime(2026, 3, 30, tzinfo=BERLIN)

    earliest = midnight - home.coordinator.interval_pool._history  # noqa: SLF001 - Filling the pool for March would only repeat this.

    assert midnight.astimezone(UTC) - earliest.astimezone(UTC) >= LEVEL_WINDOW


async def test_settings_apply_even_when_the_source_rejects_the_login(
    hass: HomeAssistant, entry: ConfigEntry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next update starts the reauth; saving a setting must not depend on the source."""
    [home] = entry.runtime_data.homes.values()
    monkeypatch.setattr(
        home.coordinator.interval_pool,
        "async_fetch_history",
        AsyncMock(side_effect=ElectricityPricesApiClientAuthenticationError("revoked")),
    )
    await enter_components(hass, entry, supplier=SUPPLIER, grid=GRID, taxes=[VAT])

    assert _price(hass) == pytest.approx(35.7)
