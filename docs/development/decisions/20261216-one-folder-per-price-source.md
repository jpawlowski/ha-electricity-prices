---
id: 20261216-one-folder-per-price-source
status: accepted
rule: .agents/instructions/electricity.coordinator.instructions.md
---

# Every price source is one folder behind a shared interface

## Context

The code came from an integration that knew only Tibber: its answers were passed around as they arrived, so the
coordinator, the interval pool, the config flow and the device all read Tibber's field names. Further price sources are
planned, and adding one should mean copying a folder and adapting it.

## Decision

A source is one folder in `api/` with one class derived from `ElectricityPricesProvider`, registered in `PROVIDERS`. It
translates its answers into neutral types (account, home, contract, interval) and declares its credentials and the home
details it knows. The config flow builds the setup and reauth steps from that declaration.

The interface lives below the interval pool: the pool, caching, splitting hours into quarter hours and everything after
it are shared. Rejected: an integration per source, which would duplicate the planning part, and a config flow module
per source, which would repeat the same form.

The texts of the setup steps stay in `translations/`, because Home Assistant reads them only there.

## Consequences

No code outside a source's folder may name it or read its raw answers; the raw answer is kept only for the action that
returns it. The config entry stores `provider`, and unique IDs start with it. How to add a source:
[`PROVIDERS.md`](../PROVIDERS.md).
