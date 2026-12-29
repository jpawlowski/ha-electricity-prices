"""
The balcony battery blueprint over many random days, quarter hour by quarter hour.

A stand-in answers for `plan_battery` with the planner itself and random prices, the battery is a small model that
follows the last command that got through and counts its own money minute by minute, and each seed gives the same days
again.
"""

from collections.abc import AsyncGenerator
from datetime import datetime, timedelta
from pathlib import Path
import random
import shutil

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.electricity_prices.logic.charging import BalconyBattery, plan_balcony_battery
from homeassistant.core import CoreState, HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import dump

BLUEPRINT = (
    Path(__file__).parents[2]
    / "custom_components/electricity_prices/blueprints/automation/electricity_prices/balcony_battery.yaml"
)
CAPACITY, RESERVE, CONSUMPTION, POWER, ONE_WAY = 2.0, 10.0, 200, 800, 0.75**0.5
DAYS = 2


@pytest.fixture(autouse=True)
async def stop_automation(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Cancel the pending triggers when a test ends."""
    yield
    if hass.services.has_service("automation", "turn_off"):
        await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)


def _day_prices(rng: random.Random) -> list[float]:
    """Return 96 prices in EUR per kWh: flat, one or two peaks, several valleys, and sometimes a negative noon."""
    base = rng.uniform(0.15, 0.32)
    kind = rng.choice(["flat", "one_peak", "two_peaks", "two_peaks", "negative", "valleys"])
    if kind == "valleys":
        prices = []
        while len(prices) < 96:
            prices += [round(base + rng.uniform(-0.2, 0.2), 4)] * rng.randint(1, 10)
        return prices[:96]
    noise = 0.005 if kind == "flat" else rng.choice([0.0, 0.004, 0.015])
    prices = [base] * 96
    if kind != "flat":
        night = rng.uniform(0.05, 0.12)
        prices[: 6 * 4] = [base - night] * 24
        peaks = [rng.randint(16, 19)] + ([rng.randint(6, 8)] if kind != "one_peak" else [])
        for peak in peaks:
            height = rng.uniform(0.04, 0.30)
            prices[peak * 4 : (peak + 3) * 4] = [base + height] * 12
    if kind == "negative":
        prices[12 * 4 : 15 * 4] = [rng.uniform(-0.10, 0.0)] * 12
    return [round(price + rng.uniform(-noise, noise), 4) for price in prices]


class World:
    """Prices, a battery, a house and the commands the automation gets through."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, seed: int) -> None:
        """Draw the days."""
        self.hass, self.freezer = hass, freezer
        self.rng = rng = random.Random(seed)
        self.start = dt_util.start_of_local_day(datetime(2026, 6, 1))
        self.prices = [price for _ in range(DAYS + 1) for price in _day_prices(rng)]
        self.published = [rng.choice([13, 14, 18, 30]) for _ in range(DAYS)]
        self.with_event = rng.random() < 0.7
        self.charge_from_grid = rng.random() < 0.8
        self.failing = rng.random() < 0.4
        self.sunny = rng.random() < 0.4
        self.now = self.start
        self.device = "cover"
        self.failed = False
        self.fail_next = False
        self.calls = 0
        self.switch = False
        self.heavy = 0
        self.ticks = 0

        hass.services.async_register(
            "electricity_prices", "plan_battery", self._plan_battery, supports_response=SupportsResponse.OPTIONAL
        )
        for name in ("cover", "hold", "charge"):
            hass.services.async_register("test", name, self._command)
        hass.services.async_register("test", "confirm", self._confirm)

    def _known_until(self) -> datetime:
        day = (self.now - self.start).days
        published = self.published[min(day, DAYS - 1)]
        return self.start + timedelta(days=day + (2 if self.now.hour >= published else 1))

    async def _plan_battery(self, call: ServiceCall) -> ServiceResponse:
        self.calls += 1
        if self.failing and self.rng.random() < 0.15:
            raise HomeAssistantError("source down")
        data = call.data
        slot = self.start + timedelta(minutes=15 * int((dt_util.now() - self.start).total_seconds() // 900))
        known = self.prices[
            int((slot - self.start).total_seconds() // 900) : int(
                (self._known_until() - self.start).total_seconds() // 900
            )
        ]
        first = 1 if dt_util.now() > slot else 0
        if not_before := data.get("charge_not_before"):
            moment = dt_util.parse_datetime(not_before, raise_on_error=True)
            first = max(first, int((moment - slot).total_seconds() // 900))
        battery = BalconyBattery(
            capacity_kwh=data["battery_capacity_kwh"],
            reserve_percent=data["reserve_soc_percent"],
            target_percent=data.get("target_soc_percent", 100),
            charge_power_w=data.get("max_charge_power_w", 0),
            consumption_w=data["average_consumption_w"],
            round_trip_efficiency=data["round_trip_efficiency"],
            min_advantage=data["min_advantage_per_kwh"],
        )
        plan = plan_balcony_battery(
            known,
            battery,
            soc_percent=data.get("current_soc_percent"),
            may_charge=data["allow_grid_charging"],
            first=first,
            next_day=int((slot.replace(hour=0, minute=0) + timedelta(days=1) - slot).total_seconds() // 900),
        )
        charging = None
        if block := plan.block:
            begins = slot + timedelta(minutes=15 * block.first)
            charging = {
                "start": begins.isoformat(),
                "end": (begins + timedelta(minutes=15 * block.quarters)).isoformat(),
            }
        return {"success": True, "plan_start": slot.isoformat(), "bands": plan.bands, "charging": charging}

    def _may_fail(self) -> None:
        # Never again before a command got through, so that the retry in the same quarter hour does.
        if self.failing and not self.failed and (self.fail_next or self.rng.random() < 0.1):
            self.failed, self.fail_next = True, False
            raise HomeAssistantError("offline")

    async def _command(self, call: ServiceCall) -> None:
        self._may_fail()
        self.device = call.service

    async def _confirm(self, _call: ServiceCall) -> None:
        self._may_fail()
        self.failed = False

    @property
    def memory(self) -> list[str]:
        """Return the fields of the memory helper."""
        return self.hass.states.get("input_text.memory").state.split("|")

    @property
    def paused(self) -> bool:
        """Return whether the user wants the battery to hold."""
        return self.switch or self.heavy > 0

    @property
    def price(self) -> float:
        """Return the price of the running quarter hour."""
        return self.prices[int((self.now - self.start).total_seconds() // 900)]

    async def decide(self, soc: float | str) -> None:
        """Change the state of charge, which lets the automation decide."""
        self.ticks += 1
        value = soc if isinstance(soc, str) else str(round(soc, 1))
        self.hass.states.async_set("sensor.soc", value, {"tick": self.ticks})
        await self.hass.async_block_till_done()


class Model:
    """A battery and what the household pays with it."""

    def __init__(self, soc: float) -> None:
        """Start with this state of charge."""
        self.soc, self.cost = soc, 0.0

    def quarter(self, mode: str, price: float, sun: float) -> None:
        """Run one quarter hour in a mode."""
        self.soc = min(100.0, self.soc + sun / CAPACITY * 100)
        for _ in range(15):
            demand, delivered = CONSUMPTION / 60000, 0.0
            if mode == "cover":
                delivered = min(demand, max(0.0, self.soc - RESERVE) / 100 * CAPACITY * ONE_WAY)
                self.soc -= delivered / ONE_WAY / CAPACITY * 100
            if mode == "charge":
                bought = min(POWER / 60000, (100 - self.soc) / 100 * CAPACITY / ONE_WAY)
                self.soc += bought * ONE_WAY / CAPACITY * 100
                self.cost += bought * price
            self.cost += (demand - delivered) * price

    def net(self, value: float) -> float:
        """Return the cost less what is still in the battery."""
        return self.cost - max(0.0, self.soc - RESERVE) / 100 * CAPACITY * ONE_WAY * value


async def _restart(hass: HomeAssistant) -> None:
    hass.set_state(CoreState.not_running)
    await hass.services.async_call("automation", "reload", blocking=True)
    await hass.async_start()
    await hass.async_block_till_done()


async def _automate(hass: HomeAssistant, tmp_path: Path, soc: float, **inputs: object) -> None:
    """Set up the automation with the helpers and the entities it watches."""
    hass.config.config_dir = str(tmp_path)
    target = tmp_path / "blueprints" / "automation" / "electricity_prices"
    target.mkdir(parents=True)
    shutil.copy(BLUEPRINT, target)
    for entity, state in (("sensor.soc", str(round(soc, 1))), ("sensor.power", "300"), ("input_boolean.p", "off")):
        hass.states.async_set(entity, state)
    helpers = {"memory": {"max": 255, "initial": ""}, "plan": {"max": 255, "initial": ""}}
    assert await async_setup_component(hass, "input_text", {"input_text": helpers})
    values = {
        "home": "home",
        "soc_sensor": "sensor.soc",
        "plan_helper": "input_text.plan",
        "memory_helper": "input_text.memory",
        "power_sensor": "sensor.power",
        "pause_after": 0,
        "pause_entity": "input_boolean.p",
        **{
            f"{name}_actions": [{"action": f"test.{name}"}, {"action": "test.confirm"}]
            for name in ("cover", "hold", "charge")
        },
        **inputs,
    }
    config = {"alias": "B", "use_blueprint": {"path": "electricity_prices/balcony_battery.yaml", "input": values}}
    # A restart reads it again.
    (tmp_path / "configuration.yaml").write_text(dump({"automation": config}))
    assert await async_setup_component(hass, "automation", {"automation": config})


@pytest.mark.timeout(120)
@pytest.mark.parametrize("seed", range(16))
async def test_random_days_keep_the_promises(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, seed: int
) -> None:
    """Quarter hour by quarter hour: what the automation does stays within its rules."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-06-01T00:00:40+02:00")
    world = World(hass, freezer, seed)
    rng = world.rng
    soc = rng.uniform(0, 70)
    await _automate(hass, tmp_path, soc, charge_from_grid=world.charge_from_grid)

    run = Run(hass, freezer, world, soc)
    for quarter in range(DAYS * 96):
        await run.quarter_hour(quarter)
    run.check()


class Run:
    """The quarter hours of a seed, one after the other, with the rules checked in each."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, soc: float) -> None:
        """Start both batteries with the same charge."""
        self.hass, self.freezer, self.world = hass, freezer, world
        self.with_plan, self.always_cover = Model(soc), Model(soc)
        self.charge_runs: dict[str, int] = {}
        self.changes: dict[str, int] = {}
        self.previous = self.previous_reason = ""
        self.missing = False

    async def _disturb(self) -> None:
        """Change what the user and the world change between two quarter hours."""
        world, rng, states = self.world, self.world.rng, self.hass.states
        if rng.random() < 0.03:
            world.switch = not world.switch
        elif world.switch and rng.random() < 0.4:
            world.switch = False
        world.heavy = max(0, world.heavy - 1) or (rng.randint(1, 4) if rng.random() < 0.02 else 0)
        self.freezer.move_to(world.now + timedelta(seconds=40))
        states.async_set("sun.sun", "above_horizon" if 6 <= world.now.hour < 21 else "below_horizon")
        states.async_set("input_boolean.p", "on" if world.switch else "off")
        states.async_set("sensor.power", "3000" if world.heavy else "300")
        # The battery does not answer now and then, also while plans are made.
        self.missing = rng.random() < 0.04
        if self.missing:
            states.async_set("sensor.soc", "unavailable")
        if rng.random() < 0.01:
            world.fail_next = rng.random() < 0.5
            await _restart(self.hass)
        async_fire_time_changed(self.hass)
        await self.hass.async_block_till_done()
        if world.with_event and world.now.minute == 0 and world.now.hour in world.published:
            self.hass.bus.async_fire("electricity_prices_data_updated")
            await self.hass.async_block_till_done()

    async def quarter_hour(self, quarter: int) -> None:
        """Let the automation decide, check what it did and run the batteries."""
        world, rng = self.world, self.world.rng
        world.now = world.start + timedelta(minutes=15 * quarter)
        await self._disturb()
        reported = max(0.0, min(100.0, self.with_plan.soc + rng.uniform(-1, 1)))
        for _ in range(2):
            await world.decide("unavailable" if self.missing else reported)
        self._check_decision(world.memory[0], world.memory[2], reported)
        sun = rng.uniform(0.0, 0.08) if world.sunny and 9 <= world.now.hour < 17 else 0.0
        self.with_plan.quarter(world.memory[0], world.price, sun)
        self.always_cover.quarter("hold" if world.paused else "cover", world.price, sun)

    def _check_decision(self, mode: str, reason: str, reported: float) -> None:
        world = self.world
        date = world.now.date().isoformat()
        assert world.device == mode, f"{world.now}: the device is in {world.device}, not {mode}"
        assert mode != "charge" or world.charge_from_grid, f"{world.now}: charging although it is off"
        assert mode != "charge" or not world.paused, f"{world.now}: charging during a pause"
        covering_on_data = mode == "cover" and reason != "no_data" and not self.missing
        assert not covering_on_data or reported > RESERVE, f"{world.now}: covering at {reported} %, reason {reason}"
        self.charge_runs[date] = self.charge_runs.get(date, 0) + (mode == "charge" and self.previous != "charge")
        # What a pause or a missing state of charge starts and ends is not the prices' doing.
        forced = bool({reason, self.previous_reason} & {"paused", "no_data"})
        self.changes[date] = self.changes.get(date, 0) + (mode != self.previous and not forced)
        self.previous, self.previous_reason = mode, reason

    def check(self) -> None:
        """Check what holds over the days."""
        assert all(count <= 1 for count in self.charge_runs.values()), self.charge_runs
        assert all(count <= 12 for count in self.changes.values()), self.changes
        # What is left was kept or bought for the dear hours of the day after, so it is worth what those cost.
        value = sum(sorted(self.world.prices[DAYS * 96 :], reverse=True)[:24]) / 24
        saved = self.always_cover.net(value) - self.with_plan.net(value)
        assert saved >= -0.02, f"{-saved * 100:.1f} ct more than a battery that always covers"
