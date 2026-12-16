"""A stand-in for Tibber's API."""

from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
from typing import Any
from zoneinfo import ZoneInfo

from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.electricity_prices.api.tibber.client import API_URL
from homeassistant.util import dt as dt_util

USER_ID = "user-1"
HOME_ID = "home-1"
OTHER_HOME_ID = "home-2"
BERLIN = ZoneInfo("Europe/Berlin")

# 08:05 in Berlin, before the day-ahead prices are published.
NOW = datetime(2026, 12, 9, 7, 5, tzinfo=UTC)


def home(home_id: str, name: str, **subscription: str | None) -> dict[str, Any]:
    """Return a home as Tibber lists it, without a contract when no field of one is given."""
    return {
        "id": home_id,
        "appNickname": name,
        "timeZone": "Europe/Berlin",
        "address": {"address1": "Example Street 1", "city": "MÜNCHEN"},
        "currentSubscription": subscription or None,
    }


def price_of(start: datetime) -> float:
    """Return a price that tells every quarter hour of a week apart."""
    return round(0.2 + (int(start.timestamp()) // 900 % 672) / 10000, 4)


def cents_of(start: datetime) -> float:
    """Return the same price as a sensor shows it."""
    return round(price_of(start) * 100, 2)


def day_prices(day: date) -> list[dict[str, Any]]:
    """Return the quarter hours of one day in Berlin, 92 or 100 of them when the clocks change."""
    start = datetime(day.year, day.month, day.day, tzinfo=BERLIN).astimezone(UTC)
    following = day + timedelta(days=1)
    end = datetime(following.year, following.month, following.day, tzinfo=BERLIN).astimezone(UTC)
    nodes = []
    while start < end:
        total = price_of(start)
        nodes.append(
            {
                "startsAt": start.astimezone(BERLIN).isoformat(),
                "total": total,
                "energy": round(total / 2, 4),
                "tax": round(total / 2, 4),
                "currency": "EUR",
                "level": "CHEAP",
            }
        )
        start += timedelta(minutes=15)
    return nodes


class FakeTibber:
    """Answer the account and the price query by the frozen clock; attributes change what it answers."""

    def __init__(self, mocker: AiohttpClientMocker) -> None:
        """Answer every request to the API."""
        self.homes = [home(HOME_ID, "Cabin", status="running", validFrom="2024-01-01T00:00:00+01:00", validTo=None)]
        self.user_id = USER_ID
        self.tomorrow_published = False
        self.has_prices = True
        self.status = HTTPStatus.OK
        self.headers: dict[str, str] = {}
        self.error_code: str | None = None
        self.exception: Exception | None = None
        self.price_requests: list[dict[str, Any]] = []
        mocker.post(API_URL, side_effect=self._answer)

    async def _answer(self, method: str, url: URL, data: dict[str, Any]) -> AiohttpClientMockResponse:
        if "priceInfo" in data["query"]:
            self.price_requests.append(data["variables"])
        if self.exception:
            raise self.exception
        payload: dict[str, Any]
        if self.error_code:
            payload = {"data": None, "errors": [{"message": "no", "extensions": {"code": self.error_code}}]}
        elif "priceInfo" in data["query"]:
            payload = {"data": {"viewer": {"home": {"currentSubscription": self._prices()}}}}
        else:
            payload = {"data": {"viewer": {"userId": self.user_id, "homes": self.homes}}}
        return AiohttpClientMockResponse(method, url, status=self.status, json=payload, headers=self.headers)

    def _prices(self) -> dict[str, Any]:
        if not self.has_prices:
            return {"priceInfoRange": {"edges": []}, "priceInfo": {"today": [], "tomorrow": []}}
        today = dt_util.utcnow().astimezone(BERLIN).date()
        history = [node for days in (2, 1) for node in day_prices(today - timedelta(days=days))]
        today_prices = day_prices(today)
        return {
            # The range reaches into today, so the two parts of the answer overlap.
            "priceInfoRange": {"edges": [{"node": node} for node in [*history, *today_prices[:4]]]},
            "priceInfo": {
                "today": today_prices,
                "tomorrow": day_prices(today + timedelta(days=1)) if self.tomorrow_published else [],
            },
        }
