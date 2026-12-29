"""The best times to feed stored energy into the grid, from the rule to the entities."""

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.logic.feed_in_periods import (
    REASON_NO_PRICE,
    REASON_NOT_ABOVE_ZERO,
    REASON_SPREAD_TOO_SMALL,
    REASON_TOO_SHORT,
    find_feed_in_periods,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .test_energy_charts_setup import entry
from .test_feed_in import AT_NOON, _save

__all__ = ["entry"]

BERLIN = ZoneInfo("Europe/Berlin")
DAY = date(2026, 12, 29)


def _quarters(day: date, days: int = 1) -> list[datetime]:
    """Return the start of every quarter hour of the days, also when the clocks change."""
    moment = datetime(day.year, day.month, day.day, tzinfo=BERLIN).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=days), datetime.min.time(), BERLIN).astimezone(UTC)
    starts = []
    while moment < end:
        starts.append(moment.astimezone(BERLIN))
        moment += timedelta(minutes=15)
    return starts


def _prices(starts: list[datetime], base: float, *peaks: tuple[datetime, int, float]) -> list[tuple[datetime, float]]:
    """Return `base` for every quarter hour but those of the peaks: first start, number of quarter hours, price."""
    prices = dict.fromkeys((start.astimezone(UTC) for start in starts), base)
    for first, count, price in peaks:
        for index in range(count):
            prices[first.astimezone(UTC) + index * timedelta(minutes=15)] = price
    return [(start, prices[start.astimezone(UTC)]) for start in starts]


def _at(hour: int, minute: int = 0, day: date = DAY) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=BERLIN)


def _times(periods: list[dict]) -> list[tuple[datetime, datetime]]:
    return [(period["start"], period["end"]) for period in periods]


@pytest.mark.unit
def test_the_dearest_part_of_the_spread_is_a_period() -> None:
    """With 2 to 12 ct and a share of 20 %, everything from 10 ct counts."""
    prices = _prices(_quarters(DAY), 0.02, (_at(18), 4, 0.12), (_at(19), 4, 0.10), (_at(20), 4, 0.099))

    periods, reasons = find_feed_in_periods(prices, currency="EUR")

    assert _times(periods) == [(_at(18), _at(20))]
    assert (periods[0]["duration_minutes"], periods[0]["price_min"], periods[0]["price_max"]) == (120, 0.10, 0.12)
    assert periods[0]["price_mean"] == pytest.approx(0.11)
    assert reasons == {}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("base", "peak", "expected"),
    [
        pytest.param(-0.05, -0.01, REASON_NOT_ABOVE_ZERO, id="below-zero-all-day"),
        pytest.param(-0.05, 0.0, REASON_NOT_ABOVE_ZERO, id="zero-at-best"),
        pytest.param(0.08, 0.08, REASON_SPREAD_TOO_SMALL, id="fixed-payment"),
        pytest.param(0.0778, 0.0828, REASON_SPREAD_TOO_SMALL, id="half-a-cent"),
    ],
)
def test_days_without_a_best_time(base: float, peak: float, expected: str) -> None:
    """A day that never pays, or whose prices hardly differ, has none."""
    periods, reasons = find_feed_in_periods(_prices(_quarters(DAY), base, (_at(18), 4, peak)), currency="EUR")

    assert periods == []
    assert reasons == {DAY: expected}


@pytest.mark.unit
def test_a_negative_day_with_a_positive_evening() -> None:
    """Only times above zero count, whatever the share."""
    prices = _prices(_quarters(DAY), -0.06, (_at(18), 4, 0.02), (_at(19), 4, -0.001))

    periods, _ = find_feed_in_periods(prices, currency="EUR", share=50)

    assert _times(periods) == [(_at(18), _at(19))]


@pytest.mark.unit
def test_the_spread_that_matters_depends_on_the_currency() -> None:
    """Five øre are no spread in Norway, five cent are one in Germany."""
    prices = _prices(_quarters(DAY), 0.80, (_at(18), 4, 0.85))

    assert find_feed_in_periods(prices, currency="EUR")[0]
    assert find_feed_in_periods(prices, currency="NOK")[1] == {DAY: REASON_SPREAD_TOO_SMALL}


@pytest.mark.unit
def test_a_short_peak_grows_by_the_better_neighbours() -> None:
    """A quarter hour at 20 ct becomes an hour, taking the more valuable side first."""
    prices = _prices(_quarters(DAY), 0.02, (_at(17, 45), 1, 0.08), (_at(18), 1, 0.20), (_at(18, 15), 2, 0.07))

    periods, _ = find_feed_in_periods(prices, currency="EUR")

    assert _times(periods) == [(_at(17, 45), _at(18, 45))]


@pytest.mark.unit
def test_a_block_that_cannot_grow_is_left_out() -> None:
    """Between prices below zero there is nothing to grow into."""
    prices = _prices(_quarters(DAY), -0.02, (_at(18), 2, 0.20))

    periods, reasons = find_feed_in_periods(prices, currency="EUR")

    assert periods == []
    assert reasons == {DAY: REASON_TOO_SHORT}


@pytest.mark.unit
def test_a_period_across_midnight_is_one() -> None:
    """The last half hour of one day and the first of the next make a period of an hour, on both days."""
    tomorrow = DAY + timedelta(days=1)
    prices = _prices(_quarters(DAY, 2), 0.02, (_at(23, 30), 4, 0.20))

    periods, reasons = find_feed_in_periods(prices, currency="EUR")

    assert _times(periods) == [(_at(23, 30), _at(0, 30, tomorrow))]
    assert reasons == {}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("day", "count"),
    [
        pytest.param(date(2027, 3, 28), 92, id="clocks-forward"),
        pytest.param(date(2026, 10, 25), 100, id="clocks-back"),
    ],
)
def test_days_on_which_the_clocks_change(day: date, count: int) -> None:
    """A period lasts its real time over the hour that is missing or repeated."""
    starts = _quarters(day)
    assert len(starts) == count
    first = _at(1, 30, day)
    prices = _prices(starts, 0.02, (first, 8, 0.20))

    [period], _ = find_feed_in_periods(prices, currency="EUR")

    assert period["duration_minutes"] == 120
    assert period["end"].astimezone(UTC) - period["start"].astimezone(UTC) == timedelta(hours=2)
    assert all(b - a == timedelta(minutes=15) for a, b in pairwise(start.astimezone(UTC) for start, _ in prices))


@pytest.mark.unit
def test_missing_prices() -> None:
    """A day without any price says so; a gap ends a block."""
    periods, reasons = find_feed_in_periods([(start, None) for start in _quarters(DAY)], currency="EUR")

    assert periods == []
    assert reasons == {DAY: REASON_NO_PRICE}


def _state(hass: HomeAssistant, entry: ConfigEntry, key: str) -> tuple[str, dict] | None:
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.translation_key == key and (state := hass.states.get(item.entity_id)):
            return state.state, dict(state.attributes)
    return None


@pytest.mark.integration
@AT_NOON
async def test_the_entities_of_the_best_times(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """5 ct at the exchange from noon to one, 10 ct otherwise: now is no time to feed in, one o'clock is."""
    assert _state(hass, entry, "best_feed_in_period") is None

    await _save(hass, entry, enabled=True, components=[])

    found = _state(hass, entry, "best_feed_in_period")
    assert found is not None
    state, attributes = found
    assert state == "off"
    one = datetime(2026, 12, 29, 13, tzinfo=BERLIN)
    assert attributes["start"] == one
    assert attributes["price_mean"] == 10.0
    assert attributes["no_period_reason"] is None
    assert (start := _state(hass, entry, "best_feed_in_next_start_time")) is not None
    assert datetime.fromisoformat(start[0]) == one
    assert _state(hass, entry, "best_feed_in_end_time") is not None
    remaining = _state(hass, entry, "best_feed_in_remaining_minutes")
    assert remaining is not None
    assert float(remaining[0]) == 0

    await _save(hass, entry, enabled=True, components=[{"kind": "fixed_energy", "value": 7.78, "vat": False}])

    found = _state(hass, entry, "best_feed_in_period")
    assert found is not None
    assert found[0] == "off"
    assert found[1]["no_period_reason"] == REASON_SPREAD_TOO_SMALL
    assert found[1]["periods"] == []

    await _save(hass, entry, enabled=False)

    registry = er.async_get(hass)
    keys = {item.translation_key for item in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert not {key for key in keys if key and key.startswith("best_feed_in")}


@pytest.mark.integration
@AT_NOON
async def test_the_cards_get_the_feed_in_prices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The price sensor carries them beside the total, and nothing without the feed-in price."""
    found = _state(hass, entry, "current_interval_price")
    assert found is not None
    assert "feed_in" not in found[1]["outlook_quarters"]

    await _save(hass, entry, enabled=True, components=[])

    found = _state(hass, entry, "current_interval_price")
    assert found is not None
    series = found[1]["outlook_quarters"]
    assert len(series["feed_in"]) == len(series["prices"])
    assert {price for price in series["feed_in"] if price is not None} == {5.0, 10.0}
    assert "best_feed_in" in found[1]["outlook_past_periods"]
