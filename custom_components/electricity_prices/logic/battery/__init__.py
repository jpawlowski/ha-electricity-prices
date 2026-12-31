"""
Plan a battery over the quarter hours ahead, from prices, expected consumption and expected sun.

The shape of the inputs and of a plan, which entities, the card and blueprints build on:

Inputs
    `Quarter`: `start` (aware datetime, the beginning of the quarter hour), `buy_price` per kWh, `sell_price` per kWh
    paid for feeding in (None where nothing is paid or known, may be negative), `consumption_kwh` and `sun_kwh`
    expected in the quarter hour. The quarter hours follow one another without a gap, up to the end of the known
    prices. Money is in the currency of the prices, energy in kWh, power in W.

    `Battery`: `capacity_kwh`, `soc_percent` now, `reserve_percent` never used, `target_percent` up to which the grid
    charges it (the sun may fill it fully), `charge_power_w`, `discharge_power_w`, `round_trip_efficiency` (each
    direction keeps its square root), `min_advantage` per kWh taken out of the battery, and the permissions
    `may_charge_from_grid` and `may_feed_in`, both off by default. A `Battery` out of range (no capacity, a negative
    power, an efficiency of 0 or above 1, ...) raises `ValueError`.

    A `consumption_kwh` of 0 in every quarter hour means that nothing is known of the house: nothing is bought from the
    grid then.

    `plan_battery(quarters, battery, running_share=..., current_state=..., quarters_in_state=...)`: the first quarter
    hour is the running one, of which `running_share` is still ahead; give the state the battery is in, so that a new
    plan does not change it without a gain.

Plan
    `steps`: one `Step` per quarter hour with `start`, `end`, `state`, `soc_percent` expected at its end and the flows
    `from_grid_kwh`, `to_grid_kwh`, `from_sun_kwh` and `from_grid_to_battery_kwh` (both as taken at the plug of the
    battery) and `from_battery_kwh` (as delivered by it). Of the running quarter hour the flows are those still ahead.

    `changes`: the first step and every step whose state differs from the one before, each a `Change` with `index` into
    `steps`, `state` and `reason`. A `Reason` is a `code` and `numbers`, not text:

    | code             | state        | numbers                                                               |
    | ---------------- | ------------ | --------------------------------------------------------------------- |
    | `cheap_charge`   | charge       | `price`, `price_with_losses`, `later_price` of the use it buys for    |
    | `kept_for_later` | hold         | `price`, `later_price` of the use it is kept for                      |
    | `at_reserve`     | hold, normal | `price`, `soc_percent`                                                |
    | `not_worth_it`   | hold         | `price`                                                               |
    | `covers_house`   | normal       | `price`                                                               |
    | `stores_sun`     | normal       | `price`, `surplus_kwh` of the sun in this quarter hour                |
    | `sells_high`     | feed         | `price` paid for feeding in, `later_price` if any                     |
    | `no_consumption` | hold, normal | `price`; the grid would be allowed, but nothing is known of the house |

    A `later_price` is missing where the plan has no such use: the energy is then kept beyond the known prices.

    `saving`: what the plan is expected to save against being in the state `normal` all the time: money for the grid
    less money for feeding in, plus the difference in the value of the energy left at the end. The minimum advantage
    is not taken off.

The states are `State.NORMAL` (the battery covers the house, sun goes in), `State.HOLD` (nothing comes out, sun still
goes in), `State.CHARGE` (from the grid at full power, sun included) and `State.FEED` (out at full power, to the house
and the grid; the sun goes to the grid too). Every step in `charge` takes energy from the grid into the battery, and in
every step in `feed` more goes to the grid than would otherwise, out of the battery or from sun it would have taken in,
so either state ends where that does.
"""

from .model import Battery, Change, Plan, Quarter, Reason, State, Step
from .planner import plan_battery

__all__ = ["Battery", "Change", "Plan", "Quarter", "Reason", "State", "Step", "plan_battery"]
