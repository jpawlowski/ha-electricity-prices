"""The price interval every source delivers."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesInterval:
    """
    One price with its validity.

    Attributes:
        start: Start of the interval, timezone-aware.
        end: End of the interval (exclusive), timezone-aware, a multiple of 15 minutes after the start.
        total: What one kWh costs, in the currency's base unit (EUR, not cent).
        energy: The part of the total that pays for the energy itself, or None when the source does not split it.
        tax: The rest of the total: taxes, fees and surcharges, or None when the source does not split it.
        level: The price level the source itself states (VERY_CHEAP … VERY_EXPENSIVE), or None where it has none.
        delivered_by: The key of the service that delivered it, for a source that asks several. Otherwise None.

    """

    start: datetime
    end: datetime
    total: float
    energy: float | None = None
    tax: float | None = None
    level: str | None = None
    delivered_by: str | None = None

    def __post_init__(self) -> None:
        """Reject what could not be placed on the time axis."""
        if self.start.tzinfo is None or self.end.tzinfo is None:
            msg = "start and end need a time zone"
            raise ValueError(msg)
        if self.end.timestamp() <= self.start.timestamp():
            msg = f"interval ends at or before its start: {self.start.isoformat()}"
            raise ValueError(msg)
