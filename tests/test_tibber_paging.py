"""Long ranges from Tibber, whose answers follow the rules seen at the real API."""

import base64
from datetime import UTC, datetime, timedelta
import re
from typing import Any
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.api.tibber.client import ElectricityPricesTibberClient

BERLIN = ZoneInfo("Europe/Berlin")
QUARTER = timedelta(minutes=15)

pytestmark = pytest.mark.unit


class _Tibber:
    """At most 672 prices a page, and a cursor that counts from its full hour on, that hour included."""

    def __init__(self, first: datetime, last: datetime) -> None:
        self.first, self.last = first.astimezone(UTC), last.astimezone(UTC)
        self.pages = 0

    async def answer(self, *, data: dict[str, Any], query_type: Any) -> dict[str, Any]:
        del query_type
        self.pages += 1
        assert self.pages < 100
        [(count, cursor)] = re.findall(r'first:(\d+), after: "([^"]+)"', data["query"])
        moment = datetime.fromisoformat(base64.b64decode(cursor).decode()).astimezone(UTC)
        moment = max(moment.replace(minute=0, second=0, microsecond=0), self.first)
        edges = []
        while moment < self.last and len(edges) < min(int(count), 672):
            edges.append({"node": {"startsAt": moment.astimezone(BERLIN).isoformat(), "total": 0.1}})
            moment += QUARTER
        return {"viewer": {"home": {"currentSubscription": {"priceInfoRange": {"edges": edges}}}}}


async def _fetch(tibber: _Tibber, start: datetime, end: datetime) -> list[datetime]:
    client = ElectricityPricesTibberClient(access_token="token", session=Mock(), user_agent="test")
    client._api_wrapper = tibber.answer  # type: ignore[method-assign]  # noqa: SLF001 - Stands in for the API
    nodes = await client.async_get_price_info_range("home-1", start, end)
    return [datetime.fromisoformat(node["startsAt"]).astimezone(UTC) for node in nodes]


def _quarters(start: datetime, end: datetime) -> list[datetime]:
    first, last = start.astimezone(UTC), end.astimezone(UTC)
    return [first + index * QUARTER for index in range(int((last - first) / QUARTER))]


@pytest.mark.parametrize(
    ("start", "end", "pages"),
    [
        pytest.param(datetime(2026, 11, 1), datetime(2026, 11, 11), 2, id="ten days"),
        pytest.param(datetime(2026, 8, 1), datetime(2026, 9, 30), 9, id="sixty days"),
        pytest.param(datetime(2025, 9, 10), datetime(2025, 9, 11), 1, id="before October 2025"),
        pytest.param(datetime(2025, 9, 28), datetime(2025, 10, 3), 1, id="across October 2025"),
        pytest.param(datetime(2026, 10, 20), datetime(2026, 10, 30), 2, id="the clocks go back"),
        pytest.param(datetime(2026, 3, 25), datetime(2026, 4, 2), 2, id="the clocks go forward"),
    ],
)
async def test_every_quarter_hour_arrives_once(start: datetime, end: datetime, pages: int) -> None:
    """Counting what arrived took the hour that each further page repeats for new prices."""
    tibber = _Tibber(datetime(2024, 1, 1, tzinfo=BERLIN), datetime(2026, 12, 29, tzinfo=BERLIN))
    start, end = start.replace(tzinfo=BERLIN), end.replace(tzinfo=BERLIN)

    assert await _fetch(tibber, start, end) == _quarters(start, end)
    assert tibber.pages == pages


async def test_a_range_from_within_an_hour_reaches_its_end() -> None:
    tibber = _Tibber(datetime(2024, 1, 1, tzinfo=BERLIN), datetime(2026, 12, 29, tzinfo=BERLIN))
    start, end = datetime(2026, 11, 1, 8, 45, tzinfo=BERLIN), datetime(2026, 11, 1, 9, 17, tzinfo=BERLIN)

    found = await _fetch(tibber, start, end)

    assert found[-3:] == [moment.astimezone(UTC) for moment in (start, start + QUARTER, start + 2 * QUARTER)]


async def test_a_range_that_begins_before_the_contract() -> None:
    """The first page starts with the first price there is."""
    contract = datetime(2026, 11, 5, tzinfo=BERLIN)
    tibber = _Tibber(contract, datetime(2026, 12, 29, tzinfo=BERLIN))
    end = datetime(2026, 11, 20, tzinfo=BERLIN)

    assert await _fetch(tibber, datetime(2026, 11, 1, tzinfo=BERLIN), end) == _quarters(contract, end)


async def test_it_ends_where_tibber_has_no_more() -> None:
    last = datetime(2026, 11, 5, tzinfo=BERLIN)
    tibber = _Tibber(datetime(2024, 1, 1, tzinfo=BERLIN), last)
    start = datetime(2026, 11, 1, tzinfo=BERLIN)

    assert await _fetch(tibber, start, datetime(2026, 11, 20, tzinfo=BERLIN)) == _quarters(start, last)
    assert tibber.pages == 2
