---
id: 20261230-replace-home-by-moving-beside-it
status: accepted
rule: .agents/instructions/electricity.config_flow.instructions.md
---

# Replace a set-up home by moving beside it

## Context

A user usually sets up the home when adding a new source, so the home that shall move finds its target taken. The unique
ID of the home at the target is in use until that duplicate is gone, but removing it first would leave no home at the new
source if the move failed, and the config entries and the registries are saved at different times.

## Decision

A home that is set up at the target can be chosen, and the one that moves replaces it after the user confirmed what is
lost. The moving home gets a key of its own at the target (`new_home_key()`), so both exist side by side; the duplicate
is removed only once the new source has set up the moved home. The subentry of the moved home says `replacing` until
then, and `replaced` afterwards, which the next start reads: an unconfirmed move goes back, and what a confirmed one left
in the registries is removed.

## Consequences

- The moved home keeps the longer key for good, so nothing may assume that the key of a home of an account is its ID.
- A restart while the new source is being set up undoes the change, and the user repeats it.
