---
id: 20261229-several-homes-per-price-zone
status: accepted
rule: .agents/instructions/electricity.config_flow.instructions.md
---

# Tell homes in one price zone apart by a key of their own

## Context

The homes of a source with price zones are zones, so their ID at the source is the code of the zone. Two houses in one
zone pay different grid fees and need a home each. Unique IDs, device identifiers and the link of a time-travel view
were built from the ID at the source, and they cannot change after a release without a migration.

## Decision

A home has its ID at the source (`home_id`), used to ask for prices, and a key (`home_config.key`), used for
everything that must not collide. The key of the first home in a zone is the code of the zone and is not stored. A
further one stores `<zone>_<ULID>`, made when it is added or moved there. It never changes.

The pools of an entry ask a source with zones through one object (`coordinator/shared_prices.py`), so a zone is
fetched once for all of them.

## Considered options

**The subentry ID as the key.** Every home would have one, but removing a home and adding it again would no longer
find its entities and their history, and a setup flow does not know the ID in advance.

**A number counting up per zone.** It reads better in unique IDs, but the highest number ever used would have to be
stored beyond the homes, or a new home would take over what a removed one left behind.

## Consequences

- Whatever has to differ between homes is derived from the key, never from `home_id`.
- A zone that no home is in gets the bare code again, and with it what a removed first home left in the registry.
