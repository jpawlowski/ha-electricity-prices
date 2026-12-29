---
id: 20261229-setup-without-advisor
status: accepted
rule: .agents/instructions/electricity.config_flow.instructions.md
---

# Ask for the zone before the services, and drop the help with choosing

## Context

The first menu offered **Help me choose**, four or five questions that ended in one of eighteen pages of advice. Since
exchange prices are one source, the choice is only between a household's supplier and the exchange. No earlier record
covers that advisor.

## Decision

The first menu has the three sources, each with one sentence saying whom it is for. For exchange prices, the setup asks
for the price zone first and then offers only the services that have it. Preselected is one without an account whose
terms allow the use, else one that needs an account; one whose terms forbid it only where nothing else has the zone.

## Considered options

**Keep the advisor beside the menu.** It needed a text for every combination of reason and service in five languages, and
a profile of every source that nothing else read.

**Services first, then the zones they have.** Users know their zone; which service has it is what they cannot know.

## Consequences

- A new service states its `zones` and `terms_forbid_use`; there is nothing else to describe it for the setup.
- What the advisor said about a fixed price is on the page about choosing a source.
