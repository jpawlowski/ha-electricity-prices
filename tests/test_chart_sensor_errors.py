"""Tests for how the chart sensors build their response and report a failure."""

from datetime import datetime, timedelta
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import DATA_CHART_CONFIG, DOMAIN
from custom_components.electricity_prices.coordinator.time_service import ElectricityPricesTimeService
from custom_components.electricity_prices.sensor.chart_data import (
    build_chart_response,
    chart_data_params,
    get_chart_data_state,
)
from custom_components.electricity_prices.sensor.chart_metadata import chart_metadata_params, get_chart_metadata_state
from custom_components.electricity_prices.utils.log_adapter import ElectricityPricesLogAdapter
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.conftest import make_home_config

_LOGGER = logging.getLogger(__name__)


def _loaded_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="My House", data={})
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = SimpleNamespace(
        data={"priceInfo": [], "currency": "EUR"},
        config_entry=entry,
        home_config=make_home_config(options={}),
        log=ElectricityPricesLogAdapter(_LOGGER, "[test]"),
        time=ElectricityPricesTimeService(),
    )
    entry.runtime_data = SimpleNamespace(homes={"home": SimpleNamespace(coordinator=coordinator)}, views={})
    return entry


def _set_config(hass: HomeAssistant, key: str, config: dict[str, Any]) -> None:
    hass.data.setdefault(DOMAIN, {})[key] = config


async def test_chart_data_ready_with_default_config(hass: HomeAssistant) -> None:
    """No YAML settings: the schema's defaults apply and the sensor becomes ready."""
    entry = _loaded_entry(hass)

    response, error = build_chart_response(entry.runtime_data.homes["home"].coordinator, chart_data_params(hass))

    assert error is None
    assert response == {"data": []}
    assert get_chart_data_state(response, error) == "ready"


@pytest.mark.parametrize(
    "config",
    [
        pytest.param({"resolution": "weekly"}, id="value-outside-schema"),
        pytest.param({"unknown_option": True}, id="unknown-key"),
        pytest.param({"level_filter": ["cheap"], "rating_level_filter": ["low"]}, id="conflicting-filters"),
    ],
)
async def test_chart_data_reports_invalid_config_as_error(hass: HomeAssistant, config: dict[str, Any]) -> None:
    """An invalid chart_export setting gives the error state instead of raising."""
    entry = _loaded_entry(hass)
    _set_config(hass, DATA_CHART_CONFIG, config)

    response, error = build_chart_response(entry.runtime_data.homes["home"].coordinator, chart_data_params(hass))

    assert response is None
    assert error
    assert get_chart_data_state(response, error) == "error"


def _coordinator(entry: MockConfigEntry, now: datetime, price: float) -> SimpleNamespace:
    """Stub a coordinator whose clock stands at `now`, with one interval priced `price`."""
    interval = {"startsAt": now, "total": price, "energy": price, "tax": 0.0}
    data = {"priceInfo": [interval], "currency": "EUR"}
    return SimpleNamespace(
        data=data,
        config_entry=entry,
        home_config=make_home_config(options={}),
        log=ElectricityPricesLogAdapter(_LOGGER, "[test]"),
        time=ElectricityPricesTimeService(now),
    )


@pytest.mark.parametrize(
    ("sensor_of", "price"),
    [pytest.param("home", 0.30, id="live-sensor"), pytest.param("view", 0.10, id="view-sensor")],
)
async def test_chart_sensor_shows_its_own_coordinator(hass: HomeAssistant, sensor_of: str, price: float) -> None:
    """A view's chart sensor shows the view's data, a live one the home's, both of the same, not yet loaded entry."""
    entry = MockConfigEntry(domain=DOMAIN, title="My House", data={})
    entry.add_to_hass(hass)
    now = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)
    coordinators = {
        "home": _coordinator(entry, now, 0.30),
        "view": _coordinator(entry, now - timedelta(days=7), 0.10),
    }

    response, error = build_chart_response(coordinators[sensor_of], chart_data_params(hass))  # type: ignore[arg-type] - Test stub.

    assert error is None
    assert response is not None
    assert [point["price_per_kwh"] for point in response["data"]] == [price]


async def test_a_level_filter_drops_a_price_without_level(hass: HomeAssistant) -> None:
    """A price whose source states no level is none of the levels asked for."""
    entry = _loaded_entry(hass)
    _set_config(hass, DATA_CHART_CONFIG, {"level_filter": ["cheap"]})
    now = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)

    response, error = build_chart_response(_coordinator(entry, now, 0.30), chart_data_params(hass))  # type: ignore[arg-type] - Test stub.

    assert error is None
    assert response == {"data": []}


async def test_chart_metadata_ready_with_default_config(hass: HomeAssistant) -> None:
    """The metadata sensor asks for metadata only and becomes ready."""
    entry = _loaded_entry(hass)

    response, error = build_chart_response(entry.runtime_data.homes["home"].coordinator, chart_metadata_params(entry))

    assert error is None
    assert response is not None
    assert "data" not in response
    assert get_chart_metadata_state(response, error) == "ready"


@pytest.mark.parametrize("error", [KeyError("startsAt"), TypeError("bad interval"), ValueError("bad price")])
async def test_chart_data_reports_unexpected_data_shape_as_error(hass: HomeAssistant, error: Exception) -> None:
    """Coordinator data the builder cannot read gives the error state instead of escaping the refresh task."""
    entry = _loaded_entry(hass)
    coordinator = entry.runtime_data.homes["home"].coordinator

    with patch("custom_components.electricity_prices.sensor.chart_data.build_chartdata_response", side_effect=error):
        response, message = build_chart_response(coordinator, chart_data_params(hass))

    assert response is None
    assert get_chart_data_state(response, message) == "error"


async def test_chart_data_waits_for_a_home_without_data(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    """A home whose first update failed is not an error of the chart sensor."""
    coordinator = _loaded_entry(hass).runtime_data.homes["home"].coordinator
    coordinator.data = None

    response, error = build_chart_response(coordinator, chart_data_params(hass))

    assert get_chart_data_state(response, error) == "pending"
    assert "Chart sensor could not build its data" not in caplog.text
