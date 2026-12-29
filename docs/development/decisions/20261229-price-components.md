---
id: 20261229-price-components
status: accepted
rule: .agents/instructions/electricity.coordinator.instructions.md
supersedes: 20261229-exchange-prices-stored-raw
---

# The price to pay is the price of the source plus a list of components

## Context

The first form for exchange prices had one field each for markup, surcharges, grid fee and VAT, shaped by German
contracts. Sources differ in more than "exchange price or not": Tibber's price contains the grid fee in Germany but not in
Sweden, measured against real prices. Markets also differ in what they charge by time, weekday, season and year, and
Norway's state support depends on the exchange price.

## Decision

Every source says per country which parts its price contains (`price_basis()`). The home holds a list of components, each
with a kind, a value and optional limits. The kind alone decides how it counts.

- **What the source contains stays in the list but does not count.** So the list survives a change of the source.
- **A limited entry replaces the unlimited ones of its kind** while it applies. Amounts valid at the same time add up,
  since a bill can have several levies; of VAT, support, a fixed price and a percentage margin, only one applies. Bands inside of an entry would have needed
  a list in a list, which the forms of Home Assistant do not handle well.
- **A percentage refers to kinds of components, or to everything above it in the list.** With the order of the list, a
  percentage on a percentage needs no syntax. VAT stays apart, because it applies to entries marked for it.
- **The pool keeps what the source said**, and the price is worked out when reading, for entities and actions alike. An
  interval carries the values of the source in `source`, so working it out again starts there.
- **Levels are worked out as soon as a component changes the price**, and for sources without levels.
- **An exchange rate is the last one from before the auction** of a day, and **Energy-Charts is asked before SMARD**, as in the
  record this one replaces.

## Considered options

- **More fields in the form.** Every market would need its own, in the code and in five languages.
- **A template for the price.** Covers everything, but asks users to write Jinja, and no check could explain a mistake.
- **Amounts in the country templates.** They change every year and by grid company; a wrong preset is worse than none.

## Consequences

- The pool fetches four more days for the levels, but only for homes that need them, and never at the cost of the prices
  the sensors show.
- VAT is a component, so a temporary rate needs no code.
- Charges that are not per kWh stay out, and so do monthly limits of the state support.
- Two homes in the same zone cannot have different components: the zone is the ID of the home.
