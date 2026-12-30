"""
What a service of exchange prices has to offer.

All of them publish the result of the same auction, so the source "Exchange prices" (`exchange/`) can let one stand in
for another. Each service has a folder of its own. How to add one: docs/development/PROVIDERS.md.
"""

from abc import ABC, abstractmethod
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, ClassVar

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    import aiohttp

    from .exchange_price import ElectricityPricesZone
    from .interval import ElectricityPricesInterval
    from .provider import ElectricityPricesCredentialField


others_wait: ContextVar[bool] = ContextVar("others_wait", default=False)
"""Whether another service stands behind the one being asked, so that a slow one is not waited for as long."""


class ElectricityPricesExchangeService(ABC):
    """
    One place to get exchange prices from.

    Attributes:
        key: Identifies the service in config entries and names its setup steps: `service_<key>` and `reconfigure_<key>`.
        name: The name users know it by, not translated.
        data_credit: Who the attribution has to name, where a licence asks for more than `name`.
        credentials: What the user enters to use it, in the order of the form. Empty for a service without login.
        setup_placeholders: Values the texts of its setup steps refer to, such as a link.
        requires_confirmation: Whether the setup only goes on once the user ticks a box, under the text of its step. The
            tick is not stored.
        asks_by_day: Whether it makes a request for every day of a range, so that days nobody needs are not to be
            spanned.
        zones: The codes of the bidding zones it has.
        reserves: Where else the service gets prices itself, by key: the name, and who to credit for them. Their
            intervals carry the key as `delivered_by`.
        terms_forbid_use: Whether the terms of the service do not allow this use, so that it is never preselected
            while another service will do.

    """

    key: ClassVar[str]
    name: ClassVar[str]
    data_credit: ClassVar[str | None] = None
    credentials: ClassVar[tuple[ElectricityPricesCredentialField, ...]] = ()
    setup_placeholders: ClassVar[Mapping[str, str]] = {}
    requires_confirmation: ClassVar[bool] = False
    asks_by_day: ClassVar[bool] = False
    zones: ClassVar[frozenset[str]]
    reserves: ClassVar[Mapping[str, tuple[str, str]]] = {}
    terms_forbid_use: ClassVar[bool] = False

    @abstractmethod
    def __init__(
        self,
        credentials: Mapping[str, Any],
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        """Set up the service without talking to it, with the arguments of `ElectricityPricesProvider`."""

    @abstractmethod
    async def async_get_prices(
        self, zone: ElectricityPricesZone, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """
        Return the prices of a zone it has, from start (inclusive) to end (exclusive), in the currency of the zone.

        Less means the service has no prices for the rest. It raises the exceptions of `api.exceptions` and nothing
        else; only rejected credentials raise the one for authentication.
        """
