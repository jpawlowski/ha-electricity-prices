"""What every price source has to offer, so that nothing outside this package knows which one it talks to."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from datetime import datetime

    from custom_components.electricity_prices.logic.interval import ElectricityPricesInterval


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesChannel:
    """
    Something a source has its own price series for, such as a home.

    Attributes:
        id: The source's own stable ID.
        name: What the user recognises it by.
        timezone: IANA name of the timezone its days run in, or None when the source does not say.
        has_prices: Whether the source has prices for it, or will have once a signed contract starts.

    """

    id: str
    name: str
    timezone: str | None
    has_prices: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesAccount:
    """The account a set of credentials belongs to, with everything it can read prices for."""

    id: str
    channels: tuple[ElectricityPricesChannel, ...]


class ElectricityPricesProvider(ABC):
    """
    A price source.

    Both methods raise the exceptions of `api.exceptions` and nothing else.
    """

    key: ClassVar[str]
    name: ClassVar[str]
    attribution: ClassVar[str]

    @abstractmethod
    async def async_get_account(self) -> ElectricityPricesAccount:
        """Check the credentials and return what they give access to."""

    @abstractmethod
    async def async_get_prices(
        self, channel_id: str, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """
        Return the prices known for the channel between start and end.

        The list is sorted and free of overlaps. It is shorter than the range while prices are not
        published, and empty where the source has none, such as before a contract starts.
        """
