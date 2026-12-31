"""One wash with or without the dryer behind it."""

from datetime import timedelta
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.core import HomeAssistant, SupportsResponse
from tests.blueprints.memory import remembered
from tests.blueprints.test_appliance_blueprints import (
    PLUG,
    REMOTE,
    Home,
    _night,
    _setup_plug,
    stop_automation,  # noqa: F401 - An autouse fixture for this module too
)

WITHOUT = "This time without dryer"
WITH = "This time with dryer"
HELPER = "input_boolean.dryer"


def _buttons(home: Home) -> list[str]:
    return [button["title"] for button in home.messages[-1].data["data"]["actions"]]


async def _washer(hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, **inputs: object) -> Home:
    """Return a washer in the evening with time to move the laundry before the night."""
    home = await _night(hass, tmp_path, freezer, appliance_type="washing_machine", night_start="02:00:00", **inputs)
    home.window_in = timedelta(minutes=30)
    home.late_price = 16.0
    return home


def _profiles(home: Home, before: int) -> list[list[int]]:
    return [search["power_profile"] for search in home.searches[before:] if "power_profile" in search]


async def test_one_load_goes_without_the_dryer(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The button plans anew at once, can be taken back, and the next load dries again."""
    home = await _washer(hass, tmp_path, freezer, followup_minutes=150)
    await home.set(REMOTE, "on")
    assert WITHOUT in _buttons(home)
    assert _profiles(home, 0)

    before = len(home.searches)
    await home.press("NODRYER", home.device_id)
    assert not _profiles(home, before)
    assert WITH in _buttons(home)
    assert "Drying afterwards" not in home.message

    before = len(home.searches)
    await home.press("LATER", home.device_id)
    assert not _profiles(home, before)

    before = len(home.searches)
    await home.press("DRYER", home.device_id)
    assert WITHOUT in _buttons(home)

    await home.press("NODRYER", home.device_id)
    await home.set(REMOTE, "off")
    await home.set(REMOTE, "on")
    assert WITHOUT in _buttons(home)


@pytest.mark.parametrize(("state", "title"), [("on", WITHOUT), ("off", WITH)])
async def test_a_helper_says_whether_laundry_usually_goes_into_the_dryer(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, state: str, title: str
) -> None:
    """The button offers the opposite of what applies; two hours are assumed while no dryer run is known."""
    hass.states.async_set(HELPER, state)
    home = await _washer(hass, tmp_path, freezer, followup_helper=HELPER)

    await home.set(REMOTE, "on")

    assert title in _buttons(home)
    drying = [profile.count(250) for profile in _profiles(home, 0)]
    assert drying == ([8] * len(drying) if state == "on" else [])
    assert bool(drying) is (state == "on")


async def test_the_learned_dryer_time_stands_in_for_a_number(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Only where the helper is set and no number."""
    hass.states.async_set(HELPER, "on")
    home = await _washer(hass, tmp_path, freezer, followup_helper=HELPER)

    async def estimate(_call: object) -> dict[str, object]:
        return {"source": "appliance", "duration_minutes": 60}

    hass.services.async_register(
        "electricity_prices", "get_appliance_estimate", estimate, supports_response=SupportsResponse.ONLY
    )
    await home.set(REMOTE, "on")

    assert [profile.count(500) for profile in _profiles(home, 0)] == [4] * len(_profiles(home, 0))
    assert _profiles(home, 0)


@pytest.mark.parametrize(
    "inputs", [{}, {"appliance_type": "dryer", "followup_minutes": 150}, {"followup_minutes": 150, "latest_start": "6"}]
)
async def test_no_button_about_a_dryer_that_is_not_planned(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, inputs: dict[str, object]
) -> None:
    """Without a dryer behind the washer nothing changes."""
    home = await _night(hass, tmp_path, freezer, **{"appliance_type": "washing_machine", **inputs})

    await home.set(REMOTE, "on")

    assert not {WITH, WITHOUT} & set(_buttons(home))


async def test_a_chosen_time_stays_and_a_dryer_that_no_longer_fits_is_said(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The press never moves a chosen time."""
    hass.states.async_set(HELPER, "off")
    home = await _washer(hass, tmp_path, freezer, followup_helper=HELPER, followup_minutes=360)
    await home.set(REMOTE, "on")
    await home.press("LATER", home.device_id)
    chosen = remembered(hass)[0]

    await home.press("DRYER", home.device_id)

    assert remembered(hass)[0] == chosen
    assert "The dryer will not be done by 07:00." in home.message


async def test_smart_plug_leaves_time_to_take_the_choice_back(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Nobody who changes the drying asks for a start, so a plan for right now waits a moment."""
    home, switched = await _setup_plug(hass, tmp_path, freezer, followup_minutes=150, earliest_start="00:00:00")
    await home.set("input_button.plan", "2026-12-14T21:00:00+00:00")
    home.window_in = timedelta()

    await home.press("NODRYER", PLUG)

    assert not switched
    assert WITH in _buttons(home)
    await home.wait(130)
    assert len(switched) == 1


async def test_smart_plug_keeps_a_chosen_time_when_the_dryer_changes(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The plug has no end of its own to hold on to, so the chosen one is remembered."""
    home, switched = await _setup_plug(hass, tmp_path, freezer, followup_minutes=150, earliest_start="00:00:00")
    await home.set("input_button.plan", "2026-12-14T21:00:00+00:00")
    await home.press("LATER", PLUG)
    chosen = remembered(hass)[0]

    await home.press("NODRYER", PLUG)

    assert not switched
    assert remembered(hass)[0] == chosen


async def test_own_sun_is_counted_with_what_both_machines_use(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The night is a little cheaper from the grid, the sun makes the day the better one, and it is judged so."""
    home = await _washer(hass, tmp_path, freezer, followup_minutes=150)
    home.late_price = 13.0
    home.sun = lambda time: 1.0 if time.hour >= 22 else 0.0

    await home.set(REMOTE, "on")

    joint = next(search for search in home.searches if "power_profile" in search)
    # 0.6 kWh of washing over ten quarter hours, 1.4 kWh of drying over ten
    assert (joint["power_profile"], joint["include_own_sun"]) == ([240] * 10 + [1] + [560] * 10, True)
    assert "starts about 22:30" in home.message
    assert "of it from your own sun" in home.message
