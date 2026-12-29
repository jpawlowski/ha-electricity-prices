---
id: 20261229-constant-price-entities-disabled
status: accepted
rule: .agents/instructions/electricity.entities.instructions.md
---

# Disable, not leave out, the entities that say nothing with a constant price

## Context

With a fixed tariff most entities only ever show one value. The price can start to vary at any time: a new contract,
grid fees by time of day, a price component with a time window. Home Assistant also disables entities for other reasons
and keeps what it disabled.

## Decision

The entities are created and disabled by default, never left out, so that the user can turn any of them on. They are
enabled again once the price certainly varies. Where a source cannot say what kind of contract it is, and for a
time-travel view, the prices do:
three days of one price are constant, one differing quarter hour is not, and less than that changes nothing. What was disabled for this
reason carries an option in the entity registry, written when the entity is created.

## Consequences

The option is the only way to tell these entities, after a restart or an update, from those disabled for everybody or
by the entry's own setting, which also read `disabled_by: integration`; its name must not change. Existing entities are
never disabled, so a home set up before keeps its list, and Home Assistant restores a removed home's entities as they
were for 30 days.
