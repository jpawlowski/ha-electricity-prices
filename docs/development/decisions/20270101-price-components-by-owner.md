---
id: 20270101-price-components-by-owner
status: accepted
rule: .agents/instructions/electricity.config_flow.instructions.md
supersedes: 20270101-official-amounts-prefilled
---

# Price components are split by what makes them change, and the integration keeps official amounts up to date

## Context

One list held everything a household pays, with the official amounts filled in. Changing the supplier meant finding its
entries among the taxes, and each new tax rate was for every user to enter, since a saved list is never changed.
The record on [price components](20261229-price-components.md) still holds for how each kind counts.

## Decision

- **Three lists: supplier, grid and location, taxes and levies.** An entry does not say where it belongs, its list does.
  A fee of the table without an amount is under grid and location, whatever its kind, because it depends on the place.
- **Taxes and levies come from `logic/price/official_fees.py` while the price is worked out**, with all their dates, and
  only the switch is stored. So an update brings new amounts, and past days keep theirs.
- **The switch is stored when a home is added**: on where the source contains no fees and the table knows the country.
  Where a source contains a part of them, the price would otherwise rise by the taxes but not by the grid fee.
  A missing switch means off.
- **Turned off, the list is filled with the same entries and dates**, so that changes no price. Only then does the user get
  hints on newer amounts. Turning it on deletes the list.
- **A limited entry replaces only entries of its own list.** An own levy for the evening would otherwise push out the
  official ones. Of the kinds that apply once, such as VAT, the entry of the user comes before the official one.
- **The lists count in the order supplier, grid, taxes**, so a percentage of everything above it, such as the Spanish
  electricity tax, covers what the user entered.
- **New values from a day on** end what counts that day on the day before. The page shows entries that start later and
  never removes one unseen.
- **The bare exchange price is a choice of its own** that keeps the lists and does not count them.

## Considered options

- **Filling in the amounts once and leaving the list to the user**, as in the record this one replaces. Prices never
  change with an update, but most lists would be out of date after a year.
- **One list with a mark on the official entries.** The form of Home Assistant does not accept fields it does not show.
- **Fetching the amounts.** No office publishes them in a form a program can read, for more than one country.

## Consequences

- An update changes prices. So the page shows each amount with its last day and links the sources.
- **Somebody has to go through the table each December**, and for some countries during the year. Where the next amount
  is missing, the last one goes on, and the settings of the home say that it has ended.
- The price of a home depends on the country set in Home Assistant, because Luxembourg shares its zone with Germany.
- A switch of the contract to billing by the hour has no first day.
