---
id: 20261229-exchange-prices-one-source
status: accepted
rule: .agents/instructions/electricity.coordinator.instructions.md
---

# Make exchange prices one source with services that stand in for one another

## Context

Energy-Charts, ENTSO-E and Nord Pool publish the results of the same auction. Each was a price source of its own, so a
household relying on one of them had no prices while it failed, although others had them: Energy-Charts did not answer
for a whole day, and only SMARD behind it kept the prices coming. IDs of entries, devices and entities name the source,
and nothing has been released yet.

## Decision

One source, `exchange`, holds an ordered list of services. The next one is asked for the days the first failed for, for
gaps up to today and for a tomorrow that is missing after 14:00 Central European Time. A delivery day comes whole from one
service, so that no currency conversion changes within a day. A day of zeros is a fault if another service has other prices or does not answer; before a day must be published,
every service has to say zero. A request fails where a service failed and a day up to today has no price; the error carries what did arrive, which is
stored before it goes on.
There is one entry, and no unique ID names a service, so changing services never changes an entity.

Tibber and Octopus Energy Germany stay sources of their own, and neither stands in for exchange prices nor the other way
round: they deliver another price, that of a contract, with its own fees and taxes.

## Considered options

**An entry per service, with a second one marked as a stand-in.** Entities for stand-ins would exist without being used,
and users would have to keep two entries with the same settings.

**Mixing services within a day.** Fewer gaps, but the conversions differ, and a day would show a step that is not one of
the market.

## Consequences

- "Reconfigure" on the entry changes services and their order, which extends what
  [the account entry](20261216-account-entry-home-subentry.md) says about it. Moving a home between sources stays as it
  was; between two services nothing moves.
- The interval pool keeps what it already holds, so a day that arrived in part and was completed later can hold two
  services. Their euro prices are the same; only a conversion can differ.
- A new way to the same auction results is a service (`api/exchange_service.py`), not a source.
- Which service delivered a day is kept with each interval, and is shown in the diagnostics.
- A rejected token raises a repair issue whenever it starts no reauthentication, also while nobody delivers;
  reauthentication only where no other chosen service has the zone, because asking for it stops the updates, also those of a service that only failed for now.
- Entries of the former sources `energy_charts`, `entsoe` and `nord_pool` fail to set up with a message; no migration.
