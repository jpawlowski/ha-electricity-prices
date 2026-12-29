"""What a household pays for a kilowatt hour: the price of the source and the components it does not contain."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from functools import lru_cache
from itertools import combinations
from typing import Any, Self

MINUTES_PER_DAY = 24 * 60
MINUTES_PER_INTERVAL = 15

PRICE_DECIMALS = 6


class ElectricityPricesComponentKind(StrEnum):
    """
    What a component is, which also says how it counts.

    A source names the kinds its prices contain with the same words (`ElectricityPricesPriceBasis` in `api/`).
    """

    GRID_FEE = "grid_fee"
    ENERGY_TAX = "energy_tax"
    LEVY = "levy"
    MARGIN = "margin"
    MARKUP = "markup"
    """A margin in percent of the exchange price."""
    BONUS = "bonus"
    """An amount that lowers the price."""
    SUPPORT = "support"
    """The state pays a share, in percent, of what the exchange price is above a threshold (Norway: strømstøtte)."""
    FIXED_ENERGY = "fixed_energy"
    """A fixed price takes the place of the exchange price (Norway: Norgespris)."""
    OTHER = "other"
    VAT = "vat"


KIND = ElectricityPricesComponentKind

PERCENT_KINDS = frozenset({KIND.MARKUP, KIND.SUPPORT, KIND.VAT})
"""Kinds whose value is a percentage; that of the others is an amount per kWh."""

EXCHANGE_KINDS = frozenset({KIND.MARKUP, KIND.SUPPORT, KIND.FIXED_ENERGY})
"""Kinds that need to know the exchange price."""


@dataclass(frozen=True, slots=True)
class ElectricityPricesDailyWindow:
    """A time of day, in minutes from midnight. An end at or before the start is on the next day."""

    start: int
    end: int

    @classmethod
    def parse(cls, text: str) -> Self:
        """
        Read a window such as "17:00-20:00" or "22:00-06:00"; "24:00" is the end of the day.

        Raises:
            ValueError: If the text is no window, is empty, or does not start and end on a quarter hour.

        """
        start, separator, end = text.replace("–", "-").partition("-")
        window = cls(_parse_minutes(start), _parse_minutes(end))
        if not separator or window.start in (window.end, MINUTES_PER_DAY):
            msg = f"Not a time window: {text!r}"
            raise ValueError(msg)
        return window

    def __str__(self) -> str:
        """Return the window the way it is entered."""
        return f"{_format_minutes(self.start)}-{_format_minutes(self.end)}"

    def intervals(self) -> set[int]:
        """Return the quarter hours of the day in the window, each by its start in minutes."""
        end = self.end if self.end > self.start else self.end + MINUTES_PER_DAY
        return {minute % MINUTES_PER_DAY for minute in range(self.start, end, MINUTES_PER_INTERVAL)}


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesComponent:
    """
    One component of a price. While an entry limited to some times applies, it replaces the unlimited ones of its kind.

    Attributes:
        kind: What it is.
        value: An amount per kWh in the base unit of the currency, or a percentage (`PERCENT_KINDS`).
        name: What the user calls it, for display only.
        threshold: For `support`, the exchange price above which it starts.
        vat: Whether VAT comes on top of the value.
        windows: The times of day it is limited to. Empty means all day, as for the other limits.
        weekdays: The days of the week it is limited to, 0 for Monday.
        months: The months it is limited to.
        valid_from: The first day it applies.
        valid_to: The last day it applies.

    """

    kind: ElectricityPricesComponentKind
    value: float
    name: str = ""
    threshold: float = 0.0
    vat: bool = True
    windows: tuple[ElectricityPricesDailyWindow, ...] = ()
    weekdays: frozenset[int] = frozenset()
    months: frozenset[int] = frozenset()
    valid_from: date | None = None
    valid_to: date | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """
        Read a stored component.

        Raises:
            ValueError: If a window or a date is none.

        """
        return cls(
            kind=ElectricityPricesComponentKind(data["kind"]),
            value=float(data.get("value") or 0),
            name=str(data.get("name") or "").strip(),
            threshold=float(data.get("threshold") or 0),
            vat=bool(data.get("vat", True)),
            windows=tuple(ElectricityPricesDailyWindow.parse(text) for text in data.get("windows") or ()),
            weekdays=frozenset(int(day) for day in data.get("weekdays") or ()),
            months=frozenset(int(month) for month in data.get("months") or ()),
            valid_from=date.fromisoformat(text) if (text := data.get("valid_from")) else None,
            valid_to=date.fromisoformat(text) if (text := data.get("valid_to")) else None,
        )

    @property
    def limited(self) -> bool:
        """Return whether it only applies at some times of the week or the year."""
        return bool(self.windows or self.weekdays or self.months)

    def valid_on(self, day: date) -> bool:
        """Return whether a day is within its dates."""
        return (self.valid_from is None or self.valid_from <= day) and (self.valid_to is None or day <= self.valid_to)

    def applies_at(self, moment: datetime) -> bool:
        """Return whether it counts at a moment, given in the time of the home, before another one replaces it."""
        return (
            self.valid_on(moment.date())
            and (not self.weekdays or moment.weekday() in self.weekdays)
            and (not self.months or moment.month in self.months)
            and (not self.windows or _quarter_hour(moment) in _covered(self.windows))
        )

    def overlaps(self, other: Self) -> bool:
        """Return whether both apply at some moment."""
        starts = [day for day in (self.valid_from, other.valid_from) if day]
        ends = [day for day in (self.valid_to, other.valid_to) if day]
        return (
            (not starts or not ends or max(starts) <= min(ends))
            and _share(self.weekdays, other.weekdays)
            and _share(self.months, other.months)
            and _share(_covered(self.windows), _covered(other.windows))
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesPriceModel:
    """
    The price of a kilowatt hour in one direction.

    Attributes:
        components: What the user entered, also what the source contains already; that is kept, but does not count.
        included: The kinds the prices of the source contain.

    """

    components: tuple[ElectricityPricesComponent, ...] = ()
    included: frozenset[str] = field(default_factory=frozenset)

    @property
    def counted(self) -> tuple[ElectricityPricesComponent, ...]:
        """Return the components that the source does not contain. VAT always counts, for what is added."""
        included = self.included | ({KIND.MARKUP} if KIND.MARGIN in self.included else set())
        return tuple(part for part in self.components if part.kind == KIND.VAT or part.kind not in included)

    @property
    def changes_price(self) -> bool:
        """Return whether the price to pay is another one than that of the source."""
        return any(part.value and (part.kind != KIND.VAT or KIND.VAT not in self.included) for part in self.counted)

    def parts(
        self, moment: datetime, source_price: float, exchange_price: float | None
    ) -> list[tuple[ElectricityPricesComponent | None, float]]:
        """
        Return what makes up the price at a moment, VAT included. The first entry is the price of the source.

        Markup and support are measured by the exchange price itself, not by what others have made of it. A fixed price
        takes the place of support as well.

        Args:
            moment: The moment, in the time of the home.
            source_price: The price of the source.
            exchange_price: The net price at the exchange, or None where the source does not tell it.

        """
        applying = self._applying(moment)
        vat = 1 + sum(part.value for part in applying if part.kind == KIND.VAT) / 100
        result: list[tuple[ElectricityPricesComponent | None, float]] = [
            (None, source_price if KIND.VAT in self.included else source_price * vat)
        ]
        has_fixed_price = any(part.kind == KIND.FIXED_ENERGY for part in applying)
        for part in applying:
            if part.kind == KIND.VAT or (part.kind in EXCHANGE_KINDS and exchange_price is None):
                continue
            if part.kind == KIND.SUPPORT and has_fixed_price:
                continue
            exchange = exchange_price or 0.0
            amount = {
                KIND.MARKUP: exchange * part.value / 100,
                KIND.SUPPORT: -max(0.0, exchange - part.threshold) * part.value / 100,
                KIND.FIXED_ENERGY: part.value - exchange,
                KIND.BONUS: -part.value,
            }.get(part.kind, part.value)
            result.append((part, amount * vat if part.vat else amount))
        return result

    def price(self, moment: datetime, source_price: float, exchange_price: float | None) -> float:
        """Return the price at a moment, see `parts()`."""
        return round(sum(amount for _, amount in self.parts(moment, source_price, exchange_price)), PRICE_DECIMALS)

    def _applying(self, moment: datetime) -> list[ElectricityPricesComponent]:
        """Return the components that count at a moment; a limited one replaces the unlimited ones of its kind."""
        applying = [part for part in self.counted if part.applies_at(moment)]
        replaced = {part.kind for part in applying if part.limited}
        return [part for part in applying if part.limited or part.kind not in replaced]


def find_overlap(
    components: Iterable[ElectricityPricesComponent],
) -> tuple[ElectricityPricesComponent, ElectricityPricesComponent] | None:
    """Return two limited components of the same kind that apply at the same time, or None."""
    limited = [part for part in components if part.limited]
    return next(
        (
            (first, second)
            for first, second in combinations(limited, 2)
            if first.kind == second.kind and first.overlaps(second)
        ),
        None,
    )


def _share(first: Collection[int], second: Collection[int]) -> bool:
    """Return whether two limits have something in common; an empty one is none."""
    return not first or not second or not set(first).isdisjoint(second)


@lru_cache(maxsize=256)
def _covered(windows: tuple[ElectricityPricesDailyWindow, ...]) -> frozenset[int]:
    """Return the quarter hours of the day in the windows, each by its start in minutes."""
    return frozenset(minute for window in windows for minute in window.intervals())


def _quarter_hour(moment: datetime) -> int:
    """Return the start of the quarter hour a moment is in, in minutes from midnight."""
    return moment.hour * 60 + moment.minute // MINUTES_PER_INTERVAL * MINUTES_PER_INTERVAL


def _parse_minutes(text: str) -> int:
    """Return a time of day on a quarter hour in minutes from midnight."""
    text = text.strip()
    if text == "24:00":
        return MINUTES_PER_DAY
    parsed = datetime.strptime(text, "%H:%M")
    minutes = parsed.hour * 60 + parsed.minute
    if minutes % MINUTES_PER_INTERVAL:
        msg = f"Not on a quarter hour: {text!r}"
        raise ValueError(msg)
    return minutes


def _format_minutes(minutes: int) -> str:
    """Return minutes from midnight as a time of day."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
