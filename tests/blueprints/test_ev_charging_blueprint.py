"""The EV charging blueprint asked before the prices reach the deadline."""

from collections.abc import AsyncGenerator
from datetime import datetime, timedelta
from pathlib import Path
import shutil
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from homeassistant.core import CoreState, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from tests.blueprints.memory import async_setup_memory, async_stop_memory, values

from .test_appliance_blueprints import BLUEPRINTS, tick_through

BERLIN = ZoneInfo("Europe/Berlin")
# Asked in the morning for seven o'clock the next day; what is known ends at midnight
PLAN = datetime(2026, 12, 15, 10, 0, tzinfo=BERLIN)
MIDNIGHT = datetime(2026, 12, 16, tzinfo=BERLIN)
CHEAP_NIGHT = datetime(2026, 12, 16, 2, 0, tzinfo=BERLIN)
LATE_HOME = datetime(2026, 12, 16, 0, 30, tzinfo=BERLIN)
DEADLINE = datetime(2026, 12, 16, 7, 0, tzinfo=BERLIN)
LATEST = DEADLINE - timedelta(hours=2)
CHARGER = "switch.charger"


@pytest.fixture(autouse=True)
async def stop_automation(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Stop the script that waits when a test ends."""
    yield
    if hass.services.has_service("automation", "turn_off"):
        await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    await async_stop_memory(hass)


class Charger:
    """A charger, and a price source that has published up to a moment."""

    def __init__(self) -> None:
        """Nothing has happened yet."""
        self.until = MIDNIGHT
        self.level: str | None = None
        self.fail = False
        # A charger that does not react to being switched on
        self.dead = False
        # Fewer hours than asked for, or none at all
        self.shortened = False
        self.none = False
        self.messages: list[ServiceCall] = []
        self.on: list[datetime] = []
        self.calls: list[dict[str, Any]] = []


async def _setup(
    hass: HomeAssistant,
    tmp_path: Path,
    freezer: FrozenDateTimeFactory,
    level: str | None = None,
    shortened: bool = False,
    none: bool = False,
    **inputs: str,
) -> Charger:
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to(PLAN - timedelta(minutes=1))
    charger = Charger()
    # A test that reads them has registered its own already.
    if not hass.services.has_service("persistent_notification", "create"):
        async_mock_service(hass, "persistent_notification", "create")
    charger.level = level
    charger.shortened = shortened
    charger.none = none
    hass.config.config_dir = str(tmp_path)
    target = tmp_path / "blueprints" / "automation" / "electricity_prices"
    target.mkdir(parents=True)
    shutil.copy(BLUEPRINTS / "ev_charging.yaml", target)
    entry = MockConfigEntry(domain="electricity_prices", title="electricity_prices")
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", "electricity_prices", "price", config_entry=entry)

    async def find(call: ServiceCall) -> dict[str, Any]:
        charger.calls.append(dict(call.data))
        if charger.fail:
            raise HomeAssistantError("integration not ready")
        now = dt_util.now()
        end = dt_util.parse_datetime(call.data["must_finish_by"])
        assert end is not None
        covered = charger.until >= end
        start = (
            CHEAP_NIGHT
            if covered and now < CHEAP_NIGHT + timedelta(minutes=15)
            else min(now + timedelta(hours=1), end - timedelta(hours=2))
        )
        # Like the action, which begins with the quarter hour that is running
        start = max(start, now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0))
        segment = {"start": start.isoformat(), "end": (start + timedelta(hours=2)).isoformat(), "price_mean": 10}
        if charger.none:
            return {
                "success": True,
                "intervals_found": False,
                "search_range_covered": covered,
                "latest_start": (end - timedelta(hours=int(call.data["duration"][:2]))).isoformat(),
                "schedule": None,
            }
        return {
            "success": True,
            "relaxation_applied": charger.shortened,
            "intervals_found": True,
            "price_unit": "ct/kWh",
            "search_range_covered": covered,
            "latest_start": (end - timedelta(hours=2)).isoformat(),
            "schedule": {"segment_count": 1, "segments": [segment], "intervals": [{"level": charger.level}] * 8},
        }

    async def turn_on(call: ServiceCall) -> None:
        charger.on.append(dt_util.now())
        if not charger.dead:
            hass.states.async_set(CHARGER, "on")

    async def turn_off(call: ServiceCall) -> None:
        hass.states.async_set(CHARGER, "off")

    hass.services.async_register(
        "electricity_prices", "find_cheapest_hours", find, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register("switch", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)

    async def notify(call: ServiceCall) -> None:
        charger.messages.append(call)

    hass.services.async_register("notify", "phone", notify)
    hass.states.async_set(CHARGER, "off")
    await async_setup_memory(hass)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "EV",
                "use_blueprint": {
                    "path": "electricity_prices/ev_charging.yaml",
                    "input": {
                        "charger_switch": CHARGER,
                        "plan_time": "10:00:00",
                        "charge_duration": "02:00:00",
                        "search_start": "10:00:00",
                        "notify_service": "notify.phone",
                        **inputs,
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()
    await tick_through(hass, freezer, 90, fire_all=False)
    assert len(charger.calls) == 1
    return charger


async def _to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, moment: datetime) -> None:
    await tick_through(hass, freezer, int((moment - dt_util.now()).total_seconds()), step=60, fire_all=False)


async def _publish(hass: HomeAssistant, freezer: FrozenDateTimeFactory, charger: Charger) -> None:
    charger.until = MIDNIGHT + timedelta(days=1)
    hass.bus.async_fire("electricity_prices_data_updated", {})
    await tick_through(hass, freezer, 30, fire_all=False)


@pytest.mark.parametrize("publish", [True, False], ids=["prices_arrive", "prices_never_arrive"])
async def test_charging_waits_for_the_night(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, publish: bool
) -> None:
    """Nothing is charged in the morning; with the prices in the cheap night, without them just in time."""
    charger = await _setup(hass, tmp_path, freezer)
    await _to(hass, freezer, PLAN + timedelta(hours=3))
    assert not charger.on
    assert values(hass).get("waiting")

    if publish:
        await _publish(hass, freezer, charger)
        assert not values(hass).get("waiting")
        start = CHEAP_NIGHT
    else:
        start = LATEST
    await _to(hass, freezer, start + timedelta(minutes=5))

    assert len(charger.on) == 1
    assert start <= charger.on[0] < start + timedelta(minutes=5)


async def _restart(hass: HomeAssistant, freezer: FrozenDateTimeFactory, moment: datetime | None = None) -> None:
    """Stop the automation, and start it with Home Assistant, at once or at a later moment."""
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    hass.set_state(CoreState.not_running)
    if moment:
        freezer.move_to(moment)
    await hass.services.async_call("automation", "turn_on", {"entity_id": "all"}, blocking=True)
    await hass.async_start()
    await tick_through(hass, freezer, 30, fire_all=False)


async def test_charging_after_a_restart(hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory) -> None:
    """A plan that waited is taken up again; one that had charged is not."""
    charger = await _setup(hass, tmp_path, freezer)
    await _restart(hass, freezer)
    assert len(charger.calls) == 2

    await _publish(hass, freezer, charger)
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(hours=3))
    assert len(charger.on) == 1


async def test_a_charger_switched_on_by_hand_is_not_charged_again(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Somebody charges while the plan waits: the plan is dropped."""
    charger = await _setup(hass, tmp_path, freezer)
    hass.states.async_set(CHARGER, "on")
    await tick_through(hass, freezer, 420, step=60, fire_all=False)
    hass.states.async_set(CHARGER, "off")
    await _publish(hass, freezer, charger)
    await _to(hass, freezer, DEADLINE)

    assert not charger.on


def _told(charger: Charger, words: str) -> bool:
    return any(words in message.data["message"] for message in charger.messages)


async def test_a_search_that_fails_while_waiting_changes_nothing(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The action failing when new prices are announced does not end the run."""
    charger = await _setup(hass, tmp_path, freezer)
    charger.fail = True
    await _publish(hass, freezer, charger)
    assert values(hass).get("waiting")

    charger.fail = False
    await _publish(hass, freezer, charger)
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(minutes=5))
    assert len(charger.on) == 1


async def test_it_charges_in_time_when_the_action_keeps_failing(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """At the latest start the car is charged, with a plan or without one."""
    charger = await _setup(hass, tmp_path, freezer)
    charger.fail = True
    await _to(hass, freezer, LATEST + timedelta(minutes=5))

    assert len(charger.on) == 1
    assert LATEST <= charger.on[0] < LATEST + timedelta(minutes=5)
    assert _told(charger, "could not be read")
    await _to(hass, freezer, DEADLINE + timedelta(minutes=5))
    assert hass.states.get(CHARGER).state == "off"
    assert not values(hass).get("waiting")


async def test_a_charger_on_for_a_moment_is_no_charge(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Plugging the car in may switch the charger on by itself."""
    charger = await _setup(hass, tmp_path, freezer)
    hass.states.async_set(CHARGER, "on")
    await tick_through(hass, freezer, 60, fire_all=False)
    hass.states.async_set(CHARGER, "off")
    await _publish(hass, freezer, charger)
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(minutes=5))

    assert len(charger.on) == 1


async def test_a_deadline_moved_before_the_start_of_the_window(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The window is worked out again, start and end."""
    hass.states.async_set("input_datetime.ready_by", "07:00:00")
    charger = await _setup(hass, tmp_path, freezer, search_end_override="input_datetime.ready_by")
    # Before ten, when the window starts: today's nine is past, so it is tomorrow's
    hass.states.async_set("input_datetime.ready_by", "09:00:00")
    await tick_through(hass, freezer, 30, fire_all=False)
    moved = charger.calls[-1]

    assert dt_util.parse_datetime(moved["search_start"]) < dt_util.parse_datetime(moved["must_finish_by"])
    assert dt_util.parse_datetime(moved["must_finish_by"]) == DEADLINE.replace(hour=9)


async def test_a_marker_left_over_does_not_charge_days_later(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A plan whose deadline passed while Home Assistant was down is dropped, and that is said."""
    charger = await _setup(hass, tmp_path, freezer)
    await _restart(hass, freezer, PLAN + timedelta(days=3))

    # The daily planning time has passed too and plans anew; nothing charges for the old plan
    assert not charger.on
    assert _told(charger, "passed")


async def test_a_cheap_time_among_the_known_prices_is_charged_in(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A cheap hour before the publication is not passed over."""
    charger = await _setup(hass, tmp_path, freezer, level="cheap")
    assert not values(hass).get("waiting")
    await _to(hass, freezer, PLAN + timedelta(hours=1, minutes=5))

    assert len(charger.on) == 1


async def test_a_charger_that_does_not_switch_on_is_told(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Nobody should find an empty battery in the morning without a word."""
    charger = await _setup(hass, tmp_path, freezer)
    charger.dead = True
    await _to(hass, freezer, LATEST + timedelta(minutes=5))

    assert _told(charger, "did not switch on")


async def _replan(hass: HomeAssistant, freezer: FrozenDateTimeFactory, charger: Charger, state: str) -> None:
    """Plan again with the switch already as it is."""
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    hass.states.async_set(CHARGER, state)
    await tick_through(hass, freezer, 600, step=60, fire_all=False)
    await hass.services.async_call("automation", "turn_on", {"entity_id": "all"}, blocking=True)
    await hass.services.async_call("automation", "trigger", {"entity_id": "automation.ev"}, blocking=False)
    await tick_through(hass, freezer, 420, step=60, fire_all=False)


async def test_a_switch_that_was_on_before_the_plan_is_no_charge_by_hand(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Turning it off does not give up the plan."""
    charger = await _setup(hass, tmp_path, freezer)
    await _replan(hass, freezer, charger, "on")
    hass.states.async_set(CHARGER, "off")
    await _publish(hass, freezer, charger)
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(minutes=5))

    assert len(charger.on) == 1


@pytest.mark.parametrize("later", ["40", "unavailable"])
async def test_a_charger_on_without_the_battery_rising_is_no_charge(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, later: str
) -> None:
    """Where the level was read, no energy means no charge, also once the car is asleep."""
    hass.states.async_set("sensor.battery", "40")
    charger = await _setup(hass, tmp_path, freezer, battery_sensor="sensor.battery")
    hass.states.async_set("sensor.battery", later)
    hass.states.async_set(CHARGER, "on")
    await tick_through(hass, freezer, 420, step=60, fire_all=False)
    hass.states.async_set(CHARGER, "off")
    await _publish(hass, freezer, charger)
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(minutes=5))

    assert len(charger.on) == 1


async def test_a_shortened_charge_does_not_end_the_wait(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Cheap hours that leave a part out are not taken for the whole."""
    charger = await _setup(hass, tmp_path, freezer, level="cheap", shortened=True)

    assert values(hass).get("waiting")
    assert not charger.on


@pytest.mark.parametrize("service", ["notify.phone", ""])
async def test_without_charging_hours_it_charges_at_the_latest_start(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, service: str
) -> None:
    """Nothing found is no reason for an empty battery, and it is said even without a phone."""
    notes = async_mock_service(hass, "persistent_notification", "create")
    charger = await _setup(hass, tmp_path, freezer, notify_service=service)
    charger.none = True
    await _publish(hass, freezer, charger)
    charger.until = MIDNIGHT
    await _to(hass, freezer, LATEST + timedelta(minutes=5))

    assert len(charger.on) == 1
    assert _told(charger, "No charging hours") if service else notes


async def test_a_lost_connection_is_no_charge_by_hand(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A switch that comes back on was not switched on."""
    charger = await _setup(hass, tmp_path, freezer)
    await _replan(hass, freezer, charger, "on")
    hass.states.async_set(CHARGER, "unavailable")
    await tick_through(hass, freezer, 60, fire_all=False)
    hass.states.async_set(CHARGER, "on")
    await tick_through(hass, freezer, 900, step=60, fire_all=False)

    assert values(hass).get("waiting")


@pytest.mark.parametrize("found", [True, False], ids=["covered", "not_covered"])
async def test_a_charge_longer_than_the_window_waits_for_it(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, found: bool
) -> None:
    """Nothing is charged before the window begins."""
    charger = await _setup(hass, tmp_path, freezer, search_start="22:00:00", charge_duration="12:00:00", none=True)
    charger.until = MIDNIGHT + timedelta(days=1) if found else MIDNIGHT
    hass.bus.async_fire("electricity_prices_data_updated", {})
    window = PLAN.replace(hour=22)
    await _to(hass, freezer, window - timedelta(minutes=5))
    assert not charger.on

    # With the night unknown the latest start is waited for; before the window that is its beginning
    await _to(hass, freezer, window + timedelta(minutes=5))
    assert len(charger.on) == 1


async def test_taken_up_inside_the_cheap_hours_it_charges_at_once(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The first hours found began a moment ago; the charge still ends with them."""
    charger = await _setup(hass, tmp_path, freezer)
    charger.until = MIDNIGHT + timedelta(days=1)
    await _restart(hass, freezer, CHEAP_NIGHT + timedelta(minutes=10))
    assert len(charger.on) == 1

    await _to(hass, freezer, CHEAP_NIGHT + timedelta(hours=1, minutes=58))
    assert hass.states.get(CHARGER).state == "on"
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(hours=2, minutes=2))
    assert hass.states.get(CHARGER).state == "off"


@pytest.mark.parametrize(
    ("plan", "start", "begins", "ends"),
    [
        pytest.param("06:00", "22:00", PLAN.replace(hour=22), DEADLINE, id="in-the-morning-for-the-night"),
        pytest.param("18:00", "00:00", MIDNIGHT, DEADLINE, id="window-after-midnight"),
        pytest.param("03:00", "00:00", PLAN.replace(hour=3), DEADLINE - timedelta(days=1), id="inside-the-window"),
        pytest.param("00:30", "22:00", LATE_HOME - timedelta(days=1), DEADLINE - timedelta(days=1), id="late-home"),
    ],
)
async def test_the_window_that_follows_the_planning_time(
    hass: HomeAssistant,
    tmp_path: Path,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
    plan: str,
    start: str,
    begins: datetime,
    ends: datetime,
) -> None:
    """The charge belongs to the running night where it still fits, and to the coming one otherwise."""
    monkeypatch.setitem(globals(), "PLAN", PLAN.replace(hour=int(plan[:2]), minute=int(plan[3:])))
    charger = await _setup(hass, tmp_path, freezer, plan_time=f"{plan}:00", search_start=f"{start}:00")
    searched = dt_util.parse_datetime(charger.calls[0]["search_start"])

    assert searched is not None
    assert begins <= searched < begins + timedelta(minutes=2)
    assert dt_util.parse_datetime(charger.calls[0]["must_finish_by"]) == ends


@pytest.mark.parametrize(
    ("plan", "start", "deadline", "hours", "finish", "charged"),
    [
        pytest.param(PLAN, "10:00", "07:00:00", "2", DEADLINE, 0, id="as-planned"),
        # Past by then, so it is the next night's
        pytest.param(
            PLAN, "10:00", "01:00:00", "2", DEADLINE.replace(hour=1) + timedelta(days=1), 0, id="deadline-passed"
        ),
        # Planned in the running night: it stays there, whatever would fit into it by now
        pytest.param(LATE_HOME, "22:00", "07:00:00", "7", DEADLINE, 0, id="late-home-longer-charge"),
        pytest.param(
            LATE_HOME, "22:00", "02:20:00", "2", DEADLINE.replace(hour=2, minute=20), 1, id="late-home-earlier-deadline"
        ),
    ],
)
async def test_every_restart_continues_the_same_plan(
    hass: HomeAssistant,
    tmp_path: Path,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
    plan: datetime,
    start: str,
    deadline: str,
    hours: str,
    finish: datetime,
    charged: int,
) -> None:
    """A restart triggers the automation too, which must not make it the plan."""
    monkeypatch.setitem(globals(), "PLAN", plan)
    hass.states.async_set("input_datetime.ready_by", "07:00:00")
    hass.states.async_set("input_number.hours", "2")
    charger = await _setup(
        hass,
        tmp_path,
        freezer,
        plan_time=f"{plan:%H:%M:%S}",
        search_start=f"{start}:00",
        search_end_override="input_datetime.ready_by",
        charge_duration_override="input_number.hours",
    )
    await _restart(hass, freezer, CHEAP_NIGHT)
    hass.states.async_set("input_number.hours", hours)
    hass.states.async_set("input_datetime.ready_by", deadline)
    await tick_through(hass, freezer, 30, fire_all=False)
    for minutes in (10, 20):
        await _restart(hass, freezer, CHEAP_NIGHT + timedelta(minutes=minutes))

        assert dt_util.parse_datetime(charger.calls[-1]["must_finish_by"]) == finish
        assert len(charger.on) == charged


async def test_the_missing_integration_is_named_before_the_memory(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Without it there is no memory either, and the run must not end without a word."""
    charger = await _setup(hass, tmp_path, freezer)
    for service in ("get_automation_memory", "change_automation_memory", "find_cheapest_hours"):
        hass.services.async_remove("electricity_prices", service)
    registry = er.async_get(hass)
    for entity in list(registry.entities.values()):
        if entity.platform == "electricity_prices":
            registry.async_remove(entity.entity_id)
    # The daily plan of the setup still waits, and a single automation takes no second run.
    for service in ("turn_off", "turn_on"):
        await hass.services.async_call("automation", service, {"entity_id": "all"}, blocking=True)

    await hass.services.async_call("automation", "trigger", {"entity_id": "automation.ev"}, blocking=False)
    await tick_through(hass, freezer, 60, fire_all=False)

    assert _told(charger, "not installed")


async def test_a_waiting_plan_that_cannot_be_saved_is_said(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A restart would drop it."""
    notifications = async_mock_service(hass, "persistent_notification", "create")
    charger = await _setup(hass, tmp_path, freezer)

    async def unwritable(_call: ServiceCall) -> None:
        raise HomeAssistantError("unwritable")

    hass.services.async_register(
        "electricity_prices", "change_automation_memory", unwritable, supports_response=SupportsResponse.OPTIONAL
    )
    await _replan(hass, freezer, charger, "07:00:00")

    assert notifications


async def test_a_notify_service_that_is_gone_stops_neither_the_others_nor_the_charge(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Listed first, it ends only its own branch: the wait goes on and the planned charge runs."""
    charger = await _setup(hass, tmp_path, freezer, notify_service="notify.gone, notify.phone")

    await _replan(hass, freezer, charger, "off")
    # The message that it waits goes to the dashboard, where no missing action can end the run.
    await _publish(hass, freezer, charger)
    assert _told(charger, "charging sessions")
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(minutes=5))

    assert charger.on
