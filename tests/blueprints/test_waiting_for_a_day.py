"""
A whole day of each blueprint that waits for prices, with everything that can go wrong in it.

A plan that waits is only given up when the user says so, and at the latest start something happens: the job starts,
or the user is told why it does not. A search that fails changes nothing, and nothing is left that starts later.
"""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.util import dt as dt_util
from tests.blueprints.memory import remembered, values

from . import test_appliance_home_connect_local as local, test_waiting_for_prices as waiting
from .test_appliance_blueprints import CONNECTION, PLUG, Home, _setup_plug, tick_through
from .test_waiting_for_prices import (
    CHEAP_NIGHT,
    MORNING,
    UNTIL_MIDNIGHT,
    Appliance,
    Prices,
    _appliance,
    _delay,
    _latest,
    _planned_start,
    _publish,
    _restart,
    _to,
    stop_automation,  # noqa: F401 - An autouse fixture for this module too
)


def _memory(hass: HomeAssistant) -> str:
    return ";".join(str(int(value)) if value % 1 == 0 else str(value) for value in remembered(hass))


def _waiting(hass: HomeAssistant) -> bool:
    return float(_memory(hass).split(";")[3]) <= -999999


async def _press(hass: HomeAssistant, freezer: FrozenDateTimeFactory, appliance: Appliance, button: str) -> None:
    actions = appliance.messages[-1].data["data"]["actions"]
    action = next(each["action"] for each in actions if each["action"].startswith(f"TP_{button}_"))
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()
    await tick_through(hass, freezer, 90)


async def _nothing_later(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, appliance: Appliance, prices: Prices, starts: int
) -> None:
    """Two days on, with everything ready again, nothing starts by itself."""
    hass.states.async_set(CONNECTION, "on")
    await appliance.set(appliance.operation, appliance.ready)
    freezer.move_to(dt_util.now() + timedelta(days=2))
    await _publish(hass, prices)
    await tick_through(hass, freezer, 900)
    assert len(appliance.starts) == starts
    assert not _waiting(hass)


# ---- Home Connect


@pytest.mark.parametrize(("kind", "button"), [("home_connect_alt", "NOW"), ("home_connect", "SEND")])
async def test_a_button_that_starts_a_held_program_sends_it(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, button: str
) -> None:
    """No delay sends at once; the confirmation sends the plan as it stands."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, kind)
    await _press(hass, freezer, appliance, button)

    assert len(appliance.starts) == 1
    assert (_delay(appliance.starts[0]) == 0) is (button == "NOW")
    await _nothing_later(hass, freezer, appliance, prices, 1)


async def test_no_delay_counts_once_the_door_is_closed(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Tapped with the door open, a held program goes out when it is closed and not at the old time."""
    appliance, _ = await _appliance(hass, tmp_path, freezer, "home_connect_local")
    await appliance.set(appliance.door, "on")
    await _press(hass, freezer, appliance, "NOW")
    assert not appliance.starts

    await appliance.set(appliance.door, "off")
    await tick_through(hass, freezer, 90)
    assert [_delay(start) for start in appliance.starts] == [0]


@pytest.mark.parametrize(("kind", "button"), [("home_connect_local", "EARLIER"), ("home_connect_alt", "LATER")])
async def test_a_button_that_moves_a_held_program_keeps_it(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, button: str
) -> None:
    """The time the user chose is kept, through new prices too, and the program goes out then."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, kind)
    await _press(hass, freezer, appliance, button)
    chosen = _latest(prices) + timedelta(hours=-1 if button == "EARLIER" else 1)
    assert not appliance.starts
    assert _waiting(hass)

    await _publish(hass, prices)
    await _to(hass, freezer, chosen - timedelta(minutes=3))
    assert not appliance.starts
    await _to(hass, freezer, chosen + timedelta(minutes=3))
    await tick_through(hass, freezer, 90)
    assert len(appliance.starts) == 1
    await _nothing_later(hass, freezer, appliance, prices, 1)


@pytest.mark.parametrize(("door", "starts", "told"), [("off", 1, 0), ("on", 0, 1)], ids=["door_closed", "door_open"])
async def test_later_tapped_as_the_latest_start_comes_is_kept(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, door: str, starts: int, told: int
) -> None:
    """The start queued behind the tap is that of the old plan: nothing starts then, and nothing is said about it."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, "home_connect_local")
    latest = _latest(prices)

    def blocked() -> int:
        return sum("could not be started yet" in message.data["message"] for message in appliance.messages)

    await _to(hass, freezer, latest - timedelta(seconds=1))
    answered = asyncio.Event()

    async def slow(call: ServiceCall) -> dict[str, Any]:
        await answered.wait()
        return await prices._find(call)  # noqa: SLF001

    hass.services.async_register(
        "electricity_prices", "find_cheapest_block", slow, supports_response=SupportsResponse.OPTIONAL
    )
    actions = appliance.messages[-1].data["data"]["actions"]
    later = next(each["action"] for each in actions if each["action"].startswith("TP_LATER_"))
    await appliance.set(appliance.door, door)
    hass.bus.async_fire("mobile_app_notification_action", {"action": later})
    await tick_through(hass, freezer, 2, step=1)
    answered.set()
    await tick_through(hass, freezer, 90)
    assert (len(appliance.starts), blocked()) == (0, 0)

    await _to(hass, freezer, latest + timedelta(minutes=66))
    assert (len(appliance.starts), blocked()) == (starts, told)


@pytest.mark.parametrize(
    ("kind", "step"),
    [
        ("home_connect_local", "new_prices"),
        ("home_connect_alt", "restart"),
        ("home_connect_local", "button_send"),
        ("home_connect", "door_again"),
    ],
)
async def test_a_failed_search_leaves_a_held_program_as_it_is(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, step: str
) -> None:
    """While the integration reloads nothing is sent and nothing forgotten; the next news is used."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, kind)
    memory = _memory(hass)
    prices.fail = True
    freezer.move_to(MORNING.replace(hour=11))
    if step == "new_prices":
        await _publish(hass, prices)
    elif step == "restart":
        await _restart(hass)
    elif step == "button_send":
        await _press(hass, freezer, appliance, "SEND")
    else:
        opened, closed = ("open", "closed") if kind == "home_connect" else ("on", "off")
        await appliance.set(appliance.door, opened)
        await appliance.set(appliance.door, closed)
    await tick_through(hass, freezer, 90)
    assert not appliance.starts
    assert _memory(hass) == memory

    prices.fail = False
    await _publish(hass, prices)
    await tick_through(hass, freezer, 90)
    assert len(appliance.starts) == 1


async def test_a_held_program_starts_at_the_latest_without_the_action(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The action failing all night does not stop the job."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, "home_connect")
    prices.fail = True
    await _to(hass, freezer, _latest(prices) + timedelta(minutes=3))
    await tick_through(hass, freezer, 90)

    assert len(appliance.starts) == 1
    assert _delay(appliance.starts[0]) == 0
    await _nothing_later(hass, freezer, appliance, prices, 1)


@pytest.mark.parametrize(
    ("kind", "blocker"),
    [
        ("home_connect_local", "remote_off"),
        ("home_connect_alt", "asleep"),
        ("home_connect", "door_open"),
        ("home_connect_alt", "offline"),
    ],
)
async def test_a_held_program_that_cannot_start_is_told_and_given_up(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, blocker: str
) -> None:
    """At the latest start the user hears why nothing happens, and nothing starts days later."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, kind)
    await _to(hass, freezer, _latest(prices) - timedelta(minutes=10))
    opened = "open" if kind == "home_connect" else "on"
    entity, state = {
        "remote_off": (appliance.remote, "off"),
        "asleep": (appliance.operation, "unavailable"),
        "door_open": (appliance.door, opened),
        "offline": (CONNECTION, "off"),
    }[blocker]
    await appliance.set(entity, state)
    await _to(hass, freezer, _latest(prices) + timedelta(minutes=3))

    assert not appliance.starts
    assert "could not be started yet" in appliance.messages[-1].data["message"]
    assert appliance.messages[-1].data["data"]["push"]["interruption-level"] == "time-sensitive"
    assert _waiting(hass)
    told = len(appliance.messages)
    await _to(hass, freezer, _latest(prices) + timedelta(minutes=60))
    assert len(appliance.messages) == told

    await _to(hass, freezer, _latest(prices) + timedelta(hours=2, minutes=8))
    assert not appliance.starts
    assert "was not started" in appliance.messages[-1].data["message"]
    assert not _waiting(hass)
    await _nothing_later(hass, freezer, appliance, prices, 0)


@pytest.mark.parametrize(("kind", "down_until"), [("home_connect_local", "just_after"), ("home_connect", "days_later")])
async def test_a_restart_after_the_latest_start(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, down_until: str
) -> None:
    """Soon after it the program still starts; days later it is told and dropped."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, kind)
    soon = down_until == "just_after"
    freezer.move_to(_latest(prices) + (timedelta(minutes=30) if soon else timedelta(days=2)))
    await _restart(hass)
    await tick_through(hass, freezer, 600)

    assert len(appliance.starts) == (1 if soon else 0)
    assert soon or "was not started" in appliance.messages[-1].data["message"]
    assert not _waiting(hass)


@pytest.mark.parametrize(("kind", "level"), [("home_connect_alt", "cheap"), ("home_connect", "very_cheap")])
async def test_a_cheap_time_among_the_known_prices_is_taken(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, level: str
) -> None:
    """A cheap hour before the publication is not passed over for a night nobody knows."""
    original = Prices.__init__

    def cheap(self: Prices, hass: HomeAssistant) -> None:
        original(self, hass)
        self.level = level

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Prices, "__init__", cheap)
        appliance, _ = await _appliance(hass, tmp_path, freezer, kind)

    assert len(appliance.starts) == 1
    assert 0 < _delay(appliance.starts[0]) <= 2 * 3600


# ---- Smart plug


async def _plug(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, **inputs: object
) -> tuple[Home, list[ServiceCall], Prices]:
    home, switched = await _setup_plug(hass, tmp_path, freezer, plan_time="09:00:00", **inputs)
    prices = Prices(hass)
    freezer.move_to(MORNING)
    await home.set("input_button.plan", "2026-12-15T09:00:00+00:00")
    return home, switched, prices


@pytest.mark.parametrize("step", ["new_prices", "restart", "plan_again"])
async def test_a_failed_search_leaves_a_waiting_plug_plan_as_it_is(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, step: str
) -> None:
    """Nothing is switched and nothing moved while the action fails."""
    home, switched, prices = await _plug(hass, tmp_path, freezer)
    memory = _memory(hass)
    prices.fail = True
    freezer.move_to(MORNING.replace(hour=11))
    if step == "new_prices":
        await _publish(hass, prices)
    elif step == "restart":
        await _restart(hass)
    else:
        await home.set("input_button.plan", "2026-12-15T10:00:00+00:00")
    await tick_through(hass, freezer, 60)
    assert not switched
    assert _memory(hass) == memory

    await _to(hass, freezer, _latest(prices) + timedelta(minutes=3))
    assert len(switched) == 1


@pytest.mark.parametrize(
    ("watts", "minutes", "dropped"),
    [(800, 2, False), (1, 60, False), (800, 8, True)],
    ids=["switched_on_for_a_test", "standing_by", "a_program_runs"],
)
async def test_only_a_program_that_ran_drops_a_waiting_plug_plan(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, watts: int, minutes: int, dropped: bool
) -> None:
    """The plug on for a moment, or an appliance standing by, is no program."""
    hass.states.async_set("sensor.power", "0", {"unit_of_measurement": "W"})
    home, switched, prices = await _plug(hass, tmp_path, freezer, power_sensor="sensor.power")
    await home.set(PLUG, "on")
    await home.set("sensor.power", str(watts), {"unit_of_measurement": "W"})
    await tick_through(hass, freezer, minutes * 60, step=60, fire_all=False)
    await home.set("sensor.power", "0", {"unit_of_measurement": "W"})
    await home.set(PLUG, "off")

    assert ("by hand" in home.message) is dropped
    await _to(hass, freezer, _latest(prices) + timedelta(minutes=3))
    assert len(switched) == (0 if dropped else 1)


async def test_a_plug_plan_with_published_prices_stays_when_switched_on(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A plan that does not wait behaves as it always did."""
    home, switched = await _setup_plug(hass, tmp_path, freezer, plan_time="09:00:00")
    prices = Prices(hass)
    prices.until = UNTIL_MIDNIGHT + timedelta(days=1)
    freezer.move_to(MORNING)
    await home.set("input_button.plan", "2026-12-15T09:00:00+00:00")
    await home.set(PLUG, "on")
    await _to(hass, freezer, dt_util.now() + timedelta(hours=4))
    await home.set(PLUG, "off")
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(minutes=3))

    assert len(switched) == 1


@pytest.mark.parametrize("down_until", ["just_after", "days_later"])
async def test_a_plug_after_the_latest_start(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, down_until: str
) -> None:
    """Soon after it the plug still switches on; days later that is told instead."""
    home, switched, prices = await _plug(hass, tmp_path, freezer)
    soon = down_until == "just_after"
    freezer.move_to(_latest(prices) + (timedelta(minutes=30) if soon else timedelta(days=2)))
    await _restart(hass)
    await tick_through(hass, freezer, 600)

    assert len(switched) == (1 if soon else 0)
    assert ("after your deadline" if soon else "was not started") in home.message
    assert not _waiting(hass)


async def test_a_plug_that_does_not_answer_at_the_latest_start_is_told(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """An appliance that cannot be switched on is not silent about it."""
    home, _, prices = await _plug(hass, tmp_path, freezer)
    hass.services.async_register("switch", "turn_on", lambda call: None)
    hass.states.async_set(PLUG, "unavailable")
    await _to(hass, freezer, _latest(prices) + timedelta(minutes=3))
    await tick_through(hass, freezer, 60)

    assert "⚠️" in home.messages[-1].data["title"]


async def test_the_latest_start_after_counts_from_the_first_plan(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Wet laundry does not sit longer with every new plan."""
    home, switched = await _setup_plug(
        hass, tmp_path, freezer, plan_time="09:00:00", latest_start="6", earliest_start="00:00:00"
    )
    Prices(hass)
    evening = MORNING.replace(hour=22)
    freezer.move_to(evening)
    await home.set("input_button.plan", "2026-12-15T21:00:00+00:00")
    first = _planned_start(hass)
    assert first == evening + timedelta(hours=6)

    for minute in (20, 40):
        freezer.move_to(evening.replace(minute=minute))
        hass.bus.async_fire("electricity_prices_data_updated", {})
        await hass.async_block_till_done()
        assert _planned_start(hass) == first

    await _to(hass, freezer, first + timedelta(minutes=3))
    assert len(switched) == 1


async def test_a_cheap_time_switches_the_plug_when_it_comes(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The known best is taken where its level is cheap."""
    home, switched = await _setup_plug(
        hass, tmp_path, freezer, plan_time="09:00:00", appliance_type="dishwasher", earliest_start="00:00:00"
    )
    prices = Prices(hass)
    prices.level = "cheap"
    freezer.move_to(MORNING)
    await home.set("input_button.plan", "2026-12-15T09:00:00+00:00")

    assert not _waiting(hass)
    await _to(hass, freezer, MORNING + timedelta(hours=1, minutes=3))
    assert len(switched) == 1


@pytest.mark.parametrize(("kind", "case"), [("home_connect_local", "dropout"), ("home_connect", "outage")])
async def test_an_appliance_back_within_the_grace_is_started(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, case: str
) -> None:
    """A dropout at the latest start, or connecting late after a power cut, does not lose the program."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, kind)
    latest = _latest(prices)
    connection = local.CONNECTION if kind == "home_connect_local" else CONNECTION
    if case == "dropout":
        freezer.move_to(latest - timedelta(minutes=1))
        await appliance.set(connection, "off")
        await _to(hass, freezer, latest + timedelta(minutes=20))
    else:
        freezer.move_to(latest + timedelta(minutes=19))
        await appliance.set(connection, "unavailable")
        await appliance.set(appliance.operation, "unavailable")
        await _restart(hass)
        await _to(hass, freezer, latest + timedelta(minutes=26))
    assert not appliance.starts

    await appliance.set(connection, "on")
    await appliance.set(appliance.operation, appliance.ready)
    await _to(hass, freezer, latest + timedelta(minutes=45))
    await tick_through(hass, freezer, 90)

    assert len(appliance.starts) == 1
    assert "after your deadline" in appliance.messages[-1].data["message"]
    await _nothing_later(hass, freezer, appliance, prices, 1)


@pytest.mark.parametrize("button", ["SEND", "NODRYER"])
async def test_a_button_without_prices_is_answered(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, button: str
) -> None:
    """A tapped button that can do nothing says why."""
    appliance, prices = await _appliance(
        hass, tmp_path, freezer, "home_connect_alt", appliance_type="washing_machine", followup_minutes=150
    )
    prices.fail = True
    await _press(hass, freezer, appliance, button)

    assert "could not be read" in appliance.messages[-1].data["message"]
    assert not appliance.starts
    assert _waiting(hass)


# ---- A time that was chosen, announced or sent never moves by itself

DEADLINE_HELPER = "input_datetime.ready_by"


async def _with_deadline_helper(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str
) -> tuple[Appliance, Prices]:
    """Load an appliance whose deadline comes from a helper."""
    hass.states.async_set(DEADLINE_HELPER, "07:00:00")
    real, real_local = waiting._setup, local._setup  # noqa: SLF001

    async def setup(*args: Any, **kwargs: Any) -> Any:
        *head, inputs = args
        return await real(*head, {**inputs, "must_finish_by_override": DEADLINE_HELPER}, **kwargs)

    async def setup_local(*args: Any, **kwargs: Any) -> Any:
        return await real_local(*args, **kwargs, must_finish_by_override=DEADLINE_HELPER)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(waiting, "_setup", setup)
        patch.setattr(local, "_setup", setup_local)
        return await _appliance(hass, tmp_path, freezer, kind)


async def test_opening_the_door_keeps_a_chosen_time(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A sock added after "Finish earlier" and "Without dryer" undoes neither."""
    appliance, _ = await _appliance(
        hass, tmp_path, freezer, "home_connect", appliance_type="washing_machine", followup_minutes=150
    )
    await _press(hass, freezer, appliance, "EARLIER")
    await _press(hass, freezer, appliance, "NODRYER")
    chosen = _memory(hass).split(";")[4]
    opened, closed = "open", "closed"

    await appliance.set(appliance.door, opened)
    await appliance.set(appliance.remote, "off")
    freezer.move_to(MORNING + timedelta(minutes=5))
    await appliance.set(appliance.door, closed)
    await appliance.set(appliance.remote, "on")
    await tick_through(hass, freezer, 120)

    assert _waiting(hass)
    assert _memory(hass).split(";")[4] == chosen
    assert values(hass)["dryer"] == 1
    assert not appliance.starts


async def test_a_later_deadline_is_not_called_missed(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A start planned for the new deadline is in time, also where it is past the old one."""
    appliance, prices = await _with_deadline_helper(hass, tmp_path, freezer, "home_connect_local")
    prices.until = UNTIL_MIDNIGHT + timedelta(days=1)
    freezer.move_to(MORNING.replace(hour=14))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(waiting, "CHEAP_NIGHT", CHEAP_NIGHT.replace(hour=9))
        await appliance.set(DEADLINE_HELPER, "12:00:00")
        await tick_through(hass, freezer, 90)

    assert len(appliance.starts) == 1
    assert "after your deadline" not in appliance.messages[-1].data["message"]


@pytest.mark.parametrize(("kind", "how"), [("home_connect_local", "held"), ("home_connect_alt", "sent")])
async def test_a_deadline_moved_before_a_fixed_time_is_said(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, how: str
) -> None:
    """The time stays; that it is now too late is told."""
    appliance, _ = await _with_deadline_helper(hass, tmp_path, freezer, kind)
    await _press(hass, freezer, appliance, "EARLIER" if how == "held" else "SEND")
    planned = _memory(hass).split(";")[1]
    starts = len(appliance.starts)

    await appliance.set(DEADLINE_HELPER, "02:00:00")
    await tick_through(hass, freezer, 30)

    assert "planned time stays" in appliance.messages[-1].data["message"]
    assert appliance.messages[-1].data["data"]["tag"].endswith("_deadline")
    assert _memory(hass).split(";")[1] == planned
    assert len(appliance.starts) == starts


@pytest.mark.parametrize("button", [None, "EARLIER"], ids=["announced", "chosen"])
async def test_a_deadline_moved_before_a_plug_plan_is_said(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, button: str | None
) -> None:
    """A plan that does not wait keeps its time."""
    hass.states.async_set(DEADLINE_HELPER, "07:00:00")
    home, _ = await _setup_plug(hass, tmp_path, freezer, plan_time="09:00:00", must_finish_by_override=DEADLINE_HELPER)
    prices = Prices(hass)
    # Cheap is announced as it stands; a chosen time is one of its own
    prices.level = None if button else "cheap"
    freezer.move_to(MORNING)
    await home.set("input_button.plan", "2026-12-15T09:00:00+00:00")
    if button:
        action = next(
            each["action"]
            for each in home.messages[-1].data["data"]["actions"]
            if each["action"].startswith(f"TP_{button}_")
        )
        hass.bus.async_fire("mobile_app_notification_action", {"action": action})
        await hass.async_block_till_done()
    planned = _memory(hass)

    await home.set(DEADLINE_HELPER, "10:30:00")

    assert "planned time stays" in home.message
    assert _memory(hass) == planned


async def test_a_waiting_plug_plan_keeps_the_choice_about_the_dryer(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Tapped while the prices cannot be read it is answered, and the daily planning time plans with it."""
    home, switched = await _setup_plug(
        hass, tmp_path, freezer, plan_time="11:00:00", earliest_start="00:00:00", followup_minutes=150
    )
    prices = Prices(hass)
    freezer.move_to(MORNING)
    await home.set("input_button.plan", "2026-12-15T09:00:00+00:00")
    latest = _planned_start(hass)

    prices.fail = True
    await home.press("NODRYER", PLUG)
    assert "could not be read" in home.message
    assert _planned_start(hass) == latest

    prices.fail = False
    searches = len(prices.calls)
    await _to(hass, freezer, MORNING.replace(hour=11, minute=1))
    assert len(prices.calls) > searches
    without_dryer = 1
    assert values(hass)["dryer"] == without_dryer
    assert _planned_start(hass) == latest
    assert _waiting(hass)
    assert not switched


async def test_the_daily_planning_time_leaves_a_fixed_time_alone(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """It is there for a new load; the button still plans anew."""
    home, _ = await _setup_plug(hass, tmp_path, freezer, plan_time="11:00:00", earliest_start="00:00:00")
    prices = Prices(hass)
    prices.level = "cheap"
    freezer.move_to(MORNING.replace(hour=10, minute=30))
    await home.set("input_button.plan", "2026-12-15T09:30:00+00:00")
    planned = _memory(hass)
    searches = len(prices.calls)

    await _to(hass, freezer, MORNING.replace(hour=11, minute=1))
    assert (_memory(hass), len(prices.calls)) == (planned, searches)

    await home.set("input_button.plan", "2026-12-15T10:01:00+00:00")
    assert len(prices.calls) > searches


@pytest.mark.parametrize(
    ("earliest_start", "start", "late"),
    [
        pytest.param("04:00:00", 5, False, id="before_the_latest_start"),
        pytest.param("06:00:00", 6, True, id="after_the_latest_start"),
    ],
)
async def test_a_waiting_plug_plan_keeps_the_earliest_start(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, earliest_start: str, start: int, late: bool
) -> None:
    """The deadline does not move it before the plug may be switched on, and a late end is told."""
    home, switched = await _setup_plug(
        hass, tmp_path, freezer, plan_time="11:00:00", earliest_start=earliest_start, followup_minutes=150
    )
    Prices(hass)
    freezer.move_to(MORNING)
    await home.set("input_button.plan", "2026-12-15T09:00:00+00:00")

    assert _waiting(hass)
    expected = (MORNING + timedelta(days=1)).replace(hour=start, minute=0, second=0)
    assert _planned_start(hass) == expected
    assert ("after your deadline at 07:00" in home.message) is late
    assert not switched
