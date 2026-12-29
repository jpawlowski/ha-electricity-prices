---
id: 20261229-feed-in-best-periods
status: accepted
supersedes: 20261229-feed-in-price
rule: .agents/instructions/electricity.entities.instructions.md
---

# The feed-in price has its own best times, by a rule of differences

## Context

Households with solar panels need a second price: what a fed-in kilowatt hour brings. An earlier plan made each price a
channel with a device of its own, but what users act on is the difference between both prices at the same moment.

Some households pay a fixed price for what they use and get the exchange price for what they feed in. Their best times
were only available through actions, so nothing showed them or triggered on them.

## Decision

A home has an optional feed-in price, worked out next to the price to pay from the same source and stored in each
interval as `feed_in`; `total` stays the price to pay. It uses the same components with a sign of its own. Its entities
exist only while the feature is on, and actions search it with `price_type`.

It has best periods of its own (`logic/feed_in_periods.py`): per day the quarter hours within a share of the day's
spread below the highest price, never at or below zero, joined to blocks of a minimum length, and none on a day whose
spread is below about one euro cent. It only uses differences, so the sign and level of the price do not matter. There
are still no levels and ratings.

## Considered options

- **Reuse the period calculation.** It compares with the average in percent, which means nothing around or below zero.
- **Every price sensor a second time.** More than a hundred entities per home, most of them meaningless around zero.
- **A subentry of its own for feeding in.** Two devices for one home, and the difference would belong to neither.

## Consequences

- A new sensor for the price to pay gets no twin for feeding in unless its value means something around zero.
- A fixed payment has no best time: the binary sensor stays off and says why.
