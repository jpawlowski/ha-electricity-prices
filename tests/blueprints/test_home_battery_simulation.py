"""
The home battery blueprint over many random days, quarter hour by quarter hour.

The planner makes the recommendation from random prices, as the sensor of a battery would show it. The battery is a
small model that follows the last command that got through and counts its own money minute by minute, and each seed
gives the same days again.
"""

from collections.abc import AsyncGenerator
from datetime import datetime, timedelta
from pathlib import Path
import random
import shutil

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import async_fire_time_changed, async_mock_service

from custom_components.electricity_prices.logic.battery import Battery, Quarter, State, plan_battery
from custom_components.electricity_prices.service_actions import async_setup_services
from custom_components.electricity_prices.utils.automation_memory import async_setup_automation_memory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import dump

from .clock import settle

BLUEPRINT = (
    Path(__file__).parents[2]
    / "custom_components/electricity_prices/blueprints/automation/electricity_prices/home_battery.yaml"
)
CAPACITY, RESERVE, CONSUMPTION, POWER, ONE_WAY, PAID_FOR_FEEDING = 2.0, 10.0, 200, 800, 0.75**0.5, 0.08
DAYS = 2
STATES = ("normal", "hold", "charge", "feed")
# Between them: every kind of day, with and without sun, charging, feeding in, failing commands and late prices
ALWAYS = {3, 4, 10, 14}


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


class Model:
    """A battery and what the household pays with it."""

    def __init__(self, soc: float) -> None:
        """Start with this state of charge."""
        self.soc, self.cost = soc, 0.0

    def quarter(self, mode: str, price: float, sun: float) -> None:
        """Run one quarter hour in a state."""
        # Feeding in takes nothing in: the sun goes to the grid
        if mode == "feed":
            self.cost -= sun * PAID_FOR_FEEDING
        else:
            self.soc = min(100.0, self.soc + sun / CAPACITY * 100)
        for _ in range(15):
            demand, delivered = CONSUMPTION / 60000, 0.0
            stored = max(0.0, self.soc - RESERVE) / 100 * CAPACITY
            if mode in ("normal", "feed"):
                wanted = demand if mode == "normal" else POWER / 60000
                delivered = min(wanted, stored * ONE_WAY)
                self.soc -= delivered / ONE_WAY / CAPACITY * 100
            if mode == "charge":
                bought = min(POWER / 60000, (100 - self.soc) / 100 * CAPACITY / ONE_WAY)
                self.soc += bought * ONE_WAY / CAPACITY * 100
                self.cost += bought * price
            self.cost += max(0.0, demand - delivered) * price - max(0.0, delivered - demand) * PAID_FOR_FEEDING

    def net(self, value: float) -> float:
        """Return the cost less what is still in the battery."""
        return self.cost - max(0.0, self.soc - RESERVE) / 100 * CAPACITY * ONE_WAY * value


class Run:
    """The quarter hours of a seed, one after the other, with the rules checked in each."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, seed: int) -> None:
        """Draw the days, the house and what the user allows."""
        self.hass, self.freezer = hass, freezer
        self.rng = rng = random.Random(seed)
        self.start = dt_util.start_of_local_day(datetime(2026, 6, 1))
        self.prices = [price for _ in range(DAYS + 1) for price in _day_prices(rng)]
        self.published = [rng.choice([13, 14, 18, 30]) for _ in range(DAYS)]
        self.allow_charge = rng.random() < 0.8
        self.allow_feed = rng.random() < 0.5
        self.sunny = rng.random() < 0.4
        self.failing = rng.random() < 0.5
        self.with_plan = Model(rng.uniform(0, 70))
        self.always_normal = Model(self.with_plan.soc)
        self.device = "normal"
        self.commands: list[str] = []
        self.failures = 0
        self.failed_in_a_row = 0
        self.changes = 0
        self.into_charge_or_feed = 0
        self.wanted = ""
        self.paused = False
        self.state: State | None = None
        self.since = 0

        async_mock_service(hass, "persistent_notification", "create")
        for name in STATES:
            hass.services.async_register("test", name, self._command)

    async def _command(self, call: ServiceCall) -> None:
        self.commands.append(call.service)
        assert call.data["power"] == (POWER if call.service in ("charge", "feed") else 0)
        if self.failing and self.rng.random() < 0.1:
            self.failures += 1
            self.failed_in_a_row += 1
            raise HomeAssistantError("offline")
        self.failed_in_a_row = 0
        self.device = call.service
        self.hass.states.async_set("sensor.device", call.service)

    async def _wait(self, minutes: int) -> None:
        for _ in range(minutes):
            self.freezer.tick(timedelta(minutes=1))
            async_fire_time_changed(self.hass)
            await settle(self.hass)

    def _advice(self, quarter: int, soc: float) -> State:
        """Return what the sensor of the battery would recommend."""
        day = quarter // 96
        last = 96 * (day + (2 if (quarter % 96) // 4 >= self.published[day] else 1))
        quarters = [
            Quarter(
                self.start + timedelta(minutes=15 * index),
                self.prices[index],
                PAID_FOR_FEEDING if self.allow_feed else None,
                CONSUMPTION / 4000,
            )
            for index in range(quarter, last)
        ]
        battery = Battery(
            capacity_kwh=CAPACITY,
            soc_percent=soc,
            charge_power_w=POWER,
            discharge_power_w=POWER,
            reserve_percent=RESERVE,
            may_charge_from_grid=self.allow_charge,
            may_feed_in=self.allow_feed,
            min_advantage=0.02,
        )
        plan = plan_battery(quarters, battery, current_state=self.state, quarters_in_state=quarter - self.since)
        state = plan.steps[0].state
        if state is not self.state:
            self.state, self.since = state, quarter
        return state

    async def quarter_hour(self, quarter: int) -> None:
        """Change what the world changes, check what the automation did and run the batteries."""
        rng = self.rng
        now = self.start + timedelta(minutes=15 * quarter)
        self.freezer.move_to(now + timedelta(seconds=40))
        if rng.random() < 0.03:
            self.paused = not self.paused
        elif self.paused and rng.random() < 0.4:
            self.paused = False
        self.hass.states.async_set("input_boolean.p", "on" if self.paused else "off")
        await settle(self.hass)
        # A recommendation that is missing for the whole quarter hour now and then
        missing = rng.random() < 0.04
        soc = max(0.0, min(100.0, self.with_plan.soc + rng.uniform(-1, 1)))
        advice = self._advice(quarter, soc).value
        self.hass.states.async_set("sensor.recommendation", "unavailable" if missing else advice)
        await settle(self.hass)
        if rng.random() < 0.01:
            await self.hass.services.async_call("automation", "reload", blocking=False)
            await settle(self.hass)
        await self._wait(12)

        wanted = "hold" if self.paused else "normal" if missing else advice
        given_up = self.failed_in_a_row >= 3 and self.commands[-1] == wanted
        assert self.device == wanted or given_up, f"{now}: the device is in {self.device}, not {wanted}"
        assert self.device != "charge" or (self.allow_charge and (not self.paused or given_up)), now
        assert self.device != "feed" or (self.allow_feed and (not self.paused or given_up)), now
        self.changes += wanted != self.wanted
        self.into_charge_or_feed += wanted != self.wanted and wanted in ("charge", "feed")
        self.wanted = wanted

        sun = rng.uniform(0.0, 0.08) if self.sunny and 9 <= now.hour < 17 else 0.0
        self.with_plan.quarter(self.device, self.prices[quarter], sun)
        self.always_normal.quarter("hold" if self.paused else "normal", self.prices[quarter], sun)

    def check(self) -> None:
        """Check what holds over the days."""
        # A command for each change, one before each charge or feed-in, two more for each that failed (the one
        # before is run again), and one more after some gaps and restarts
        allowed = self.changes + self.into_charge_or_feed + 2 * self.failures + 8
        assert len(self.commands) <= allowed, (len(self.commands), self.changes, self.failures)
        value = sum(sorted(self.prices[DAYS * 96 :], reverse=True)[:24]) / 24
        saved = self.always_normal.net(value) - self.with_plan.net(value)
        assert saved >= -0.05, f"{-saved * 100:.1f} ct more than a battery that always runs normally"


@pytest.mark.timeout(120)
@pytest.mark.slow("plans the battery anew in each of 192 quarter hours")
@pytest.mark.parametrize(
    "seed", [pytest.param(seed, marks=() if seed in ALWAYS else pytest.mark.exhaustive) for seed in range(16)]
)
async def test_random_days_keep_the_promises(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, seed: int
) -> None:
    """Quarter hour by quarter hour: what the automation does stays within its rules."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-06-01T00:00:00+02:00")
    await async_setup_automation_memory(hass)
    async_setup_services(hass)
    run = Run(hass, freezer, seed)
    hass.config.config_dir = str(tmp_path)
    target = tmp_path / "blueprints" / "automation" / "electricity_prices"
    target.mkdir(parents=True)
    shutil.copy(BLUEPRINT, target)
    for entity, state in (("sensor.recommendation", "normal"), ("sensor.device", "normal"), ("input_boolean.p", "off")):
        hass.states.async_set(entity, state)
    values = {
        "recommendation": "sensor.recommendation",
        "pause_entity": "input_boolean.p",
        "allow_charge": run.allow_charge,
        "allow_feed": run.allow_feed,
        "min_switch_time": 5,
        "charge_power": POWER,
        "feed_power": POWER,
        "check_after": 10,
        **{f"{name}_actions": [{"action": f"test.{name}", "data": {"power": "{{ power }}"}}] for name in STATES},
        **{f"{name}_check": [{"condition": "state", "entity_id": "sensor.device", "state": name}] for name in STATES},
    }
    config = {"alias": "B", "use_blueprint": {"path": "electricity_prices/home_battery.yaml", "input": values}}
    (tmp_path / "configuration.yaml").write_text(dump({"automation": config}))
    assert await async_setup_component(hass, "automation", {"automation": config})
    await hass.async_block_till_done()

    for quarter in range(DAYS * 96):
        await run.quarter_hour(quarter)
    run.check()
