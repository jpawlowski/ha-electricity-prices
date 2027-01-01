"""
Entities that say nothing while the price of a home is the same all day, every day.

With such a price, a home would start with dozens of entities that only ever show one value: the price again as an
average, a lowest and a highest one, a level that is always normal, periods that never happen. They are disabled when
Home Assistant creates them, never later, and enabled again once the price can vary.

The rule for an entity: it is disabled only if all it could ever show follows from the one price. What shows the price
itself, what tells about the source, the contract and the home, and what the user turned on stays. So do the entities of
the feed-in price, whose price can vary while the other does not, and whatever tells of a change to come, such as the
average price of tomorrow before a new tariff begins. In doubt, an entity stays enabled.
"""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import DOMAIN, LOGGER
from custom_components.electricity_prices.coordinator.helpers import get_intervals_for_day_offsets
from custom_components.electricity_prices.logic.price.components import ElectricityPricesComponentKind
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
    from custom_components.electricity_prices.data import ElectricityPricesConfigEntry

# The option in the entity registry that tells these apart from what is disabled for everybody.
MARKER = "disabled_for_constant_price"

_PERIODS = (
    "period",
    "end_time",
    "next_start_time",
    "next_in_minutes",
    "progress",
    "remaining_minutes",
)

KEYS_WITHOUT_MEANING = frozenset(
    {
        # The price again, under another name
        "next_interval_price",
        "current_hour_average_price",
        "next_hour_average_price",
        "average_price_today",
        "lowest_price_today",
        "highest_price_today",
        "lowest_price_tomorrow",
        "highest_price_tomorrow",
        *(f"next_avg_{hours}h" for hours in range(1, 6)),
        # Always normal, the first of the day, or flat
        "current_interval_price_level",
        "next_interval_price_level",
        "current_hour_price_level",
        "next_hour_price_level",
        "today_price_level",
        "tomorrow_price_level",
        "current_interval_price_rank_today",
        "today_volatility",
        "day_pattern_today",
        "current_price_trend",
        "next_price_trend_change",
        "next_price_trend_change_in",
        *(f"price_outlook_{hours}h" for hours in range(1, 6)),
        *(f"price_trajectory_{hours}h" for hours in range(2, 6)),
        "current_price_phase",
        "current_price_phase_end_time",
        "current_price_phase_remaining_minutes",
        "next_price_phase",
        "in_rising_price_phase",
        "in_falling_price_phase",
        "in_flat_price_phase",
        # Periods that never happen
        *(f"{period}_{name}" for period in ("best_price", "peak_price") for name in _PERIODS),
    }
)

# Where the source cannot say, so many whole days of one price before the price counts as constant: a dynamic price is
# never the same for that long.
_DAYS_TO_TELL = (-2, -1, 0)

# The kinds of price components that are a share of the price at the exchange
_PERCENT_OF_EXCHANGE = frozenset({ElectricityPricesComponentKind.MARKUP, ElectricityPricesComponentKind.SUPPORT})


def price_varies(coordinator: ElectricityPricesDataUpdateCoordinator) -> bool | None:
    """
    Return whether the price of a home can change, None where nothing says so.

    The prices of an exchange vary, also with a fixed price in their place: the feed-in price and planning by the
    exchange depend on them. So does a home whose own price components are limited to some times or are a share of the
    exchange price. Otherwise the contract says, and where it cannot, the prices do. A time-travel view shows another
    time than today's contract speaks of, so its prices decide.

    A source that cannot say what the contract is, such as Tibber, has nothing to tell before the contract has prices:
    a home added before it begins starts with everything enabled.
    """
    home = coordinator.home_config
    contract = coordinator.contract
    counted = home.price_model(coordinator.hass.config.country).counted
    kinds = {part.kind for part in counted}
    # An exchange source has no contract. A supplier that also tells the exchange price has one, and may sell at a
    # fixed price.
    if home.price_basis.has_exchange_price and (
        contract is None or ElectricityPricesComponentKind.FIXED_ENERGY in kinds
    ):
        return True
    if kinds & _PERCENT_OF_EXCHANGE or any(part.limited for part in counted):
        return True
    if coordinator.view is None and contract and contract.varies is not None:
        return contract.varies
    return _prices_vary(coordinator)


def _prices_vary(coordinator: ElectricityPricesDataUpdateCoordinator) -> bool | None:
    """
    Return what the known prices tell: True as soon as one differs, False once enough days are the same.

    None before that, such as before the first prices have arrived.
    """
    time = coordinator.time
    days = {
        offset: get_intervals_for_day_offsets(coordinator.data, [offset], time=time) for offset in (*_DAYS_TO_TELL, 1)
    }
    if len({round(interval["total"], 6) for day in days.values() for interval in day}) > 1:
        return True
    whole = (
        len(days[offset]) >= time.get_expected_intervals_for_day(time.get_home_day_boundaries(offset)[0].date())
        for offset in _DAYS_TO_TELL
    )
    return False if all(whole) else None


@callback
def async_enable_for_varying_price(hass: HomeAssistant, entry: ElectricityPricesConfigEntry) -> None:
    """
    Enable what was disabled for a constant price, once the price of its home can vary.

    Only where it is certain that it varies: a source that cannot say at the moment changes nothing. What the user
    disabled stays disabled. Home Assistant reloads the entry after enabling.
    """
    registry = er.async_get(hass)
    marked = [
        entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.options.get(DOMAIN, {}).get(MARKER)
    ]
    if not marked:
        return
    varying = {
        home.subentry_id for home in entry.runtime_data.homes_and_views() if price_varies(home.coordinator) is True
    }
    enabled = 0
    for entity in marked:
        if entity.config_subentry_id not in varying:
            continue
        if entity.disabled_by is er.RegistryEntryDisabler.INTEGRATION:
            registry.async_update_entity(entity.entity_id, disabled_by=None)
            enabled += 1
        # The mark has done its work, also on what the user disabled or enabled since
        registry.async_update_entity_options(entity.entity_id, DOMAIN, None)
    if enabled:
        LOGGER.info(
            "The price can vary now: enabled %d entities that were disabled for a constant price. "
            "Home Assistant reloads the integration to add them",
            enabled,
        )
