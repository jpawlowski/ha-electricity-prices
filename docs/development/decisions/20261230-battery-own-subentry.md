---
id: 20261230-battery-own-subentry
status: accepted
rule: .agents/instructions/electricity.config_flow.instructions.md
---

# A battery is a subentry of its own, with a device under its home

## Context

A battery has settings of its own and entities that automations act on. A home can have none, and the plan of a battery
rests on prices, consumption and sun of its home.

## Decision

A battery is a subentry of type `battery` of the account, naming its home the way a time-travel view does. Its device is
reached through the home's device. It moves with its home to another price source and is removed with it. A home has one
battery, because two plans would both cover the whole house. It offers three entities: a recommendation that carries the
plan as attributes, the next change and the expected saving. It switches nothing: automations do, so that no driver for
any inverter is needed. The planner is the integration's own (`logic/battery/`).

Which home the Energy dashboard of Home Assistant describes is a setting of the home, not of the battery, as other
planning asks the same without one.

## Consequences

- Home Assistant knows no tie between subentries: setup removes a battery whose home is gone.
- Whatever handles a home's views also has to handle its battery (`attached_to_home()`).

## Considered options

- **Settings of the home.** A home without a battery would carry its settings, and there would be no device of its own.
- **Controlling the battery.** Every inverter would need a driver.
