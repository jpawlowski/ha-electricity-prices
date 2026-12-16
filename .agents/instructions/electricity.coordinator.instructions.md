---
name: "Price channels"
description: "How connections, price channels and their clocks are arranged in this integration"
applyTo: "custom_components/electricity_prices/api/**/*.py, custom_components/electricity_prices/coordinator/**/*.py, custom_components/electricity_prices/config_flow_handler/**/*.py, custom_components/electricity_prices/entity/**/*.py, custom_components/electricity_prices/sensor/**/*.py"
paths:
  - "custom_components/electricity_prices/api/**/*.py"
  - "custom_components/electricity_prices/coordinator/**/*.py"
  - "custom_components/electricity_prices/config_flow_handler/**/*.py"
  - "custom_components/electricity_prices/entity/**/*.py"
  - "custom_components/electricity_prices/sensor/**/*.py"
---

# Price Channel Instructions

- A config entry is a connection and holds credentials only. What belongs to one home or bidding zone goes into its
  subentry, which has its own coordinator, device and entities.
- Build unique IDs from the entry's unique ID, the subentry's unique ID and the entity key, never from a title or an
  entry ID.
- Subentries cannot be nested. One that depends on another stores a reference to it and is removed together with it.
- Read the time of a channel from `coordinator.time`, never from `dt_util`, and pass it as `time` to the computation in
  `logic/`. It stands still within a pass. The real clock is only for what concerns the price source: the wait between
  requests and the state of a contract.
- A shifted date that does not exist makes the channel unavailable. Never show a nearby date instead.
- Compute and store prices in the currency's base unit. Only an entity converts, through `utils/currency.py`.

Source: docs/development/decisions/20261216-account-entry-home-subentry.md
