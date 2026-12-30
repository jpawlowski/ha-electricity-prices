"""The balcony battery blueprint, deciding with the real actions on invented price curves."""

from collections.abc import AsyncGenerator, Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
import shutil
from typing import Any
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed, async_mock_service
import yaml

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError
from custom_components.electricity_prices.const import DOMAIN
from homeassistant.core import CoreState, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

BLUEPRINT = (
    Path(__file__).parents[2]
    / "custom_components/electricity_prices/blueprints/automation/electricity_prices/balcony_battery.yaml"
)
SOC = "sensor.battery_soc"
POWER = "sensor.house_power"
SWITCH = "input_boolean.cooking"
MEMORY = "input_text.battery_memory"
PLAN = "input_text.battery_plan"
TODAY = "2026-06-01"


def evening_peak(_day: int, hour: int) -> float:
    """A flat day with four dear evening hours."""
    return 0.45 if 17 <= hour < 21 else 0.25


def flat(_day: int, hour: int) -> float:
    """Hardly any difference."""
    return 0.25 + 0.001 * (hour % 3)


def cheap_night(_day: int, hour: int) -> float:
    """A night worth charging in."""
    if hour < 6:
        return 0.18
    return 0.45 if 17 <= hour < 21 else 0.30


def mild_night(_day: int, hour: int) -> float:
    """A night that is cheaper, but not by enough to make up for the losses."""
    if hour < 6:
        return 0.25
    return 0.36 if 17 <= hour < 21 else 0.30


def negative_noon(_day: int, hour: int) -> float:
    """Sunshine pushes the price below zero."""
    if 12 <= hour < 15:
        return -0.05
    return 0.40 if 17 <= hour < 21 else 0.25


class Home:
    """The faked battery and everything the automation did to it."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        """Record the actions."""
        self.hass = hass
        self.freezer = freezer
        self.ran = {name: async_mock_service(hass, "test", name) for name in ("cover", "hold", "charge")}
        self.commands: list[str] = []
        self.ticks = 0
        self.event: dict[str, str | None] = {}
        for name in self.ran:
            hass.services.async_register("test", name, lambda call: self.commands.append(call.service))

    @property
    def memory(self) -> list[str]:
        """Return the fields of the memory helper."""
        return self.hass.states.get(MEMORY).state.split("|")

    @property
    def block(self) -> tuple[str, str] | None:
        """Return the planned charging block as day and time, or nothing."""
        start, end = (int(stamp) for stamp in self.hass.states.get(PLAN).state.split("|")[2:4])
        if not start:
            return None
        first, last = (
            dt_util.as_local(dt_util.utc_from_timestamp(stamp)).strftime("%d %H:%M") for stamp in (start, end)
        )
        return first, last

    async def run(self, at: str | None = None, *, soc: float | str | None = None) -> str:
        """Let the automation decide, at a time of the day, and return the mode it keeps."""
        if at:
            self.freezer.move_to(f"{at if ' ' in at else f'{TODAY} {at}'}:10+02:00")
        self.ticks += 1
        value = self.hass.states.get(SOC).state if soc is None else str(soc)
        self.hass.states.async_set(SOC, value, {"tick": self.ticks})
        await self.hass.async_block_till_done()
        return self.memory[0]

    async def new_prices(self) -> None:
        """Tell the automation that prices arrived."""
        self.hass.bus.async_fire("electricity_prices_data_updated", self.event)
        await self.hass.async_block_till_done()

    async def live_through(self, start: str, end: str, *, soc: float) -> list[tuple[str, str, int]]:
        """Run every quarter hour with a 2 kWh battery at 200 W, and return when the mode changed."""
        # What a quarter hour does to the state of charge, and where it stops.
        steps = {"charge": (0.8 * 0.25 * 0.75**0.5 / 2 * 100, 80.0), "cover": (-0.2 * 0.25 / 0.75**0.5 / 2 * 100, 10.0)}
        at = datetime.fromisoformat(start)
        changes: list[tuple[str, str, int]] = []
        while at < datetime.fromisoformat(end):
            self.hass.states.async_set("sun.sun", "above_horizon" if 6 <= at.hour < 21 else "below_horizon")
            self.freezer.move_to(at + timedelta(seconds=40))
            async_fire_time_changed(self.hass)
            await self.hass.async_block_till_done()
            mode = await self.run(soc=round(soc, 1))
            changes += [(at.strftime("%d %H:%M"), mode, round(soc))] * (not changes or changes[-1][1] != mode)
            step, limit = steps.get(mode, (0.0, soc))
            soc = (min if step > 0 else max)(limit, soc + step) if step else soc
            at += timedelta(minutes=15)
        return changes

    async def wait(self, minutes: int) -> None:
        """Let time pass, so that the pending timers of the triggers end."""
        self.freezer.tick(timedelta(minutes=minutes))
        async_fire_time_changed(self.hass)
        await self.hass.async_block_till_done()


@pytest.fixture(autouse=True)
async def stop_automation(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Cancel the pending triggers when a test ends."""
    yield
    if hass.services.has_service("automation", "turn_off"):
        await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)


@pytest.fixture
def curve() -> Iterator[dict[str, Any]]:
    """Replace the prices the mocked source delivers."""
    chosen: dict[str, Any] = {"price": evening_peak, "last_day": 1}

    def intervals(first_day: datetime, days: int) -> list[dict[str, Any]]:
        result = []
        for index in range(days * 96):
            starts_at = first_day + timedelta(minutes=15 * index)
            day = (starts_at.date() - datetime.fromisoformat(TODAY).date()).days
            # Never more than tomorrow is published.
            if day > chosen["last_day"]:
                continue
            total = chosen["price"](day, starts_at.hour)
            result.append(
                {"startsAt": starts_at.isoformat(), "total": total, "energy": total, "tax": 0.0, "level": "NORMAL"}
            )
        return result

    with patch("tests.conftest._intervals", intervals):
        yield chosen


Setup = Callable[..., Any]


@pytest.fixture
async def setup(
    hass: HomeAssistant,
    tmp_path: Path,
    freezer: FrozenDateTimeFactory,
    curve: dict[str, Any],
    config_entry: MockConfigEntry,
    mock_api: AsyncMock,
) -> AsyncGenerator[Setup]:
    """Return a function that sets up the integration and the automation."""

    async def build(
        price: Callable[[int, int], float] = evening_peak,
        *,
        at: str = "10:00",
        soc: float = 30,
        tomorrow: bool = True,
        memory: str = "",
        plan: str = "",
        helper_length: int = 255,
        restart: bool = False,
        **inputs: Any,
    ) -> Home:
        await hass.config.async_set_time_zone("Europe/Berlin")
        freezer.move_to(f"{TODAY} {at}:00+02:00")
        curve.update(price=price, last_day=1 if tomorrow else 0)
        hass.states.async_set(SOC, str(soc))
        hass.states.async_set(POWER, "300")
        hass.states.async_set(SWITCH, "off")
        hass.states.async_set("sun.sun", "above_horizon" if 6 <= int(at[:2]) < 21 else "below_horizon")

        config_entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
        [device] = dr.async_entries_for_config_entry(dr.async_get(hass), config_entry.entry_id)

        hass.config.config_dir = str(tmp_path)
        target = tmp_path / "blueprints" / "automation" / DOMAIN
        target.mkdir(parents=True)
        shutil.copy(BLUEPRINT, target)
        home = Home(hass, freezer)
        home.event = {"entry_id": config_entry.entry_id, "subentry_id": device.config_subentry_id}
        helpers = {
            "battery_memory": {"max": 255, "initial": memory},
            "battery_plan": {"max": helper_length, "initial": plan},
        }
        assert await async_setup_component(hass, "input_text", {"input_text": helpers})
        if restart:
            hass.set_state(CoreState.not_running)
        actions = {f"{name}_actions": [{"action": f"test.{name}"}] for name in home.ran}
        assert await async_setup_component(
            hass,
            "automation",
            {
                "automation": {
                    "alias": "Battery",
                    "use_blueprint": {
                        "path": f"{DOMAIN}/balcony_battery.yaml",
                        "input": {
                            "home": device.id,
                            "soc_sensor": SOC,
                            "memory_helper": MEMORY,
                            "plan_helper": PLAN,
                            **actions,
                            **inputs,
                        },
                    },
                }
            },
        )
        await hass.async_block_till_done()
        assert hass.states.get("automation.battery").state == "on"
        return home

    yield build
    await hass.config_entries.async_unload(config_entry.entry_id)


async def test_the_energy_is_kept_for_the_evening_peak(setup: Setup) -> None:
    """30 % of 2 kWh last a bit under two hours: the dear ones."""
    home = await setup()

    assert await home.run() == "hold"
    assert await home.run("16:45") == "hold"
    assert await home.run("17:00") == "cover"
    # Until there is a plan, it covers.
    assert home.commands == ["cover", "hold", "cover"]


async def test_a_flat_day_is_covered_throughout(setup: Setup) -> None:
    """Nothing is worth switching for."""
    home = await setup(flat)

    for at in ("10:00", "12:00", "18:00", "23:00"):
        assert await home.run(at) == "cover"

    assert home.commands == ["cover"]


async def test_deciding_asks_for_no_prices(setup: Setup, mock_api: AsyncMock) -> None:
    """Only planning does, also while tomorrow is not published."""
    home = await setup(at="10:00", tomorrow=False)
    await home.run()
    asked = []
    home.hass.bus.async_listen("call_service", lambda event: asked.append(event.data["service"]))

    for minute in range(20):
        await home.run(f"10:{minute:02d}", soc=30 - minute % 2)

    assert "plan_battery" not in asked
    await home.new_prices()
    assert asked.count("plan_battery") == 1


async def test_an_outage_does_not_cost_the_prices_of_today(setup: Setup, mock_api: AsyncMock) -> None:
    """Tomorrow is asked for on its own; the source failing there leaves the plan of today."""
    home = await setup(tomorrow=False)
    await home.run()
    planned = home.hass.states.get(PLAN).state

    mock_api.side_effect = ElectricityPricesApiClientTransientError("down")
    await home.new_prices()

    assert home.hass.states.get(PLAN).state == planned
    assert await home.run("17:00") == "cover"


async def test_one_block_is_charged_in_a_cheap_night(setup: Setup) -> None:
    """The block is planned in the afternoon, charged at night and left alone once full."""
    home = await setup(cheap_night, at="14:00", soc=10, charge_from_grid=True)
    await home.run()
    block = home.block
    assert block
    assert block[0].startswith("02 0")

    assert await home.run(f"2026-06-02 {block[0][3:]}", soc=10) == "charge"
    assert await home.run(soc=80) == "hold"
    for soc in (79, 80, 79):
        assert await home.run(soc=soc) == "hold"

    assert home.block is None
    assert home.memory[3] == "2026-06-02"
    assert home.commands[-2:] == ["charge", "hold"]


async def test_turning_grid_charging_off_ends_the_block(setup: Setup) -> None:
    """A stored block does not outlive the option."""
    start = int(datetime.fromisoformat(f"{TODAY}T02:00:00+02:00").timestamp())
    plan = f"{start}|L{'z' * 96}|{start}|{start + 7200}"
    home = await setup(cheap_night, at="02:30", soc=40, memory=f"charge|{start}|charging||0|0|0|0|0", plan=plan)

    # Planned anew, and the cheap hour is no longer one to use the battery in.
    assert await home.run() == "hold"
    assert home.block is None
    # First the stored plan without the block, then what the new plan changes.
    assert home.commands == ["cover", "hold"]


async def test_no_second_block_on_the_same_day(setup: Setup) -> None:
    """After a charge at night, the cheap noon of that day is left alone."""
    home = await setup(negative_noon, at="08:00", memory=f"hold|0|keep|{TODAY}|0|0|0|0|0", charge_from_grid=True)

    await home.run()

    assert home.block
    assert home.block[0].startswith("02 12")


async def test_a_negative_noon_is_charged(setup: Setup) -> None:
    """Being paid for charging pays for any evening."""
    home = await setup(negative_noon, at="09:00", charge_from_grid=True)

    await home.run()
    assert home.block
    assert home.block[0].startswith("01 1")

    assert await home.run(home.block[0][3:]) == "charge"


@pytest.mark.parametrize(
    ("efficiency", "charges"),
    [pytest.param(75, False, id="losses-eat-the-difference"), pytest.param(95, True, id="hardly-any-losses")],
)
async def test_the_losses_decide_whether_charging_pays(setup: Setup, efficiency: int, charges: bool) -> None:
    """25 ct at night against 36 ct in the evening: at 75 % a kWh costs 33 ct, plus the advantage of 5 ct."""
    home = await setup(mild_night, at="14:00", soc=10, charge_from_grid=True, efficiency=efficiency)

    await home.run()

    assert (home.block is not None) is charges


async def test_stored_energy_takes_the_dearest_hours_first(setup: Setup) -> None:
    """With 60 % in the battery nothing dear enough is left to buy for."""

    def price(_day: int, hour: int) -> float:
        if hour < 6:
            return 0.18
        return 0.45 if 17 <= hour < 21 else 0.22

    empty = await setup(price, at="13:50", soc=10, tomorrow=False, charge_from_grid=True)
    await empty.run()
    assert empty.block

    await empty.run(soc=60)
    await empty.new_prices()
    assert empty.block is None


async def test_a_cheap_block_that_nothing_dear_follows_does_not_hide_one_that_pays(setup: Setup) -> None:
    """The cheapest hours are the last ones known."""

    def price(day: int, hour: int) -> float:
        if day and hour >= 22:
            return 0.10
        if hour < 6:
            return 0.18
        return 0.45 if 17 <= hour < 21 else 0.30

    home = await setup(price, at="14:00", soc=10, charge_from_grid=True)

    await home.run()

    assert home.block
    assert home.block[0].startswith("02 0")


async def test_before_a_block_only_what_can_be_bought_back_cheaper_is_used(setup: Setup) -> None:
    """Energy used at 22 ct would have to be bought again for 18 ct and a quarter more."""

    def price(_day: int, hour: int) -> float:
        if hour < 6:
            return 0.18
        return 0.45 if 17 <= hour < 21 else 0.22

    home = await setup(price, at="21:00", soc=30, charge_from_grid=True)

    assert await home.run() == "hold"
    assert home.block


async def test_at_the_reserve_it_holds_at_once(setup: Setup) -> None:
    """No minimum time delays that; covering again takes a little more than the reserve and waits its time."""
    home = await setup(at="17:00")
    assert await home.run() == "cover"

    assert await home.run("17:01", soc=10) == "hold"
    assert await home.run("17:40", soc=12) == "hold"
    assert await home.run("17:41", soc=14) == "hold"
    assert await home.run("18:02", soc=14) == "cover"


@pytest.mark.timeout(90)  # A run every minute for six hours.
async def test_sun_at_the_reserve_does_not_switch_every_few_minutes(setup: Setup) -> None:
    """1 kWh, 600 W drawn and 300 W of sun at a flat price: what the sun adds is soon used up again."""
    home = await setup(flat, at="10:00", soc=14, capacity=1, consumption=600)
    soc, at = 14.0, datetime.fromisoformat(f"{TODAY}T10:00:00+02:00")
    # Per minute in percent of 1 kWh: the sun charges a holding battery and makes up half of what covering draws.
    step = {"hold": 0.3 / 60 * 0.75**0.5 * 100, "cover": -0.3 / 60 / 0.75**0.5 * 100}

    for minute in range(6 * 60):
        home.freezer.move_to(at + timedelta(minutes=minute, seconds=10))
        soc += step[await home.run(soc=round(soc, 1))]

    assert 2 <= len(home.commands) <= 14


async def test_without_tomorrow_the_rest_of_today_counts(setup: Setup) -> None:
    """There is nothing to charge for yet, and the dear hours of today still get the energy."""
    home = await setup(at="10:00", tomorrow=False)

    assert await home.run() == "hold"
    assert home.block is None
    assert await home.run("18:00") == "cover"


@pytest.mark.parametrize(("at", "mode"), [("12:00", "cover"), ("23:00", "hold")])
async def test_a_full_battery_makes_room_while_the_sun_is_up(setup: Setup, at: str, mode: str) -> None:
    """At night it keeps its energy for the next evening."""
    home = await setup(
        lambda day, hour: 0.45 if day and 17 <= hour < 21 else 0.2 + 0.25 * (hour == 3), at=at, consumption=500
    )

    assert await home.run(soc=95) == mode


async def test_the_pause_also_stops_making_room(setup: Setup) -> None:
    """Cooking with a full battery at noon."""
    home = await setup(at="12:00", soc=95, pause_entity=SWITCH)
    assert await home.run() == "cover"

    home.hass.states.async_set(SWITCH, "on")
    await home.hass.async_block_till_done()

    assert home.memory[0] == "hold"


async def test_a_pause_ends_a_charge_for_good(setup: Setup) -> None:
    """One block, in one piece."""
    start = int(datetime.fromisoformat(f"{TODAY}T02:00:00+02:00").timestamp())
    plan = f"{start}|L{'z' * 96}|{start}|{start + 7200}"
    home = await setup(
        cheap_night,
        at="02:30",
        soc=40,
        memory=f"charge|{start}|charging||0|0|0|0|0",
        plan=plan,
        charge_from_grid=True,
        pause_entity=SWITCH,
    )
    assert await home.run() == "charge"

    for state in ("on", "off"):
        home.hass.states.async_set(SWITCH, state)
        await home.hass.async_block_till_done()
        assert home.memory[0] == "hold"
    # What is planned instead is for another day.
    assert home.block is None or home.block[0].startswith("02")
    assert home.memory[3] == TODAY


async def test_a_large_consumer_pauses_the_discharging(setup: Setup) -> None:
    """The pause starts and ends after the times set."""
    home = await setup(at="18:00", power_sensor=POWER)
    assert await home.run() == "cover"

    home.hass.states.async_set(POWER, "3000")
    await home.hass.async_block_till_done()
    assert home.memory[0] == "cover"
    for _ in range(3):
        await home.wait(1)
    assert home.memory[0] == "hold"

    home.hass.states.async_set(POWER, "300")
    await home.hass.async_block_till_done()
    for _ in range(4):
        await home.wait(1)
    assert home.memory[0] == "hold"
    for _ in range(3):
        await home.wait(1)
    assert home.memory[0] == "cover"
    assert home.commands == ["cover", "hold", "cover"]


async def test_a_command_that_fails_is_sent_again(setup: Setup) -> None:
    """The end of a pause is not lost with it."""
    home = await setup(at="18:00", pause_entity=SWITCH)
    await home.run()
    home.hass.states.async_set(SWITCH, "on")
    await home.hass.async_block_till_done()

    failures = [True]

    def cover(_call: ServiceCall) -> None:
        if failures:
            failures.pop()
            raise HomeAssistantError("offline")
        home.commands.append("cover")

    home.hass.services.async_register("test", "cover", cover)
    home.hass.states.async_set(SWITCH, "off")
    await home.hass.async_block_till_done()
    assert home.memory[0] == "unknown"

    assert await home.run("18:01") == "cover"
    assert home.commands == ["cover", "hold", "cover"]


async def test_after_a_restart_the_command_is_sent_again(setup: Setup) -> None:
    """The block is in the helpers; the device may have forgotten its mode."""
    start = int(datetime.fromisoformat(f"{TODAY}T02:00:00+02:00").timestamp())
    plan = f"{start}|L{'z' * 96}|{start}|{start + 7200}"
    memory = f"charge|{start}|charging||0|0|0|0|0"
    home = await setup(cheap_night, at="02:30", soc=40, memory=memory, plan=plan, restart=True, charge_from_grid=True)

    await home.hass.async_start()
    await home.hass.async_block_till_done()

    assert home.commands == ["charge"]
    assert home.block == ("01 02:00", "01 04:00")


async def test_a_command_is_taken_back_although_its_second_step_failed(setup: Setup) -> None:
    """The first step started the charging, so the device charges, whatever the memory would like to think."""
    start = int(datetime.fromisoformat(f"{TODAY}T02:00:00+02:00").timestamp())
    plan = f"{start}|L{'z' * 96}|{start}|{start + 7200}|s"
    home = await setup(
        cheap_night,
        at="02:30",
        soc=40,
        memory="hold|0|keep||0|0|0|0|0",
        plan=plan,
        charge_from_grid=True,
        charge_actions=[{"action": "test.charge"}, {"action": "test.confirm"}],
    )

    def confirm(_call: ServiceCall) -> None:
        raise HomeAssistantError("offline")

    home.hass.services.async_register("test", "confirm", confirm)
    assert await home.run() == "unknown"
    assert home.commands == ["charge"]

    assert await home.run("04:00") == "hold"
    assert home.commands == ["charge", "cover", "hold"]


async def test_a_command_that_fails_after_a_restart_is_sent_again(setup: Setup) -> None:
    """The stored mode does not say that the device took it."""
    start = int(datetime.fromisoformat(f"{TODAY}T10:00:00+02:00").timestamp())
    plan = f"{start}|L{'0' * 28}{'z' * 16}{'0' * 40}|0|0|s"
    home = await setup(at="10:00", memory="hold|0|keep||0|0|0|0|0", plan=plan, restart=True)
    failures = [True]

    def hold(_call: ServiceCall) -> None:
        if failures:
            failures.pop()
            raise HomeAssistantError("offline")
        home.commands.append("hold")

    home.hass.services.async_register("test", "hold", hold)
    await home.hass.async_start()
    await home.hass.async_block_till_done()
    assert home.memory[0] == "unknown"

    assert await home.run("10:01") == "hold"
    assert home.commands == ["hold"]


async def test_a_block_is_planned_once_the_state_of_charge_is_back(setup: Setup) -> None:
    """At the start of Home Assistant the battery often answers later than the prices."""
    home = await setup(cheap_night, at="14:00", soc=10, charge_from_grid=True)
    await home.run(soc="unavailable")
    assert home.block is None

    await home.run(soc=10)

    assert home.block


async def test_a_charge_goes_on_while_the_state_of_charge_is_missing(setup: Setup) -> None:
    """One block in one piece; the battery stops at full on its own."""
    start = int(datetime.fromisoformat(f"{TODAY}T02:00:00+02:00").timestamp())
    plan = f"{start}|L{'z' * 96}|{start}|{start + 7200}|s"
    home = await setup(cheap_night, at="02:30", soc=40, plan=plan, charge_from_grid=True)
    assert await home.run() == "charge"

    assert await home.run("02:45", soc="unavailable") == "charge"
    assert await home.run("04:00") == "cover"
    assert home.commands == ["charge", "cover"]


async def test_prices_of_another_home_change_nothing(setup: Setup) -> None:
    """The event says whose prices arrived."""
    home = await setup(cheap_night, at="14:00", soc=10, charge_from_grid=True)
    await home.run()
    planned = home.block

    home.event = {"entry_id": "another", "subentry_id": "home"}
    await home.run(soc=75)
    await home.new_prices()

    assert home.block == planned


async def test_a_block_does_not_start_in_the_running_quarter_hour(setup: Setup) -> None:
    """Most of it may be over."""
    home = await setup(negative_noon, at="12:14", charge_from_grid=True)

    await home.run("12:14")

    assert home.block
    assert home.block[0] == "01 12:15"


async def test_a_short_tail_does_not_hide_the_block_that_saves_most(setup: Setup) -> None:
    """A cheaper block late in the evening leaves one dear hour, the night block a whole evening."""

    def price(day: int, hour: int) -> float:
        if not day:
            return 0.30
        if hour < 6:
            return 0.18
        if hour == 22:
            return 0.10
        return 0.45 if 17 <= hour < 21 or hour == 23 else 0.30

    home = await setup(price, at="14:00", soc=10, charge_from_grid=True)

    await home.run()

    assert home.block
    assert home.block[0].startswith("02 0")


async def test_a_helper_that_is_too_short_is_named(setup: Setup) -> None:
    """The default length of a text helper does not hold two days of prices."""
    home = await setup(at="17:00", helper_length=100)
    notes = async_mock_service(home.hass, "persistent_notification", "create")

    assert await home.run() == "cover"
    await home.run("17:01")

    assert len(notes) == 1
    assert "255" in notes[0].data["message"]


async def test_a_sensor_in_kilowatts_pauses(setup: Setup) -> None:
    """The threshold is in watts."""
    home = await setup(at="18:00", power_sensor=POWER, pause_after=0)
    home.hass.states.async_set(POWER, "3", {"unit_of_measurement": "kW"})

    assert await home.run() == "hold"


async def test_its_own_charging_does_not_pause_it(setup: Setup) -> None:
    """A meter of the house sees the charger too."""
    start = int(datetime.fromisoformat(f"{TODAY}T02:00:00+02:00").timestamp())
    plan = f"{start}|L{'z' * 96}|{start}|{start + 7200}|s"
    home = await setup(
        cheap_night, at="02:30", soc=40, plan=plan, charge_from_grid=True, power_sensor=POWER, pause_after=0
    )
    assert await home.run() == "charge"

    home.hass.states.async_set(POWER, "2000")

    assert await home.run("02:31") == "charge"
    home.hass.states.async_set(POWER, "3000")
    assert await home.run("02:32") == "hold"


async def test_a_charge_that_never_began_does_not_start_without_a_state_of_charge(setup: Setup) -> None:
    """The first action failed: nothing is charging."""
    start = int(datetime.fromisoformat(f"{TODAY}T02:00:00+02:00").timestamp())
    plan = f"{start}|L{'z' * 96}|{start}|{start + 7200}|s"
    home = await setup(
        cheap_night, at="02:30", soc=40, memory="hold|0|keep||0|0|0|0|0|0", plan=plan, charge_from_grid=True
    )

    def charge(_call: ServiceCall) -> None:
        raise HomeAssistantError("offline")

    home.hass.services.async_register("test", "charge", charge)
    assert await home.run() == "unknown"

    assert await home.run("02:31", soc="unavailable") == "cover"


async def test_a_failed_plan_keeps_the_stored_one_and_is_tried_again(setup: Setup) -> None:
    """Also the search that is still due; ten minutes later the action is asked anew."""
    home = await setup(cheap_night, at="14:00", soc=10, charge_from_grid=True)
    await home.run(soc="unavailable")
    planned = home.hass.states.get(PLAN).state
    assert planned.endswith("|w")

    async def failing(_call: ServiceCall) -> None:
        raise HomeAssistantError("source down")

    original = home.hass.services.async_services()[DOMAIN]["plan_battery"].job.target
    home.hass.services.async_register(DOMAIN, "plan_battery", failing, supports_response=SupportsResponse.ONLY)
    await home.run("14:01", soc=10)
    assert home.hass.states.get(PLAN).state == planned

    home.hass.services.async_register(DOMAIN, "plan_battery", original, supports_response=SupportsResponse.ONLY)
    await home.run("14:05")
    assert home.block is None
    await home.run("14:12")
    assert home.block


async def test_a_missing_memory_helper_is_named(setup: Setup) -> None:
    """Without it nothing can be remembered."""
    home = await setup(at="17:00", memory_helper="input_text.not_there")
    notes = async_mock_service(home.hass, "persistent_notification", "create")

    home.freezer.move_to(f"{TODAY}T17:07:05+02:00")
    async_fire_time_changed(home.hass)
    await home.hass.async_block_till_done()

    assert "input_text.not_there" in notes[0].data["message"]
    assert home.commands[-1] == "cover"


async def test_a_reserve_above_the_level_to_charge_to_is_named(setup: Setup) -> None:
    """Charging could never be used."""
    home = await setup(at="17:00", charge_from_grid=True, reserve=30, charge_up_to=25)
    notes = async_mock_service(home.hass, "persistent_notification", "create")

    assert await home.run() == "cover"
    await home.run("17:01")

    assert len(notes) == 1
    assert "30 %" in notes[0].data["message"]


def _running_block() -> tuple[str, str]:
    """Return memory and plan of a charge from 02:00 to 04:00."""
    start = int(datetime.fromisoformat(f"{TODAY}T02:00:00+02:00").timestamp())
    return f"charge|{start}|charging||0|0|0|0|0|0", f"{start}|L{'z' * 96}|{start}|{start + 7200}|s"


@pytest.mark.parametrize("restart", [False, True], ids=["running", "after-a-restart"])
async def test_a_block_ends_although_the_action_is_not_there(setup: Setup, restart: bool) -> None:
    """After an update the integration may fail to load: the command comes from the stored plan, before planning."""
    memory, plan = _running_block()
    home = await setup(
        cheap_night, at="02:30", soc=40, memory=memory, plan=plan, charge_from_grid=True, restart=restart
    )
    home.hass.services.async_remove(DOMAIN, "plan_battery")
    if restart:
        await home.hass.async_start()
        await home.hass.async_block_till_done()

    await home.run("04:00")

    # All quarter hours of the stored plan are alike, so what ends the charge is covering.
    assert home.commands[-1] == "cover"
    assert home.memory[0] == "cover"


async def test_a_state_of_charge_above_a_hundred_still_ends_a_block(setup: Setup) -> None:
    """Some batteries report 101 %."""
    memory, plan = _running_block()
    home = await setup(cheap_night, at="02:30", soc=40, memory=memory, plan=plan, charge_from_grid=True)

    await home.run(soc=101)

    assert home.commands[-1] != "charge"
    assert home.memory[0] in {"hold", "cover"}
    assert home.block is None or home.block[0] != "01 02:00"


async def test_a_failed_charge_command_does_not_raise_the_pause_threshold(setup: Setup) -> None:
    """Nothing charges, so 2 kW of the house are a large consumer."""
    _, plan = _running_block()
    home = await setup(
        cheap_night,
        at="02:30",
        soc=40,
        memory="unknown|0|charging||0|0|0|0|0|0",
        plan=plan,
        charge_from_grid=True,
        power_sensor=POWER,
        pause_after=0,
    )
    home.hass.states.async_set(POWER, "2000")

    assert await home.run() == "hold"


@pytest.mark.parametrize("problem", ["no_state_of_charge", "action_fails"])
async def test_without_data_the_battery_covers_the_consumption(setup: Setup, problem: str) -> None:
    """The device then does what it does without the automation."""
    home = await setup(**({"home": "unknown"} if problem == "action_fails" else {}))
    soc = "unavailable" if problem == "no_state_of_charge" else 30

    assert await home.run(soc=soc) == "cover"
    assert home.commands == ["cover"]


@pytest.mark.timeout(90)  # Some hundred runs of the automation.
async def test_the_day_of_the_documentation(setup: Setup) -> None:
    """A 2 kWh battery at 200 W, run through every quarter hour with its state of charge following the mode."""
    home = await setup(cheap_night, at="14:00", soc=10, charge_from_grid=True)
    changes = await home.live_through(f"{TODAY}T14:00:00+02:00", "2026-06-02T22:00:00+02:00", soc=10.0)

    assert changes == [
        ("01 14:00", "hold", 10),
        ("02 00:00", "charge", 10),
        ("02 02:15", "hold", 80),
        ("02 06:00", "cover", 80),
        ("02 08:15", "hold", 54),
        ("02 17:00", "cover", 54),
        ("02 21:00", "hold", 10),
    ]


LEVEL = "input_number.charge_target"


@pytest.mark.parametrize(
    ("level", "charged_to"),
    [
        pytest.param("40", 40, id="lowered"),
        pytest.param("100", 85, id="below-the-room-to-make"),
        pytest.param("unavailable", 80, id="the-fixed-level-without-a-value"),
    ],
)
async def test_the_level_to_charge_to_can_come_from_an_entity(
    hass: HomeAssistant, setup: Setup, level: str, charged_to: int
) -> None:
    hass.states.async_set(LEVEL, level)
    home = await setup(cheap_night, at="14:00", soc=10, charge_from_grid=True, charge_up_to_entity=LEVEL)
    await home.run()
    block = home.block
    assert block

    assert await home.run(f"2026-06-02 {block[0][3:]}", soc=charged_to - 1) == "charge"
    assert await home.run(soc=charged_to) == "hold"


async def test_a_level_below_the_reserve_plans_no_charge(hass: HomeAssistant, setup: Setup) -> None:
    """A sunny day leaves nothing to buy, which is no fault of the settings."""
    hass.states.async_set(LEVEL, "0")
    home = await setup(cheap_night, at="14:00", soc=10, charge_from_grid=True, charge_up_to_entity=LEVEL)

    await home.run()

    assert home.block is None
    assert home.memory[2] != "settings"


@pytest.mark.parametrize(
    ("at", "today", "tomorrow", "unit", "expected"),
    [
        pytest.param("14:00", "9", "0", "kWh", "80", id="no-sun-tomorrow"),
        pytest.param("14:00", "0", "2.0", "kWh", "60", id="some-sun-tomorrow"),
        pytest.param("02:00", "2.0", "0", "kWh", "60", id="after-midnight-it-is-today"),
        pytest.param("14:00", "0", "2000", "Wh", "60", id="watt-hours"),
        pytest.param("14:00", "0", "8", "kWh", "11", id="never-down-to-the-reserve"),
    ],
)
async def test_the_charge_target_of_the_documentation(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    at: str,
    today: str,
    tomorrow: str,
    unit: str,
    expected: str,
) -> None:
    """The template as the page gives it: 2 kWh, 1.2 kWh used by day, 80 % without sun."""
    page = Path(__file__).parents[2] / "docs/user/docs/plan-battery-action.md"
    text = await hass.async_add_executor_job(page.read_text)
    block = text.split("## Leave room for the sun")[1].split("```yaml\n")[1].split("```")[0]
    [sensor] = yaml.safe_load(block)["template"][0]["sensor"]
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to(f"{TODAY} {at}:00+02:00")
    hass.states.async_set("sensor.energy_production_today", today, {"unit_of_measurement": unit})
    hass.states.async_set("sensor.energy_production_tomorrow", tomorrow, {"unit_of_measurement": unit})

    assert str(Template(sensor["state"], hass).async_render(parse_result=False)) == expected
    assert Template(sensor["availability"], hass).async_render() is True
