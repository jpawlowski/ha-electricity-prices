---
id: 20261229-feed-in-price
status: accepted
rule: .agents/instructions/electricity.entities.instructions.md
---

# The feed-in price belongs to the home, with a small set of entities

## Context

Households with solar panels need a second price: what a fed-in kilowatt hour brings. An earlier plan made each price
a channel with a device of its own. But what users act on is the difference between both prices at the same moment.

## Decision

A home has an optional feed-in price. It is worked out next to the price to pay, from the same source, and stored in each
interval as `feed_in`; `total` stays the price to pay, so nothing that reads it changes. It uses the same components with
a sign of its own: the user enters what lowers the payment as positive amounts.

Its entities are the current and the next price, the statistics of a day, the difference and two binary sensors. They
exist only while the feature is on. Actions search it with `price_type`.

## Considered options

- **Every price sensor a second time.** More than a hundred entities per home. Levels, ratings and periods compare with an
  average, and that of a feed-in price is often close to zero or below.
- **A subentry of its own for feeding in.** Two devices for one home, and the difference would belong to neither.

## Consequences

- A new sensor for the price to pay does not get a twin for feeding in unless its value means something around zero.
- Best times to feed in stored energy come from the actions, not from a sensor.
