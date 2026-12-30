---
id: 20261230-replace-home-by-moving-beside-it
status: accepted
supersedes: 20261229-move-home-between-sources
rule: .agents/instructions/electricity.config_flow.instructions.md
---

# Move a home between accounts by moving its registry entries, beside the one it replaces

## Context

A home is a subentry of the account at its price source, and its unique IDs start with source, account and home. Adding
it again at another account would lose the entity IDs, names, areas and history. A user usually sets up the home when
adding the new account, so the home that shall move often finds its target taken. The config entries and the registries
are saved at different times.

## Decision

The unique IDs keep naming the source. A change creates the subentries of the home and its views at the target, moves
their registry entries and devices there under the new unique IDs, and removes the old subentries only once the target
has set up the home.

A home that is set up at the target can be chosen, and is replaced after the user confirmed what is lost. The moving home
gets a key of its own there (`new_home_key()`), so both exist side by side until the moved one works.

A change a restart interrupted is finished at the next start, with one exception: a replacement the new source had not
confirmed goes back. The subentry of the moved home says `replacing` until then, and `replaced` afterwards.

## Considered options

**Unique IDs without the source**, built from an ID of our own per home. Nothing would be rewritten, but the home would
still move between entries, and connecting an account again would no longer find the same entities.

## Consequences

- Everything unique per home has to be derived from the registry, or move with it: a new kind of registry entry or
  stored setting of a home belongs in `utils/registry_move.py` or `config_flow_handler/source_change.py`.
- What the coordinator and the interval pool stored is dropped, not converted.
- The moved home keeps the longer key, so nothing may assume that the key of a home of an account is its ID.
