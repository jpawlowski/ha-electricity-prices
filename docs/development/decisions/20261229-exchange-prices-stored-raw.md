---
id: 20261229-exchange-prices-stored-raw
status: accepted
rule: .agents/instructions/electricity.coordinator.instructions.md
---

# Store the exchange price and work out what a household pays when reading

## Context

An exchange delivers one net price for a whole zone, in euro per MWh and without a price level. What a household pays
depends on its contract and its grid, and users correct those numbers until their bill matches.

## Decision

The interval pool keeps the exchange price, converted to the currency of the zone. The coordinator works out the price
to pay, its components and the level each time it reads the pool, for the entities and for the actions alike. The
exchange price stays in `energy`, and everything is worked out from it, so doing it twice changes nothing.

- **Levels compare the price to pay with the average of the 72 hours before**, at 60, 90, 115 and 140 %. Measured on two
  days against Tibber's own levels; the outer two limits did not occur there.
- **The exchange rate of a day is the last one from before its auction.** It is known when the prices arrive and does not
  depend on when they are fetched.
- **Energy-Charts first, SMARD as stand-in.** Only the zones both have are offered: their prices come from SMARD under
  CC BY 4.0, the others are for private and internal use only.

## Considered options

**Apply the components when fetching.** Entities would read finished prices, but every correction would have to fetch
days of prices again, from a source that allows two requests a minute.

**A template for the price.** Covers every contract, but asks users to write Jinja, and no check could explain a mistake.

## Consequences

- The pool of such a home keeps four more days, for the levels: 72 hours, and a day to spare for the change to summer time.
- A component that needs more than the price and the time of day needs a new field in the formula.
- Two homes in the same zone cannot have different components: the zone is the ID of the home.
