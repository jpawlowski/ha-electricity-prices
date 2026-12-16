# Getting Started with Electricity Prices & Planning

This guide will help you install and set up the Electricity Prices & Planning custom integration for Home Assistant.

## Prerequisites

- Home Assistant 2026.12.0 or newer
- A Tibber account with a contract, and an access token from [Tibber's developer page](https://developer.tibber.com/settings/access-token)

## Installation

### Via the Marketplace (recommended)

1. Go to **Settings** → **Marketplace**
2. Add this repository as a custom repository: `https://github.com/jpawlowski/ha-electricity-prices`, category "Integration". The Marketplace asks you to connect a GitHub account for repositories outside its catalog.
3. Open "Electricity Prices & Planning" and click "Download"

A restart is not needed for the first installation; updates and removal ask for one.

An installation made through HACS earlier carries over to the Marketplace on its own.

### Manual Installation

1. Download `electricity_prices.zip` from the [latest release](https://github.com/jpawlowski/ha-electricity-prices/releases)
2. Unpack it into a new folder `custom_components/electricity_prices/` in your Home Assistant configuration directory; its files are at the root of the archive
3. Restart Home Assistant

## Initial Setup

After installation, add the integration:

1. Go to **Settings** → **Devices & Services**
2. Click **+ Add Integration**
3. Search for "Electricity Prices & Planning"
4. Enter your access token
5. Choose the homes to set up

Every home becomes a device with these sensors:

- **Current electricity price**
- **Current electricity price (energy dashboard)**, always in the base currency unit
- **Next electricity price**
- **Previous electricity price** (disabled by default)

## Related Documentation

- [Configuration Reference](./CONFIGURATION.md)
- [Examples](./EXAMPLES.md)
