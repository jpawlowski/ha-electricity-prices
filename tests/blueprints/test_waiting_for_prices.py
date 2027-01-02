"""
The appliance blueprints asked before the prices reach the deadline.

They must not settle for the best of what is known in the morning: they plan again when tomorrow's prices arrive,
start at the latest safe time without them, and never start twice.
"""

from collections.abc import AsyncGenerator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.core import CoreState, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from tests.blueprints.memory import async_stop_memory, remembered, values

from . import test_appliance_home_connect_local as local
from .test_appliance_blueprints import (
    ALT,
    ALT_INPUTS,
    CONNECTION,
    CORE_DOOR,
    DOOR,
    OPERATION,
    PROGRAM,
    REMOTE,
    RUNTIME,
    Home,
    _setup,
    _setup_plug,
    tick_through,
)

BERLIN = ZoneInfo("Europe/Berlin")
MORNING = datetime(2026, 12, 15, 10, 0, tzinfo=BERLIN)
# What is known in the morning ends at midnight; the night after it is cheap, at three
UNTIL_MIDNIGHT = datetime(2026, 12, 16, tzinfo=BERLIN)
CHEAP_NIGHT = datetime(2026, 12, 16, 3, 0, tzinfo=BERLIN)
DEADLINE = datetime(2026, 12, 16, 7, 0, tzinfo=BERLIN)


@pytest.fixture(autouse=True)
async def stop_automation(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Cancel the pending "for" timers of the triggers when a test ends."""
    yield
    if hass.services.has_service("automation", "turn_off"):
        await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    await async_stop_memory(hass)


class Prices:
    """The find action of a source that has published up to a moment."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Replace the action the set-up registered."""
        self.until = UNTIL_MIDNIGHT
        # The level of every quarter hour, and whether the action fails
        self.level: str | None = None
        self.fail = False
        # The mean price of the best predicted window, where the home has a forecast
        self.predicted: float | None = None
        self.calls: list[dict[str, Any]] = []
        hass.services.async_register(
            "electricity_prices", "find_cheapest_block", self._find, supports_response=SupportsResponse.OPTIONAL
        )

    async def _find(self, call: ServiceCall) -> dict[str, Any]:
        self.calls.append(dict(call.data))
        if self.fail:
            raise HomeAssistantError("integration not ready")
        now = dt_util.now()
        end = dt_util.parse_datetime(str(call.data.get("must_finish_by") or call.data["search_end"]))
        assert end is not None
        hours, minutes, _ = str(call.data["duration"]).split(":")
        duration = timedelta(hours=int(hours), minutes=int(minutes))
        covered = self.until >= end
        # The cheap night once it is known; before that the best is an hour from now
        start = CHEAP_NIGHT if covered and now < CHEAP_NIGHT <= end - duration else now + timedelta(hours=1)
        start = min(start, end - duration)
        if "search_start" in call.data:
            start = max(start, dt_util.parse_datetime(str(call.data["search_start"])))  # type: ignore[type-var]
        quarters = [start + timedelta(minutes=15 * index) for index in range(int(duration / timedelta(minutes=15)))]
        ahead = self.predicted is not None and bool(call.data.get("include_forecast"))
        return {
            "success": True,
            "forecast_covers_range": self.predicted is not None,
            "based_on_forecast": ahead,
            "window_found": True,
            "price_unit": "ct/kWh",
            "currency": "EUR",
            "prices_known_until": self.until.isoformat(),
            "search_range_covered": covered,
            "latest_start": (end - duration).isoformat() if "must_finish_by" in call.data else None,
            "window": {
                "start": start.isoformat(),
                "price_mean": self.predicted if ahead else 14.25,
                "intervals": [
                    {"starts_at": each.isoformat(), "price": 14.25, "level": self.level} for each in quarters
                ],
            },
            "price_comparison": {"start_now": {"price_mean": 24.25, "price_difference": 10, "savings_percent": 41}},
        }


async def _to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, moment: datetime) -> None:
    """Move the clock up to a moment, by the minute for the last fifteen and in larger steps before."""
    while (left := moment - dt_util.now()) > timedelta():
        step = min(timedelta(minutes=5 if left > timedelta(minutes=15) else 1), left)
        await tick_through(hass, freezer, int(step.total_seconds()), step=int(step.total_seconds()))
    await hass.async_block_till_done()


async def _publish(hass: HomeAssistant, prices: Prices) -> None:
    prices.until = UNTIL_MIDNIGHT + timedelta(days=1)
    hass.bus.async_fire("electricity_prices_data_updated", {})
    await hass.async_block_till_done()


async def _restart(hass: HomeAssistant) -> None:
    # Off and on again while Home Assistant is not running yet, so that the start fires its trigger
    for service in ("turn_off", "turn_on"):
        if service == "turn_on":
            hass.set_state(CoreState.not_running)
        await hass.services.async_call("automation", service, {"entity_id": "all"}, blocking=True)
    await hass.async_start()
    await hass.async_block_till_done()


# ---- Smart plug


@pytest.fixture
async def plug(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> tuple[Home, list[ServiceCall], Prices]:
    """A washer planned at ten in the morning, to be done by seven tomorrow."""
    # The daily planning time would plan anew, which is its job; kept out of these days
    home, switched = await _setup_plug(hass, tmp_path, freezer, plan_time="09:00:00")
    prices = Prices(hass)
    freezer.move_to(MORNING)
    await home.set("input_button.plan", "2026-12-15T09:00:00+00:00")
    return home, switched, prices


def _planned_start(hass: HomeAssistant) -> datetime:
    return dt_util.utc_from_timestamp(remembered(hass)[0])


def _latest(prices: Prices) -> datetime:
    hours, minutes, _ = str(prices.calls[0]["duration"]).split(":")
    return DEADLINE - timedelta(hours=int(hours), minutes=int(minutes))


@pytest.mark.parametrize("publish", [True, False], ids=["prices_arrive", "prices_never_arrive"])
async def test_plug_waits_instead_of_settling(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    plug: tuple[Home, list[ServiceCall], Prices],
    publish: bool,
) -> None:
    """In the morning the start is the latest safe one; with the prices it moves into the cheap night."""
    home, switched, prices = plug
    assert _planned_start(hass) == _latest(prices)
    assert "not published yet" in home.message
    messages = len(home.messages)

    # Without a helper for the deadline, other states that change are no reason to search again
    searches = len(prices.calls)
    for value in ("1", "2", "3"):
        await home.set("sensor.something_else", value)
    assert len(prices.calls) == searches

    # The hour after the morning's search is not when it starts
    await _to(hass, freezer, MORNING.replace(hour=12))
    assert not switched

    if publish:
        await _to(hass, freezer, MORNING.replace(hour=13, minute=5))
        await _publish(hass, prices)
        assert _planned_start(hass) == CHEAP_NIGHT
        assert len(home.messages) == messages + 1
        start = CHEAP_NIGHT
    else:
        # Looking again changes nothing and says nothing
        await _to(hass, freezer, MORNING.replace(hour=14))
        assert len(home.messages) == messages
        start = _latest(prices)
    freezer.move_to(start - timedelta(minutes=2))
    await hass.async_block_till_done()
    assert not switched
    await _to(hass, freezer, start + timedelta(minutes=2))
    assert len(switched) == 1
    # More news about prices does not start it again
    await _publish(hass, prices)
    await _to(hass, freezer, start + timedelta(minutes=20))
    assert len(switched) == 1


async def test_plug_after_a_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plug: tuple[Home, list[ServiceCall], Prices]
) -> None:
    """The plan lives in the helper: a restart plans again with what is known then."""
    _, switched, prices = plug
    prices.until = UNTIL_MIDNIGHT + timedelta(days=1)
    # The news of the prices was missed while Home Assistant was down
    freezer.move_to(MORNING.replace(hour=15, minute=2))
    await _restart(hass)

    assert _planned_start(hass) == CHEAP_NIGHT
    assert not switched


async def test_plug_switched_on_by_hand_drops_the_plan(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plug: tuple[Home, list[ServiceCall], Prices]
) -> None:
    """A program that ran is not started a second time."""
    home, switched, prices = plug
    await home.set("switch.plug", "on")
    await _to(hass, freezer, dt_util.now() + timedelta(hours=3))
    await home.set("switch.plug", "off")
    assert "by hand" in home.message
    assert home.messages[-1].data["data"]["push"]["interruption-level"] == "time-sensitive"
    await _publish(hass, prices)
    await _to(hass, freezer, _latest(prices) + timedelta(minutes=5))

    assert not switched


# ---- Home Connect: the program is held back, as the appliance cannot move a delayed start


class Appliance:
    """One of the Home Connect appliances, loaded in the morning."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, kind: str) -> None:
        self.hass, self.freezer, self.kind = hass, freezer, kind
        self.starts: list[dict[str, Any]] = []
        self.messages: list[ServiceCall] = []
        self.operation = OPERATION if kind != "home_connect_local" else local.OPERATION
        alt = kind == "home_connect_alt"
        self.ready = f"{ALT}Ready" if alt else "ready"
        self.delayed = f"{ALT}DelayedStart" if alt else "delayedstart"
        self.run = f"{ALT}Run" if alt else "run"
        self.door = {"home_connect_local": local.DOOR, "home_connect": CORE_DOOR}.get(kind, DOOR)
        self.remote = local.REMOTE if kind == "home_connect_local" else REMOTE

    async def set(self, entity_id: str, state: str) -> None:
        self.hass.states.async_set(entity_id, state)
        await self.hass.async_block_till_done()

    async def load(self) -> None:
        """Remote Start on, then the door closed, and the grace time."""
        await self.set(self.remote, "on")
        await self.set(self.door, "closed" if self.kind == "home_connect" else "off")
        await tick_through(self.hass, self.freezer, 10)
        await self.hass.async_block_till_done()


async def _appliance(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, **extra: object
) -> tuple[Appliance, Prices]:
    appliance = Appliance(hass, freezer, kind)
    if kind == "home_connect_local":
        made = await local._setup(hass, tmp_path, freezer, **extra)  # noqa: SLF001
        appliance.starts, appliance.messages = made.starts, made.messages
    else:
        hass.states.async_set(CONNECTION, "on")
        door_open = "open" if kind == "home_connect" else "on"
        hass.states.async_set(appliance.door, door_open)
        hass.states.async_set(REMOTE, "off")
        hass.states.async_set(OPERATION, appliance.ready)
        hass.states.async_set(PROGRAM, "Dishcare.Dishwasher.Program.Eco50")
        hass.states.async_set(RUNTIME, "0")
        inputs = {**ALT_INPUTS, "door_sensor": appliance.door, **extra}
        if kind == "home_connect":
            del inputs["program_entity"]
        home = await _setup(hass, tmp_path, freezer, kind, inputs)
        appliance.messages = home.messages

        async def start(call: ServiceCall) -> None:
            appliance.starts.append(dict(call.data))
            hass.states.async_set(OPERATION, appliance.delayed)

        domain, service = (
            ("home_connect_alt", "start_program")
            if kind == "home_connect_alt"
            else ("home_connect", "start_selected_program")
        )
        hass.services.async_register(domain, service, start)
    prices = Prices(hass)
    freezer.move_to(MORNING)
    await appliance.load()
    return appliance, prices


def _delay(sent: Any) -> int:
    """Return the seconds of delay a program was sent with, in whatever form the integration takes it."""
    if isinstance(sent, list):
        return max((_delay(each) for each in sent), default=0)
    if not isinstance(sent, dict):
        return 0
    for key, value in sent.items():
        if str(key).endswith(("start_in", "finish_in", "relative")):
            return int(value["seconds"] if isinstance(value, dict) else value)
    if "relative" in str(sent.get("key", "")).lower():
        return int(sent["value"])
    return max((_delay(each) for each in sent.values()), default=0)


# For a behaviour in which the blueprints differ. The rest is the same in all three, which test_blueprint_templates.py
# checks, so one of them is enough there; the tests take turns.
HOME_CONNECT = ("home_connect_local", "home_connect_alt", "home_connect")


@pytest.mark.parametrize("publish", [True, False], ids=["prices_arrive", "prices_never_arrive"])
@pytest.mark.parametrize("kind", HOME_CONNECT)
async def test_home_connect_holds_the_program_back(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str, publish: bool
) -> None:
    """Nothing is sent in the morning; it goes out with the prices, or at the latest safe start."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, kind)
    assert not appliance.starts
    assert "not published yet" in appliance.messages[-1].data["message"]

    await _to(hass, freezer, MORNING.replace(hour=12))
    assert not appliance.starts

    if publish:
        await _to(hass, freezer, MORNING.replace(hour=13, minute=5))
        await _publish(hass, prices)
        await tick_through(hass, freezer, 90)
        assert len(appliance.starts) == 1
        assert _delay(appliance.starts[0]) > 10 * 3600
    else:
        await _to(hass, freezer, MORNING.replace(hour=15))
        assert not appliance.starts
        latest = _latest(prices)
        freezer.move_to(latest - timedelta(minutes=2))
        await hass.async_block_till_done()
        assert not appliance.starts
        await _to(hass, freezer, latest + timedelta(minutes=2))
        await tick_through(hass, freezer, 90)
        assert len(appliance.starts) == 1
        assert _delay(appliance.starts[0]) == 0

    await _publish(hass, prices)
    await _to(hass, freezer, dt_util.now() + timedelta(minutes=20))
    assert len(appliance.starts) == 1


@pytest.mark.parametrize("kind", [*HOME_CONNECT, "plug"])
async def test_a_dryer_does_not_make_a_waiting_washer_start_earlier(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str
) -> None:
    """The deadline is that of the washer; the dryer runs in the hours after, when somebody is awake."""
    inputs = {"appliance_type": "washing_machine", "followup_minutes": 150}
    if kind == "plug":
        home, _ = await _setup_plug(hass, tmp_path, freezer, plan_time="09:00:00", **inputs)
        prices = Prices(hass)
        freezer.move_to(MORNING)
        await home.set("input_button.plan", "2026-12-15T09:00:00+00:00")
        messages = home.messages
    else:
        appliance, prices = await _appliance(hass, tmp_path, freezer, kind, **inputs)
        messages = appliance.messages

    assert f"{_latest(prices):%H:%M}" in messages[-1].data["message"]


async def test_home_connect_after_a_restart(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A held program is sent after a restart, with what is known then."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, "home_connect")
    prices.until = UNTIL_MIDNIGHT + timedelta(days=1)
    freezer.move_to(MORNING.replace(hour=15, minute=2))
    await _restart(hass)
    await tick_through(hass, freezer, 90)

    assert len(appliance.starts) == 1


async def test_home_connect_started_at_the_appliance_meanwhile(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A program started by hand is not sent a second time."""
    appliance, prices = await _appliance(hass, tmp_path, freezer, "home_connect_alt")
    await appliance.set(appliance.operation, appliance.run)
    await tick_through(hass, freezer, 30)
    # The latest start it was held until is no price to compare the run with.
    assert values(hass).get("base", 0) == 0
    await appliance.set(appliance.operation, appliance.ready)
    await _publish(hass, prices)
    await _to(hass, freezer, _latest(prices) + timedelta(minutes=10))

    assert not appliance.starts


@pytest.mark.parametrize(("predicted", "waits"), [(10.0, True), (14.0, False)], ids=["clearly-cheaper", "a-hair"])
async def test_a_predicted_price_only_decides_whether_to_wait(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, predicted: float, waits: bool
) -> None:
    """A program is held for a clearly cheaper prediction, and never started for one."""
    appliance = Appliance(hass, freezer, "home_connect_local")
    made = await local._setup(hass, tmp_path, freezer)  # noqa: SLF001
    appliance.starts, appliance.messages = made.starts, made.messages
    prices = Prices(hass)
    prices.predicted = predicted
    freezer.move_to(MORNING)

    await appliance.load()
    await tick_through(hass, freezer, 60)

    if waits:
        assert not appliance.starts
        assert "Probably cheaper later" in appliance.messages[-1].data["message"]
    else:
        # The published window is as good as it gets: its time is sent, the predicted one never.
        assert len(appliance.starts) == 1
