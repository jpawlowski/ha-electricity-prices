"""A battery as a subentry of its home: setup, sensors, plan, settings and what happens with its home."""

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.electricity_prices.const import DOMAIN, SUBENTRY_TYPE_BATTERY, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID

from .test_source_change import _add_zone, _confirm_page, _finish, exchange, exchange_prices, stored_files

__all__ = ["exchange", "exchange_prices", "stored_files"]

SOC = "sensor.battery_charge"
RECOMMENDATION = "sensor.battery_recommendation"
NEXT_CHANGE = "sensor.battery_next_change"
SAVING = "sensor.battery_expected_saving"
ANSWERS: dict[str, Any] = {
    "soc_entity": SOC,
    "capacity_kwh": 2,
    "charge_power_w": 800,
    "discharge_power_w": 800,
    "grid_charging": True,
    "feed_in": False,
}


def set_soc(hass: HomeAssistant, value: str, unit: str = "%") -> None:
    """Set what the state of charge tells."""
    hass.states.async_set(SOC, value, {"unit_of_measurement": unit})


async def start(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Open the setup of a battery."""
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_BATTERY), context={"source": SOURCE_USER}
    )
    return dict(result)


async def add_battery(hass: HomeAssistant, entry: ConfigEntry, **answers: Any) -> str:
    """Add a battery through its dialog and return its subentry ID."""
    result = await start(hass, entry)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], ANSWERS | answers)
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return next(key for key, value in entry.subentries.items() if value.subentry_type == SUBENTRY_TYPE_BATTERY)


@pytest.fixture
async def battery(hass: HomeAssistant, init_integration: MockConfigEntry) -> str:
    """A battery that is half full."""
    set_soc(hass, "50")
    return await add_battery(hass, init_integration)


async def plan_call(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Call plan_battery."""
    result = await hass.services.async_call(DOMAIN, "plan_battery", data, blocking=True, return_response=True)
    assert result is not None
    return dict(result)


def battery_device(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> dr.DeviceEntry:
    """Return the device of the battery."""
    [device] = [
        each
        for each in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if each.config_subentry_id == subentry_id
    ]
    return device


@pytest.mark.integration
async def test_a_battery_has_three_sensors_on_its_own_device(
    hass: HomeAssistant, init_integration: MockConfigEntry, battery: str
) -> None:
    """The device is reached through the home's, and the plan is on the recommendation."""
    entry = init_integration
    assert entry.subentries[battery].title == "Battery"
    device = battery_device(hass, entry, battery)
    home = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, f"{entry.unique_id}_{TEST_HOME_ID}"), entry.entry_id
    )
    assert home
    assert device.via_device_id == home.id
    entities = er.async_entries_for_device(er.async_get(hass), device.id)
    assert {each.entity_id for each in entities} == {RECOMMENDATION, NEXT_CHANGE, SAVING}

    state = hass.states.get(RECOMMENDATION)
    assert state
    assert state.state in ("normal", "hold", "charge", "feed")
    attributes = state.attributes
    assert attributes["reason"]
    assert attributes["price_unit"] == "ct/kWh"
    assert attributes["inputs"] == {"consumption": "fixed", "sun": "nothing"}
    assert attributes["plan"][0]["state"] == state.state
    for before, after in zip(attributes["plan"], attributes["plan"][1:], strict=False):
        assert before["end"] == after["start"]
    start_of_plan = dt_util.parse_datetime(attributes["soc_forecast"][0][0])
    assert start_of_plan
    assert dt_util.utcnow() - start_of_plan < timedelta(minutes=15)
    assert attributes["plan"][0]["numbers"]["price"] > 1  # in cents

    assert hass.states.get(SAVING).attributes["unit_of_measurement"] == "EUR"
    next_change = hass.states.get(NEXT_CHANGE).state
    assert next_change == (attributes["plan"][1]["start"] if len(attributes["plan"]) > 1 else "unknown") or (
        dt_util.parse_datetime(next_change) == dt_util.parse_datetime(attributes["plan"][1]["start"])
    )


@pytest.mark.integration
async def test_the_page_says_what_the_energy_dashboard_lacks(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Without the dashboard the page says that a fixed consumption is used."""
    result = await start(hass, init_integration)

    assert "fixed consumption" in result["description_placeholders"]["dashboard"]
    assert "Energy dashboard is not set up" in result["description_placeholders"]["dashboard"]
    assert {str(key) for key in result["data_schema"].schema} == set(ANSWERS)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("unit", "entity", "error"),
    [("W", SOC, "battery_soc_not_percent"), ("%", "sensor.nothing", "battery_soc_missing")],
)
async def test_the_state_of_charge_has_to_be_a_percentage(
    hass: HomeAssistant, init_integration: MockConfigEntry, unit: str, entity: str, error: str
) -> None:
    """An entity that does not tell percent is refused."""
    set_soc(hass, "50", unit)
    result = await start(hass, init_integration)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], ANSWERS | {"soc_entity": entity})

    assert result["errors"] == {"soc_entity": error}


@pytest.mark.integration
async def test_a_home_has_one_battery(hass: HomeAssistant, init_integration: MockConfigEntry, battery: str) -> None:
    """A second one would count the house twice."""
    result = await start(hass, init_integration)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "battery_exists"


@pytest.mark.integration
async def test_settings_are_kept_and_change_the_plan(
    hass: HomeAssistant, init_integration: MockConfigEntry, battery: str
) -> None:
    """The settings have defaults; a reserve above the charge holds the battery back."""
    entry = init_integration
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_BATTERY), context={"source": SOURCE_RECONFIGURE, "subentry_id": battery}
    )
    advanced = {
        "reserve_percent": 60,
        "target_percent": 50,
        "efficiency_percent": 75,
        "min_advantage": 2,
        "consumption_w": 300,
    }
    result = await subentries.async_configure(result["flow_id"], ANSWERS | {"advanced": advanced})
    assert result["errors"] == {"base": "battery_target_below_reserve"}

    result = await subentries.async_configure(
        result["flow_id"], ANSWERS | {"advanced": advanced | {"target_percent": 90}}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    data = entry.subentries[battery].data
    assert data["reserve_percent"] == 60
    assert "min_advantage" not in data  # the default, which another currency would replace
    state = hass.states.get(RECOMMENDATION)
    assert state
    assert state.state != "feed"
    assert state.attributes["plan"][0]["reason"] in ("at_reserve", "cheap_charge")


@pytest.mark.integration
async def test_without_a_state_of_charge_the_plan_stays_for_a_while(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, init_integration: MockConfigEntry
) -> None:
    """Then there is no recommendation, and never a made-up one."""
    set_soc(hass, "50")
    await add_battery(hass, init_integration)
    before = hass.states.get(RECOMMENDATION).state

    set_soc(hass, "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(RECOMMENDATION).state == before

    freezer.tick(timedelta(minutes=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(RECOMMENDATION).state == "unavailable"
    assert hass.states.get(SAVING).state == "unavailable"

    set_soc(hass, "48")
    await hass.async_block_till_done()
    assert hass.states.get(RECOMMENDATION).state != "unavailable"


@pytest.mark.integration
async def test_a_charge_far_off_the_plan_is_planned_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, init_integration: MockConfigEntry
) -> None:
    """A small difference is not worth a new plan."""
    set_soc(hass, "50")
    await add_battery(hass, init_integration)
    planned = hass.states.get(RECOMMENDATION).attributes["updated_at"]

    freezer.tick(timedelta(minutes=3))
    set_soc(hass, "51")
    await hass.async_block_till_done()
    assert hass.states.get(RECOMMENDATION).attributes["updated_at"] == planned

    set_soc(hass, "90")
    await hass.async_block_till_done()
    assert hass.states.get(RECOMMENDATION).attributes["updated_at"] != planned


@pytest.mark.integration
async def test_a_removed_state_of_charge_is_reported(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, init_integration: MockConfigEntry, battery: str
) -> None:
    """The notice goes when the entity is back."""
    issue_id = f"battery_soc_gone_{init_integration.entry_id}_{battery}"
    registry = ir.async_get(hass)

    hass.states.async_remove(SOC)
    await hass.async_block_till_done()
    assert registry.async_get_issue(DOMAIN, issue_id)

    set_soc(hass, "50")
    await hass.async_block_till_done()
    assert not registry.async_get_issue(DOMAIN, issue_id)


@pytest.mark.integration
async def test_the_action_returns_the_plan_of_the_device(
    hass: HomeAssistant, init_integration: MockConfigEntry, battery: str
) -> None:
    """The same plan as on the sensor; values are refused then."""
    device = battery_device(hass, init_integration, battery)
    attributes = hass.states.get(RECOMMENDATION).attributes

    answer = await plan_call(hass, {"device_id": device.id})

    assert answer["success"] is True
    assert answer["plan"] == attributes["plan"]
    assert answer["soc_forecast"] == attributes["soc_forecast"]
    assert answer["updated_at"] == attributes["updated_at"]
    with pytest.raises(ServiceValidationError) as raised:
        await plan_call(hass, {"device_id": device.id, "battery_capacity_kwh": 3})
    assert raised.value.translation_key == "battery_values_with_device"


@pytest.mark.integration
async def test_the_action_plans_the_values_given(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """With the same planner: a fixed consumption and no sun."""
    answer = await plan_call(
        hass,
        {
            "battery_capacity_kwh": 2,
            "average_consumption_w": 200,
            "current_soc_percent": 50,
            "max_charge_power_w": 800,
        },
    )

    assert answer["plan"]
    assert answer["inputs"] == {"consumption": "fixed", "sun": "nothing"}
    assert len(answer["soc_forecast"]) == len(answer["bands"])
    assert {entry["state"] for entry in answer["plan"]} <= {"normal", "hold"}
    with pytest.raises(ServiceValidationError) as raised:
        await plan_call(hass, {"average_consumption_w": 200})
    assert raised.value.translation_key == "battery_value_missing"


@pytest.mark.integration
async def test_diagnostics_show_the_plan(hass: HomeAssistant, init_integration: MockConfigEntry, battery: str) -> None:
    """Without the ID of the home in the settings."""
    diagnostics = await async_get_config_entry_diagnostics(hass, init_integration)

    [shown] = diagnostics["batteries"]
    assert shown["state_of_charge"] == 50
    assert shown["plan"]["plan"]
    assert "home_id" not in shown["settings"]


@pytest.mark.integration
async def test_the_battery_goes_with_its_home(
    hass: HomeAssistant, init_integration: MockConfigEntry, battery: str
) -> None:
    """Home Assistant knows no tie between subentries, so the integration removes it."""
    entry = init_integration

    hass.config_entries.async_remove_subentry(entry, TEST_HOME_SUBENTRY_ID)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert battery not in entry.subentries
    assert hass.states.get(RECOMMENDATION) is None


async def _move(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, target: ConfigEntry, home_id: str) -> Any:
    page = await _confirm_page(hass, entry, subentry_id, target, home_id)
    result = await _finish(hass, await hass.config_entries.subentries.async_configure(page["flow_id"], {}))
    assert result["reason"] == "source_changed"
    return page


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")
async def test_the_battery_moves_with_its_home(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """Entity IDs and the device stay, and the plan follows the prices of the new source."""
    tibber = init_integration
    set_soc(hass, "50")
    battery = await add_battery(hass, tibber)
    device = battery_device(hass, tibber, battery).id
    price = hass.states.get(RECOMMENDATION).attributes["plan"][0]["numbers"]["price"]

    await _move(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")

    assert battery not in tibber.subentries
    assert exchange.subentries[battery].subentry_type == SUBENTRY_TYPE_BATTERY
    assert battery_device(hass, exchange, battery).id == device
    home = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{exchange.unique_id}_DE-LU"), exchange.entry_id)
    assert home
    assert battery_device(hass, exchange, battery).via_device_id == home.id
    state = hass.states.get(RECOMMENDATION)
    assert state
    assert state.attributes["plan"][0]["numbers"]["price"] != price


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")
async def test_a_replaced_home_takes_its_battery_along(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """The warning names it."""
    tibber = init_integration
    zone = await _add_zone(hass, exchange, "DE-LU")
    set_soc(hass, "50")
    battery = await add_battery(hass, tibber)

    page = await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID)

    changes = page["description_placeholders"]["changes"]
    assert "battery is removed with it: Battery." in changes
    assert "Time-travel views: 0." in changes
    result = await hass.config_entries.subentries.async_configure(page["flow_id"], {"confirm_replace": True})
    await _finish(hass, result)
    assert battery not in tibber.subentries
    assert zone in tibber.subentries
    assert hass.states.get(RECOMMENDATION) is None


@pytest.mark.integration
async def test_which_home_the_energy_dashboard_describes_is_said_at_the_home(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber_viewer: dict[str, Any], battery: str
) -> None:
    """The only home is that house, and stays it when a further one is added; the home's settings can change it."""
    entry = init_integration
    assert entry.subentries[TEST_HOME_SUBENTRY_ID].data["options"]["energy_dashboard"] is True

    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
    await subentries.async_configure(result["flow_id"], {"home_id": "home-2"})
    await hass.async_block_till_done()
    assert entry.subentries[TEST_HOME_SUBENTRY_ID].data["options"]["energy_dashboard"] is True

    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_HOME),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": TEST_HOME_SUBENTRY_ID},
    )
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "general_settings"})
    assert "energy_dashboard" in {str(key) for key in result["data_schema"].schema}
    await subentries.async_configure(result["flow_id"], {"energy_dashboard": False})
    await hass.async_block_till_done()
    assert entry.subentries[TEST_HOME_SUBENTRY_ID].data["options"]["energy_dashboard"] is False

    result = await start(hass, entry)
    assert "energy_dashboard" in {str(key) for key in result["data_schema"].schema}


@pytest.mark.integration
async def test_only_one_home_is_the_house_of_the_energy_dashboard(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber_viewer: dict[str, Any], battery: str
) -> None:
    """Choosing another takes it from the first, and a factory reset keeps the choice."""
    entry = init_integration
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
    await subentries.async_configure(result["flow_id"], {"home_id": "home-2"})
    await hass.async_block_till_done()
    [cabin] = [key for key, value in entry.subentries.items() if value.unique_id == "home-2"]

    async def open_menu(step: str) -> str:
        result = await subentries.async_init(
            (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": cabin}
        )
        result = await subentries.async_configure(result["flow_id"], {"next_step_id": step})
        return result["flow_id"]

    await subentries.async_configure(await open_menu("general_settings"), {"energy_dashboard": True})
    await hass.async_block_till_done()
    assert entry.subentries[cabin].data["options"]["energy_dashboard"] is True
    assert entry.subentries[TEST_HOME_SUBENTRY_ID].data["options"]["energy_dashboard"] is False

    await subentries.async_configure(await open_menu("reset_to_defaults"), {"confirm_reset": True})
    await hass.async_block_till_done()
    assert entry.subentries[cabin].data["options"]["energy_dashboard"] is True
