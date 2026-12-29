---
id: 20261216-account-entry-home-subentry
status: accepted
supersedes: 20261206-no-reconfigure-flow
rule:
  - .agents/instructions/electricity.coordinator.instructions.md
  - .agents/instructions/electricity.config_flow.instructions.md
  - .agents/instructions/electricity.entities.instructions.md
---

# Make an account the config entry and each home a subentry

## Context

A Tibber account can have several homes, each with its own contract, prices and settings. Other price sources have no
account at all, but several price areas. Unique IDs and the shape of the config entry depend on how these are arranged,
so changing it after a release needs a migration.

## Decision

A config entry is an account at one price source and holds its credentials. Each home is a subentry with its own
settings, coordinator, device and entities. A time-travel view is a subentry of its own type that names its home and
has no settings of its own: it reads those of the home.

- **Unique IDs are built from source, account, home and key**, never from the entry ID, so removing an account and
  connecting it again finds the same entities. Those of a view add its subentry ID, because its offset can change.
- **A home's settings are its reconfigure step**, a menu that saves every page. Subentries have no options flow; that of
  the entry keeps only what applies to the whole integration.
- **Reconfigure on the entry replaces the credentials**, with the same check as reauth: they must belong to the same
  account. This was rejected while an entry was a home and its ID part of what could have been changed.

## Considered options

**One entry per home.** Simple and fully separated, but every entry stores the same token, and each one has to be
reauthenticated when it expires.

**Settings of all homes in the entry's options.** Keeps the options flow, but it has to ask for the home every time, and
a removed home leaves its settings behind.

## Consequences

- A new home has to be added by the user, and a single home cannot be disabled, only removed.
- Home Assistant does not know that a view depends on a home. Setup removes the views and the stored data of a home that
  is gone; repair issues are linked to the subentry and go with it.
- Home Assistant changes a subentry in place, so what a reload depends on has to be compared with a copy.
