---
id: 20270101-official-amounts-prefilled
status: accepted
rule: .agents/instructions/electricity.config_flow.instructions.md
---

# Official amounts are filled in, and a saved list is never changed

## Context

The record on [price components](20261229-price-components.md) rejected amounts in the country templates: they change
every year, and a wrong preset is worse than none. In practice, users faced a list of empty entries for taxes and levies
that are the same for everybody and that a law or a regulator publishes. The rest of that record stands.

## Decision

- **`logic/price/official_fees.py` holds the amounts that practically every household of a country or price zone pays**,
  each with its official source. Everything else is an entry without an amount. A source that is not official is no
  source: then the entry stays empty.
- **A fee is a chain of amounts, each with its first day.** So amounts cannot overlap or leave a gap. The last one goes on
  in a list even where its source names a last day: an old amount is closer to the bill than none. That day is kept in the
  table, and once it is over, the settings of the home say that the amount has ended.
- **A saved list belongs to the user.** An update never changes it. Where it still has an amount that another one follows,
  the settings of the home say so.
- **An outdated entry is recognized by its kind and amount**, not by a mark. The form of Home Assistant does not accept
  fields it does not show, and this way it also works for what users typed in.
- **The hint about missing fees names each entry without an amount**, since amounts for tax and levies no longer mean that
  the grid fee is there.

## Considered options

- **A switch that keeps the official amounts up to date.** Prices would change with an update, without the user.
- **Fetching the amounts.** No office publishes them in a form a program can read, for more than one country.

## Consequences

- Somebody has to go through the table at least each December, and for some countries during the year.
- Past amounts stay in the table, since they are how an outdated entry is recognized.
