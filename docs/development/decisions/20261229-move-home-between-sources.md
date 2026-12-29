---
id: 20261229-move-home-between-sources
status: accepted
rule: .agents/instructions/electricity.config_flow.instructions.md
---

# Move a home between price sources by moving its devices and registry entries

## Context

A home is a subentry of the account at its price source, and its unique IDs start with source, account and home. A user
who changes the supplier, or wants to be independent of one, moves to another account. Removing the home and adding it
again would lose entity IDs chosen by the user, names, areas and, with other entity IDs, the history.

## Decision

The unique IDs keep naming the source. A change creates the home's subentry and those of its time-travel views in the
entry of the new source, moves their registry entries there under the new unique IDs, moves their devices, and removes
the old subentries only once the new entry is set up. Entities the new source has no data for move too, unavailable, so
that moving back revives them. A change a restart or power loss interrupted is finished at
the next start: the subentry keeps its ID, so registry entries in an entry that lacks their subentry move to the one
that has it, and of a home in two entries the one with the older registry entries stays.

## Considered options

**Unique IDs without the source**, such as one built from an ID of our own per home. Nothing would be rewritten, but the
home would still move between entries, and removing an account and connecting it again would no longer find the same
entities.

## Consequences

- Everything that is unique per home has to be derived from the registry, or move with it: a new kind of registry entry
  or stored setting of a home belongs in `utils/registry_move.py` or `config_flow_handler/source_change.py`.
- What the coordinator and the interval pool stored is dropped, not converted.
