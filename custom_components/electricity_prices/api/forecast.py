"""
What a source of price forecasts has to offer, so that nothing outside its folder knows which one it talks to.

A forecast is a guess about exchange prices that nobody has published yet. It never takes the place of a published
price. How to add a source: docs/development/PROVIDERS.md.
"""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar
from urllib.parse import urlsplit, urlunsplit

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    import aiohttp

    from .exchange_price import ElectricityPricesZone
    from .interval import ElectricityPricesInterval


class ElectricityPricesForecastSource(ABC):
    """
    A source of predicted exchange prices.

    Attributes:
        key: Identifies the source.
        name: The name users know it by, not translated.
        url: Where to read about it.
        data_credit: Who has to be named as the origin of the forecast.
        default_server: The address asked unless the user names another one.
        zones: The codes of the bidding zones (`api/zones.py`) it predicts.

    """

    key: ClassVar[str]
    name: ClassVar[str]
    url: ClassVar[str]
    data_credit: ClassVar[str]
    default_server: ClassVar[str]
    zones: ClassVar[frozenset[str]]

    def __init__(
        self, server: str, *, session: aiohttp.ClientSession, user_agent: str, now: Callable[[], datetime]
    ) -> None:
        """
        Set up the source for one server, without talking to it.

        Args:
            server: The address of the server, as `normalize_server_url()` returns it.
            session: The HTTP session to use.
            user_agent: What every request names itself with.
            now: Returns the real current time, aware.

        """
        self._server = server
        self._session = session
        self._user_agent = user_agent
        self._now = now

    @abstractmethod
    async def async_get_forecast(self, zone: ElectricityPricesZone) -> list[ElectricityPricesInterval]:
        """
        Return the exchange prices of a zone the source expects, per kWh in the currency of the zone.

        It may include hours whose prices are published already; the caller drops them.

        Raises:
            ElectricityPricesApiClientError: If the source has no usable answer.

        """


def normalize_server_url(text: str) -> str:
    """
    Return the address of a server in one form: scheme, host, port and path, without a trailing slash.

    Raises:
        ValueError: If it is no http or https address, or carries credentials, a query or a fragment.

    """
    text = text.strip()
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not parts.hostname or any(sign in text for sign in "@?# "):
        msg = "Not the address of a server"
        raise ValueError(msg)
    _ = parts.port  # Raises ValueError for a port that is none
    return urlunsplit((scheme, parts.netloc.lower(), parts.path.rstrip("/"), "", ""))
