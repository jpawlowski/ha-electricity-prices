---
id: 20261230-integration-remembers-for-blueprints
status: accepted
---

# The integration remembers for the blueprints, which converge on what it remembers

## Context

An automation forgets everything between two runs. The blueprints kept it in text helpers the user had to create, or
decided from the last trigger alone, which leaves a device in a state nobody meant when a trigger is missed or a run is
cut off.

## Decision

The integration stores a few values per automation (`get_automation_memory`, `change_automation_memory`), known by the
automation's ID in the entity registry, apart from any config entry. A blueprint that switches a device works out what
is wanted in every run, compares it with what was told and confirmed, and sends what is missing. Times a blueprint waits
for are fields the integration wakes it for, and a run every quarter hour makes up for the rest. What may be harmful when
it goes on, such as a charge, counts as running until the device took something that ends it, also where nothing is
remembered.

## Consequences

- The shape of the two actions is an interface for automations of users, too.
- A blueprint still can do nothing while it is off or Home Assistant is stopped.

## Considered options

- **Text helpers.** The user creates them, their length limits what fits, and two runs overwrite each other.
- **No memory, decisions from triggers.** A lost trigger leaves the device in the wrong state for good.
