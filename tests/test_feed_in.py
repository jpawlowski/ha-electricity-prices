"""What a household gets for feeding into the grid, from the model to entities and actions."""

from datetime import datetime, timedelta
import re
from types import MappingProxyType
from typing import Any
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.const import (
    CONF_HOME_ID,
    CONF_VIRTUAL_TIME_OFFSET_DAYS,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
)
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesFeedInModel,
)
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .test_energy_charts_setup import entry
from .test_octopus_germany import server
from .test_octopus_germany_setup import entry as octopus_entry

__all__ = ["entry", "octopus_entry", "server"]

BERLIN = ZoneInfo("Europe/Berlin")
NOON = datetime(2026, 12, 29, 12, tzinfo=BERLIN)
MIDNIGHT = datetime(2026, 12, 29, tzinfo=BERLIN)
AT_NOON = pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")


def _model(*components: dict[str, Any], **switches: bool) -> ElectricityPricesFeedInModel:
    return ElectricityPricesFeedInModel(
        components=tuple(map(ElectricityPricesComponent.from_dict, components)), **switches
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("components", "spot", "expected"),
    [
        pytest.param([], 0.08, 0.08, id="tibber-nl-2027-bare-exchange-price"),
        pytest.param([], -0.03, -0.03, id="negative"),
        pytest.param([{"kind": "vat", "value": 21}], 0.1, 0.121, id="with-vat"),
        pytest.param([{"kind": "margin", "value": 0.01}, {"kind": "bonus", "value": 0.02}], 0.1, 0.11, id="amounts"),
        pytest.param([{"kind": "markup", "value": -10}], 0.1, 0.09, id="nine-tenths"),
        pytest.param(
            [{"kind": "bonus", "value": 0.02}, {"kind": "percentage", "value": -7}],
            0.08,
            0.093,
            id="share-of-the-subtotal",
        ),
        pytest.param(
            [{"kind": "percentage", "value": -10}, {"kind": "fixed_energy", "value": 0.08, "vat": False}],
            0.1,
            0.072,
            id="share-of-the-fixed-payment",
        ),
        pytest.param(
            [{"kind": "grid_fee", "value": 0.01}, {"kind": "percentage", "value": 10, "base": ["grid_fee"]}],
            0.1,
            0.089,
            id="charge-on-a-deduction",
        ),
        pytest.param([{"kind": "fixed_energy", "value": 0.0778, "vat": False}], -0.5, 0.0778, id="eeg"),
        pytest.param(
            [{"kind": "fixed_energy", "value": 0.0778, "vat": False}], None, 0.0778, id="eeg-without-exchange"
        ),
        pytest.param([], None, None, id="nothing-known"),
    ],
)
def test_what_a_kilowatt_hour_brings(components: list[dict[str, Any]], spot: float | None, expected: float) -> None:
    """The exchange price or a fixed payment, plus bonuses, minus deductions."""
    assert _model(*components).price(NOON, spot) == (None if expected is None else pytest.approx(expected))


@pytest.mark.unit
def test_negative_exchange_prices_can_stop_the_payment() -> None:
    """§ 51 EEG pays nothing then, also with a fixed payment; other contracts only never charge for it."""
    fixed = {"kind": "fixed_energy", "value": 0.0778, "vat": False}
    assert _model(fixed, stops_when_negative=True).price(NOON, -0.01) == 0
    assert _model(fixed, stops_when_negative=True).price(NOON, 0.01) == 0.0778
    assert _model({"kind": "margin", "value": 0.02}, never_negative=True).price(NOON, 0.01) == 0


async def _save(hass: HomeAssistant, entry: ConfigEntry, **settings: Any) -> dict[str, Any]:
    """Fill in the feed-in page."""
    home = next(iter(entry.subentries))
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": home}
    )
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "feed_in"})
    result = await subentries.async_configure(result["flow_id"], settings)
    await hass.async_block_till_done()
    return dict(result)


def _states(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, str]:
    """Return the state of each entity that has to do with feeding in."""
    return {
        entity.translation_key: state.state
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.translation_key
        and ("feed_in" in entity.translation_key or entity.translation_key == "consumption_earns_money")
        and (state := hass.states.get(entity.entity_id))
    }


@pytest.mark.integration
@AT_NOON
async def test_the_entities_come_and_go_with_the_setting(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """5 ct at the exchange from noon to one, 10 ct otherwise; 6 ct are deducted, so feeding in costs 1 ct now."""
    assert _states(hass, entry) == {}

    result = await _save(hass, entry, enabled=True, components=[{"kind": "margin", "value": 6}])
    assert result["type"] is FlowResultType.MENU

    states = _states(hass, entry)
    assert {key: float(states[key]) for key in ("feed_in_price", "next_feed_in_price", "feed_in_difference")} == {
        "feed_in_price": -1.0,
        "next_feed_in_price": -1.0,
        "feed_in_difference": 6.0,
    }
    assert [float(states[f"{kind}_feed_in_price_today"]) for kind in ("lowest", "highest", "average")] == [
        -1.0,
        4.0,
        3.79,
    ]
    assert states["average_feed_in_price_tomorrow"] == "unknown"
    assert (states["feed_in_costs_money"], states["consumption_earns_money"]) == ("on", "off")
    assert "feed_in_price_base" not in states, "off by default"

    await _save(hass, entry, enabled=False)
    assert _states(hass, entry) == {}
    keys = {item.translation_key for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)}
    assert "feed_in_price" not in keys


@pytest.mark.integration
@AT_NOON
async def test_actions_can_look_for_the_feed_in_price(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The best hour to feed in is the most expensive one by that price; without one, or by level, the call fails."""
    call: dict[str, Any] = {
        "duration": {"hours": 1},
        "search_start": NOON,
        "search_end": NOON + timedelta(hours=2),
        "price_type": "feed_in",
    }

    async def find(action: str, **more: Any) -> dict[str, Any]:
        answer = await hass.services.async_call(DOMAIN, action, {**call, **more}, blocking=True, return_response=True)
        assert answer is not None
        return dict(answer)

    with pytest.raises(ServiceValidationError, match="no feed-in price"):
        await find("find_most_expensive_block")
    await _save(hass, entry, enabled=True, components=[{"kind": "bonus", "value": 1}])

    block = await find("find_most_expensive_block")
    assert (block["price_type"], block["window"]["price_mean"]) == ("feed_in", 11.0)
    assert datetime.fromisoformat(block["window"]["start"]) == NOON + timedelta(hours=1)
    hours = await find("find_cheapest_hours")
    assert (hours["price_type"], hours["schedule"]["price_mean"]) == ("feed_in", 6.0)
    later = await find(
        "find_cheapest_block", search_start=NOON + timedelta(hours=1), search_end=NOON + timedelta(hours=3)
    )
    assert later["price_comparison"]["start_now"]["price_mean"] == 6.0, "a run right now is compared by the same price"
    with pytest.raises(ServiceValidationError, match="Price levels"):
        await find("find_cheapest_block", max_price_level="cheap")

    chart: dict[str, Any] = {"day": ["today"], "price_source": "feed_in"}
    drawn = await hass.services.async_call(DOMAIN, "get_chartdata", chart, blocking=True, return_response=True)
    assert drawn is not None
    assert next(iter(drawn["data"]))["price_per_kwh"] == 0.11
    with pytest.raises(ServiceValidationError, match="price periods"):
        await hass.services.async_call(
            DOMAIN, "get_chartdata", {**chart, "period_filter": "best_price"}, blocking=True, return_response=True
        )

    answer = await hass.services.async_call(
        DOMAIN,
        "get_price",
        {"start_time": MIDNIGHT, "end_time": MIDNIGHT + timedelta(minutes=15)},
        blocking=True,
        return_response=True,
    )
    assert answer is not None
    [interval] = answer["price_info"]
    assert (interval["total"], interval["feed_in"]) == (0.1, 0.11)


@pytest.mark.integration
@AT_NOON
async def test_an_unfilled_fixed_payment_is_no_exchange_price(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The German list starts with one; a household with a fixed payment would get other values without noticing."""
    result = await _save(hass, entry, enabled=True, components=[{"kind": "fixed_energy"}])
    assert result["errors"] == {"base": "empty_fixed_price"}


@pytest.mark.integration
@AT_NOON
async def test_one_change_is_one_reload(
    hass: HomeAssistant, entry: ConfigEntry, monkeypatch: pytest.MonkeyPatch, aioclient_mock: AiohttpClientMocker
) -> None:
    """Every coordinator listens for changes, that of a view too, but only the entry decides which entities exist."""
    aioclient_mock.get(re.compile("https://www.smard.de/.*"), json={"timestamps": []})
    view = {CONF_HOME_ID: "DE-LU", CONF_VIRTUAL_TIME_OFFSET_DAYS: -1}
    hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data=MappingProxyType(view),
            subentry_type=SUBENTRY_TYPE_TIME_TRAVEL,
            title="Yesterday",
            unique_id="yesterday",
        ),
    )
    await hass.async_block_till_done()
    assert len(list(entry.runtime_data.homes_and_views())) == 2
    schedule = Mock(wraps=hass.config_entries.async_schedule_reload)
    monkeypatch.setattr(hass.config_entries, "async_schedule_reload", schedule)

    await _save(hass, entry, enabled=True, components=[])
    assert schedule.call_count == 1
    await _save(hass, entry, enabled=True, components=[{"kind": "bonus", "value": 1}])
    assert schedule.call_count == 1, "another amount needs none"
    state = hass.states.get("sensor.germany_and_luxembourg_feed_in_price")
    assert state is not None
    assert float(state.state) == 6.0


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T02:05:00+00:00")
async def test_a_source_without_exchange_prices_needs_a_fixed_payment(
    hass: HomeAssistant, octopus_entry: ConfigEntry
) -> None:
    """Octopus only tells what the customer pays."""
    result = await _save(hass, octopus_entry, enabled=True, components=[{"kind": "bonus", "value": 1}])
    assert result["errors"] == {"base": "missing_fixed_price"}

    await _save(hass, octopus_entry, enabled=True, components=[{"kind": "fixed_energy", "value": 7.78, "vat": False}])
    states = _states(hass, octopus_entry)
    assert (float(states["feed_in_price"]), float(states["feed_in_difference"])) == (7.78, 6.5)
