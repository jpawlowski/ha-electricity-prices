# Installation

## Marketplace Installation (Recommended)

Install the integration from the Marketplace built into Home Assistant. An earlier install through [HACS](https://hacs.xyz/) carries over on its own.

:::caution Not affiliated with Home Assistant
The Marketplace warns you that the Home Assistant project doesn't make or support community-made integrations. That applies here too: report problems in [our issue tracker](https://github.com/jpawlowski/ha-electricity-prices/issues), not to Home Assistant.
:::

### Prerequisites

- Home Assistant 2026.12.0 or newer
- For Tibber: a [Tibber API token](https://developer.tibber.com/settings/access-token). For [Octopus Energy Germany](octopus-germany.md): the login of the Octopus app. For another contract that follows the electricity exchange, you need [nothing but your fees](exchange-prices.md), or a free [ENTSO-E token](entsoe.md#get-a-token) where SMARD does not have your price zone. [Nord Pool](nord-pool.md) is another service without an account, at your own risk.

### Steps

[![Open your Home Assistant instance and open a repository inside the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jpawlowski&repository=ha-electricity-prices&category=integration)

1. Go to **Settings → Marketplace**
2. Search for **Electricity Prices & Planning**
3. Click **Download**
4. Continue with [Configuration](configuration.md): a first install loads right away, no restart needed

### Updating

New versions appear as an update under **Settings → Updates**, with their release notes. Read them first.

1. Open the update for **Electricity Prices & Planning**
2. Click **Install**
3. **Restart Home Assistant** (the Marketplace shows a repair with a restart button)

A new release can take a few hours to appear. Want to try a pre-release? Turn on the pre-release switch for the integration in the Marketplace.

## Manual Installation

If you prefer not to use the Marketplace:

1. Download `electricity_prices.zip` from the [latest release](https://github.com/jpawlowski/ha-electricity-prices/releases/latest) on GitHub
2. Create the folder `config/custom_components/electricity_prices/` in Home Assistant
3. Unpack the ZIP into that folder:

<details>
<summary>Show example: Folder Structure</summary>

   ```text
   config/
   └── custom_components/
       └── electricity_prices/
           ├── __init__.py
           ├── manifest.json
           ├── sensor/
           ├── binary_sensor/
           └── ...
   ```

</details>
4. **Restart Home Assistant**
5. Continue with [Configuration](configuration.md)

## After Installation

:::tip Coming from Tibber Prices & Planning?
Do not set up your home again. The setup can take it over with its settings, entities and history: [Moving from Tibber Prices](move-from-tibber-prices.md).
:::

Once installed and restarted, add the integration:

1. Go to **Settings → Devices & Services**
2. Click **+ Add Integration**
3. Search for **Electricity Prices & Planning**
4. Select **Tibber**, [Octopus Energy Germany](octopus-germany.md#setup) or [Exchange prices](exchange-prices.md#setup) (see [Choose a price source](choose-a-source.md))
5. With Tibber or Octopus, sign in, such as with your [Tibber API token](https://developer.tibber.com/settings/access-token), and select your homes
6. With exchange prices, select your price zone, then the services, and enter a token if a service asks for one
7. The integration will start fetching price data

See the [Configuration Guide](configuration.md) for detailed setup options.
