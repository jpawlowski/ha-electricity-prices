---
id: 20261229-take-over-tibber-prices
status: accepted
rule: .agents/instructions/electricity.config_flow.instructions.md
---

# Take over a setup of tibber_prices by moving its registry entries during the setup of the account

## Context

`tibber_prices` has a config entry for each home, with unique IDs built from the ID of that entry. Here the account is
the entry and a home is a subentry. Entities keep their ID, history and everything the user set only if their registry
entries move to this integration. Home Assistant saves config entries and registries at different times, and it clears
away devices that belong to no entry.

## Decision

The move is a step in the setup of the account's entry, after the first prices and before the platforms, driven by a note
in the entry's data. Everything up to the disabling of the old entries happens in one turn of the event loop, and a
failure gives it back. The note, with the ID and the unique ID of each old entry, stays until a start that finds
everything in its place; every start before that moves what is still with an old entry, even a deleted one. The subentry
of a home gets the ID of its old entry, which tells for good which homes were taken over. Actions, cards and blueprints of
the old domain have no aliases here: the user gets a list of the places that name them.

## Considered options

- **Moving inside of the config flow.** The flow ends with the dialog, so a restart in between would leave nobody to
  finish.
- **Removing the note as soon as the move is done.** After a crash the registries may be older than the config entries,
  and the setup would create every entity a second time.
- **Aliases for the old actions and cards.** Automations would go on without a change, but the old integration may be
  installed beside this one and register the same names.

## Consequences

- The old entry must not be deleted before the next start; the notice that offers it appears only then.
- Whatever 1.1.0 stored per home and this integration renames needs a translation in `utils/takeover/`.
