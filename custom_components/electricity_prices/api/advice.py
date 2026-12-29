"""Which price source suits a household, from what it says about itself and the profile of every source."""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from .price_basis import ALL_PARTS
from .source_profile import ElectricityPricesReservation

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .provider import ElectricityPricesProvider


class ElectricityPricesPricing(StrEnum):
    """How the price of a household's contract comes about."""

    EXCHANGE = "exchange"
    FIXED = "fixed"
    """The same all day."""

    TIME_OF_DAY = "time_of_day"
    """Fixed, with other amounts at other times of the day."""

    UNKNOWN = "unknown"


class ElectricityPricesFeedIn(StrEnum):
    """How a household is paid for what it feeds into the grid."""

    NONE = "none"

    UNPAID = "unpaid"
    """It feeds in and gets nothing for it, as with a balcony power plant. Counts like not feeding in."""

    EXCHANGE = "exchange"
    FIXED = "fixed"


class ElectricityPricesAdviceCase(StrEnum):
    """Why the advice is what it is. Each case has its own text for every source it can recommend."""

    FINISHED = "finished"
    """The source of the household's own supplier, with the price it pays."""

    PARTIAL = "partial"
    """The source of the household's own supplier, which leaves out parts of the price in this country."""

    EXCHANGE = "exchange"
    """Exchange prices, for a contract that follows the exchange or may do."""

    FIXED = "fixed"
    """
    No source knows the contract's price, and it is the same all day. Exchange prices with that price in place of them
    are what is left, and there is nothing to plan.
    """

    TIME_OF_DAY = "time_of_day"
    """As `FIXED`, but the price changes with the time of day, so there is something to plan."""

    FEED_IN = "feed_in"
    """No source knows the contract's price, and the payment for feeding in follows the exchange."""

    NEEDS_ACCOUNT = "needs_account"
    """Nothing fits without registering somewhere else."""

    NO_DATA = "no_data"
    """No source has anything for the country."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesAdvice:
    """
    What to tell the household.

    Attributes:
        case: Why.
        recommended: The key of the source to take, or None if there is none.
        alternatives: The keys of the other sources that fit, the better first.
        zones: The bidding zones of the recommended source in the country.

    """

    case: ElectricityPricesAdviceCase
    recommended: str | None = None
    alternatives: tuple[str, ...] = ()
    zones: tuple[str, ...] = ()


def advise(
    providers: Mapping[str, type[ElectricityPricesProvider]],
    *,
    country: str,
    supplier: str | None,
    pricing: ElectricityPricesPricing,
    new_account: bool,
    feed_in: ElectricityPricesFeedIn = ElectricityPricesFeedIn.NONE,
) -> ElectricityPricesAdvice:
    """
    Return the source that suits a household best, and the others that would do.

    Args:
        providers: The sources to choose from, by key, in the order the setup offers them.
        country: Where the household is (ISO 3166-1 alpha-2).
        supplier: The key of the source of its supplier, or None for any other supplier.
        pricing: How the price of its contract comes about.
        new_account: Whether it would register at a further website.
        feed_in: How it is paid for feeding in. It only matters where no source knows the contract's price.

    """

    def rank(key: str) -> tuple[bool, ...]:
        provider = providers[key]
        profile = provider.profile
        needs_account = bool(provider.credentials)
        return (
            needs_account and not new_account,
            ElectricityPricesReservation.TERMS in profile.reservations,
            profile.lacks_zones_in(country),
            needs_account,
            ElectricityPricesReservation.UNTESTED in profile.reservations,
            not profile.has_past_days,
        )

    # Only a source of exchange prices can stand in for a supplier that has none of its own
    exchange = tuple(
        sorted(
            (
                key
                for key, provider in providers.items()
                if provider.profile.supplier is None and provider.profile.covers(country)
            ),
            key=rank,
        )
    )

    if supplier and (own := providers.get(supplier)) and own.profile.covers(country):
        finished = own.price_basis(country).includes >= ALL_PARTS
        return ElectricityPricesAdvice(
            case=ElectricityPricesAdviceCase.FINISHED if finished else ElectricityPricesAdviceCase.PARTIAL,
            recommended=supplier,
            alternatives=exchange,
        )
    if not exchange:
        return ElectricityPricesAdvice(case=ElectricityPricesAdviceCase.NO_DATA)
    first, *others = exchange
    if providers[first].credentials and not new_account:
        return ElectricityPricesAdvice(case=ElectricityPricesAdviceCase.NEEDS_ACCOUNT, alternatives=exchange)
    case = ElectricityPricesAdviceCase.EXCHANGE
    if pricing in (ElectricityPricesPricing.FIXED, ElectricityPricesPricing.TIME_OF_DAY):
        if feed_in is ElectricityPricesFeedIn.EXCHANGE:
            case = ElectricityPricesAdviceCase.FEED_IN
        elif pricing is ElectricityPricesPricing.TIME_OF_DAY:
            case = ElectricityPricesAdviceCase.TIME_OF_DAY
        else:
            case = ElectricityPricesAdviceCase.FIXED
    return ElectricityPricesAdvice(
        case=case,
        recommended=first,
        alternatives=tuple(others),
        zones=providers[first].profile.zones_in(country),
    )
