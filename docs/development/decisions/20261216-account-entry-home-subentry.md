---
id: 20261216-account-entry-home-subentry
status: accepted
rule: .agents/instructions/electricity.coordinator.instructions.md
---

# Make a connection the config entry and each home a subentry

## Context

A Tibber account can have several homes, each with its own contract, prices and settings. Other price sources have no
account at all, but several bidding zones. Views of the same home at another point in time are planned as well. Unique
IDs and the shape of the config entry depend on how these are arranged, so changing it after a release needs a migration.

## Decision

A config entry is a connection to one price source and holds its credentials. Each price channel of it, such as a home,
is a subentry with its own coordinator, device and entities. Unique IDs are built from the account, the channel and the
entity key. A view of a home at another time becomes a subentry of its own type that refers to the home.

This follows Home Assistant's own description of subentries: the entry holds the account, and each repeatable part that
users add and remove on its own is a subentry.

## Considered options

**One entry per home.** Simple and fully separated, but every entry stores the same token, and each one has to be
reauthenticated when it expires.

**One entry per account that creates all homes.** Nothing to choose, and new homes appear by themselves, but settings
per home have no natural place.

## Consequences

- Subentries have no options flow. Settings of a home belong in the reconfigure step of its subentry.
- A new home has to be added by the user.
- Subentries cannot be nested. Home Assistant does not know that a view depends on a home, so the integration has to
  remove views whose home is gone.
- Every channel has its own clock, and nothing may read the real time for what it shows.
