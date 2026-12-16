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
- Ask `coordinator.now()` for the time of a channel, never `dt_util.utcnow()` or `dt_util.now()`. The real clock is only
  for the wait between requests.

Source: docs/development/decisions/20261216-account-entry-home-subentry.md
