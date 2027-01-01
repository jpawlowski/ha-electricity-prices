"""What a household pays for a kilowatt hour: the price of the source and the components it does not contain."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from functools import lru_cache
from itertools import combinations
from typing import Any, Self

MINUTES_PER_DAY = 24 * 60
MINUTES_PER_INTERVAL = 15
DAYS_PER_YEAR = 366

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
    PERCENTAGE = "percentage"
    """A charge in percent of other components, or of the subtotal of everything above it in the list."""
    OTHER = "other"
    VAT = "vat"


KIND = ElectricityPricesComponentKind


class ElectricityPricesComponentArea(StrEnum):
    """
    What makes a component change, in the order the areas count.

    A percentage of everything above it refers to the areas before its own as well.
    """

    SUPPLIER = "supplier"
    GRID = "grid"
    """The grid, and what else depends on the place of the household."""
    TAXES = "taxes"
    """Taxes and levies that are the same for everybody."""


AREA = ElectricityPricesComponentArea
_AREA_ORDER = {area: index for index, area in enumerate(AREA)}

PERCENT_KINDS = frozenset({KIND.MARKUP, KIND.SUPPORT, KIND.PERCENTAGE, KIND.VAT})
"""Kinds whose value is a percentage; that of the others is an amount per kWh."""

EXCHANGE_KINDS = frozenset({KIND.MARKUP, KIND.SUPPORT, KIND.FIXED_ENERGY})
"""Kinds that need to know the exchange price."""

BASE_ENERGY = "energy"
"""What a percentage calls the price of the source, or the fixed price that takes its place."""

BASE_KINDS = (KIND.GRID_FEE, KIND.ENERGY_TAX, KIND.LEVY, KIND.MARGIN, KIND.MARKUP, KIND.BONUS, KIND.OTHER)
"""Kinds a percentage can refer to by name."""

SINGLE_KINDS = frozenset({KIND.MARKUP, KIND.SUPPORT, KIND.FIXED_ENERGY, KIND.VAT})
"""Kinds of which only one applies at a time, in all areas together; the amounts of the others add up."""

FEED_IN_KINDS = (
    KIND.FIXED_ENERGY,
    KIND.MARKUP,
    KIND.BONUS,
    KIND.MARGIN,
    KIND.GRID_FEE,
    KIND.PERCENTAGE,
    KIND.OTHER,
    KIND.VAT,
)
"""Kinds a feed-in price can have. A bonus raises it, and what lowers it is entered as a positive amount."""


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
    One component of a price.

    While an entry limited to some times applies, it replaces the unlimited ones of its kind and area. Of the kinds that
    apply once (`SINGLE_KINDS`), one with dates also replaces one without, and that of an earlier area those of the later
    ones: what the user enters for the supplier or the grid comes before an official amount.

    Attributes:
        kind: What it is.
        value: An amount per kWh in the base unit of the currency, or a percentage (`PERCENT_KINDS`). None if the user has
            not filled it in; it does not count then, while a 0 does.
        name: What the user calls it, for display only.
        threshold: For `support`, the exchange price above which it starts.
        base: For `percentage`, what it refers to: `BASE_ENERGY` and `BASE_KINDS`. Empty means everything above it.
        vat: Whether VAT comes on top of an amount. Percentages follow the amounts they refer to.
        windows: The times of day it is limited to. Empty means all day, as for the other limits.
        weekdays: The days of the week it is limited to, 0 for Monday.
        months: The months it is limited to.
        valid_from: The first day it applies.
        valid_to: The last day it applies.
        area: What makes it change.

    """

    kind: ElectricityPricesComponentKind
    value: float | None
    name: str = ""
    threshold: float = 0.0
    base: frozenset[str] = frozenset()
    vat: bool = True
    windows: tuple[ElectricityPricesDailyWindow, ...] = ()
    weekdays: frozenset[int] = frozenset()
    months: frozenset[int] = frozenset()
    valid_from: date | None = None
    valid_to: date | None = None
    area: ElectricityPricesComponentArea = AREA.SUPPLIER

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], area: ElectricityPricesComponentArea = AREA.SUPPLIER) -> Self:
        """
        Read a stored component. Its area is that of the list it is in.

        Raises:
            ValueError: If a window or a date is none.

        """
        return cls(
            kind=ElectricityPricesComponentKind(data["kind"]),
            value=None if (value := data.get("value")) is None else float(value),
            name=str(data.get("name") or "").strip(),
            threshold=float(data.get("threshold") or 0),
            base=frozenset(data.get("base") or ()),
            vat=bool(data.get("vat", True)),
            windows=tuple(ElectricityPricesDailyWindow.parse(text) for text in data.get("windows") or ()),
            weekdays=frozenset(int(day) for day in data.get("weekdays") or ()),
            months=frozenset(int(month) for month in data.get("months") or ()),
            valid_from=date.fromisoformat(text) if (text := data.get("valid_from")) else None,
            valid_to=date.fromisoformat(text) if (text := data.get("valid_to")) else None,
            area=area,
        )

    @property
    def limited(self) -> bool:
        """Return whether it only applies at some times of the week or the year."""
        return bool(self.windows or self.weekdays or self.months)

    @property
    def group(self) -> tuple[str, str]:
        """Return the entries it competes with: those of its kind and area, or of its kind where only one can apply."""
        return (self.kind, "" if self.kind in SINGLE_KINDS else self.area)

    @property
    def rank(self) -> tuple[int, int]:
        """Return how specific it is: of the applying entries of a group, a higher rank replaces a lower one."""
        single = self.kind in SINGLE_KINDS
        dated = single and bool(self.valid_from or self.valid_to)
        return (-_AREA_ORDER[self.area] if single else 0, 2 * self.limited + dated)

    def applies_at(self, moment: datetime) -> bool:
        """Return whether it counts at a moment, given in the time of the home, before another one replaces it."""
        return self.applies_on(moment.date()) and (not self.windows or _quarter_hour(moment) in _covered(self.windows))

    def applies_on(self, day: date) -> bool:
        """Return whether it counts on a day, at some time of it."""
        return (
            (self.valid_from is None or self.valid_from <= day)
            and (self.valid_to is None or day <= self.valid_to)
            and (not self.weekdays or day.weekday() in self.weekdays)
            and (not self.months or day.month in self.months)
        )

    def overlaps(self, other: Self) -> bool:
        """Return whether both apply at some moment."""
        if self.windows and other.windows and _covered(self.windows).isdisjoint(_covered(other.windows)):
            return False
        starts = [day for day in (self.valid_from, other.valid_from) if day]
        ends = [day for day in (self.valid_to, other.valid_to) if day]
        # A year has every combination of month and day of the week
        first = max(starts) if starts else min(ends) - timedelta(days=DAYS_PER_YEAR) if ends else date(2027, 1, 1)
        last = min([*ends, first + timedelta(days=DAYS_PER_YEAR)])
        return any(
            all(part.applies_on(first + timedelta(days=offset)) for part in (self, other))
            for offset in range((last - first).days + 1)
        )


type _Part = tuple[ElectricityPricesComponent | None, float]
"""A component with its amount in the price; None stands for the price of the source."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesPriceModel:
    """
    The price of a kilowatt hour in one direction.

    Attributes:
        components: What the household pays, area by area in their order. What the source contains already is kept, but
            does not count.
        included: The kinds the prices of the source contain.

    """

    components: tuple[ElectricityPricesComponent, ...] = ()
    included: frozenset[str] = field(default_factory=frozenset)

    @property
    def counted(self) -> tuple[ElectricityPricesComponent, ...]:
        """Return the components that the source does not contain. VAT always counts, for what is added."""
        included = self.included | ({KIND.MARKUP} if KIND.MARGIN in self.included else set())
        return tuple(
            part
            for part in self.components
            if part.value is not None and (part.kind == KIND.VAT or part.kind not in included)
        )

    @property
    def changes_price(self) -> bool:
        """Return whether the price to pay is another one than that of the source."""
        return any(
            (part.value or part.kind == KIND.FIXED_ENERGY) and (part.kind != KIND.VAT or KIND.VAT not in self.included)
            for part in self.counted
        )

    def vat_percent(self, moment: datetime) -> float:
        """Return the VAT at a moment, in the time of the home, in percent."""
        return sum(part.value or 0 for part in _applying(self.counted, moment) if part.kind == KIND.VAT)

    def parts(
        self, moment: datetime, source_price: float, exchange_price: float | None, *, with_vat: bool = True
    ) -> list[_Part]:
        """
        Return what makes up the price at a moment. The first entry is the price of the source.

        Markup and support are measured by the exchange price itself, not by what others have made of it. A fixed price
        takes the place of support as well.

        Args:
            moment: The moment, in the time of the home.
            source_price: The price of the source.
            exchange_price: The net price at the exchange, or None where the source does not tell it.
            with_vat: Whether to add VAT. Without it, what was entered or delivered with VAT still has it.

        """
        applying = _applying(self.counted, moment)
        vat = 1 + (self.vat_percent(moment) if with_vat else 0) / 100
        result: list[_Part] = [(None, source_price if KIND.VAT in self.included else source_price * vat)]
        has_fixed_price = any(part.kind == KIND.FIXED_ENERGY for part in applying)
        for part in applying:
            if part.kind == KIND.VAT or (part.kind in EXCHANGE_KINDS and exchange_price is None):
                continue
            if part.kind == KIND.SUPPORT and has_fixed_price:
                continue
            exchange = exchange_price or 0.0
            value = part.value or 0.0
            amount = value * vat if part.vat else value
            result.append(
                (
                    part,
                    {
                        KIND.MARKUP: exchange * value / 100 * vat,
                        KIND.SUPPORT: -max(0.0, exchange - part.threshold) * value / 100 * vat,
                        KIND.FIXED_ENERGY: amount - exchange * vat,
                        KIND.BONUS: -amount,
                        KIND.PERCENTAGE: 0.0,
                    }.get(part.kind, amount),
                )
            )
        return _with_percentages(result)

    def price(self, moment: datetime, source_price: float, exchange_price: float | None) -> float:
        """Return the price at a moment, see `parts()`."""
        return round(sum(amount for _, amount in self.parts(moment, source_price, exchange_price)), PRICE_DECIMALS)


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesFeedInModel:
    """
    What the household gets for a kilowatt hour it feeds into the grid. A negative price means that it pays.

    Attributes:
        components: What the user entered, with kinds from `FEED_IN_KINDS`.
        stops_when_negative: Whether nothing is paid while the exchange price is negative (Germany: § 51 EEG).
        never_negative: Whether the household never pays for feeding in.
        hourly: Whether the contract pays the mean exchange price of each clock hour. Whoever asks for a price gives it.

    """

    components: tuple[ElectricityPricesComponent, ...] = ()
    stops_when_negative: bool = False
    never_negative: bool = False
    hourly: bool = False

    def pays_fixed(self, moment: datetime) -> bool:
        """Return whether a fixed payment takes the place of the exchange price at a moment, in the time of the home."""
        return any(part.kind == KIND.FIXED_ENERGY for part in _applying(self.components, moment))

    def price(self, moment: datetime, exchange_price: float | None) -> float | None:
        """
        Return the price at a moment, or None if nothing says what is paid.

        Args:
            moment: The moment, in the time of the home.
            exchange_price: The net price at the exchange, or None where the source does not tell it.

        """
        applying = _applying(self.components, moment)
        vat = 1 + sum(part.value or 0 for part in applying if part.kind == KIND.VAT) / 100
        fixed = next((part for part in applying if part.kind == KIND.FIXED_ENERGY), None)
        if fixed is None and exchange_price is None:
            return None
        if self.stops_when_negative and exchange_price is not None and exchange_price < 0:
            return 0.0

        parts: list[_Part] = [(None, 0.0 if fixed else (exchange_price or 0.0) * vat)]
        for part in applying:
            value = part.value or 0.0
            amount = value * vat if part.vat else value
            if part.kind != KIND.VAT:
                signed = {
                    KIND.MARKUP: (exchange_price or 0.0) * value / 100 * vat,
                    KIND.FIXED_ENERGY: amount,
                    KIND.BONUS: amount,
                    KIND.PERCENTAGE: 0.0,
                }
                parts.append((part, signed.get(part.kind, -amount)))
        price = sum(amount for _, amount in _with_percentages(parts))
        return round(max(0.0, price) if self.never_negative else price, PRICE_DECIMALS)


def _with_percentages(parts: list[_Part]) -> list[_Part]:
    """
    Return the parts with the amounts of the percentages filled in.

    A percentage refers to amounts as they count in the price, so it has VAT where they have.

    Args:
        parts: The price of the source and every component that counts, in the order of the list.

    """
    result: list[_Part] = []
    for index, (part, amount) in enumerate(parts):
        if part is None or part.kind != KIND.PERCENTAGE:
            result.append((part, amount))
            continue
        if part.base:
            base = sum(value for other, value in parts if _is_in(other, part.base))
        else:
            # A fixed price is the energy, wherever it is in the list
            later = (value for other, value in parts[index:] if other and other.kind == KIND.FIXED_ENERGY)
            base = sum(value for _, value in result) + sum(later)
        result.append((part, base * (part.value or 0.0) / 100))
    return result


def _is_in(part: ElectricityPricesComponent | None, base: frozenset[str]) -> bool:
    """Return whether a percentage with this base refers to a part."""
    kind = BASE_ENERGY if part is None or part.kind == KIND.FIXED_ENERGY else part.kind
    return kind in base


def _applying(components: Iterable[ElectricityPricesComponent], moment: datetime) -> list[ElectricityPricesComponent]:
    """Return the components that count at a moment: of each group, the most specific ones."""
    applying = [part for part in components if part.value is not None and part.applies_at(moment)]
    ranks: dict[tuple[str, str], tuple[int, int]] = {}
    for part in applying:
        ranks[part.group] = max(ranks.get(part.group, part.rank), part.rank)
    return [part for part in applying if part.rank == ranks[part.group]]


def find_overlap(
    components: Iterable[ElectricityPricesComponent],
) -> tuple[ElectricityPricesComponent, ElectricityPricesComponent] | None:
    """Return two components of which only one can apply, but both do at some moment, or None."""
    exclusive = [part for part in components if part.value is not None and (part.limited or part.kind in SINGLE_KINDS)]
    return next(
        (
            (first, second)
            for first, second in combinations(exclusive, 2)
            if first.group == second.group and first.rank == second.rank and first.overlaps(second)
        ),
        None,
    )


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
