# Configuration

:::tip Entity ID tip
`<home_name>` is a placeholder for your Tibber home display name in Home Assistant. Entity IDs are derived from the displayed name (localized), so the exact slug may differ. **Can't find a sensor?** Use the **[Entity Reference (All Languages)](sensor-reference.md)** to search by name in your language.
:::

## Initial Setup

After [installing](installation.md) the integration:

1. Go to **Settings → Devices & Services**
2. Click **+ Add Integration**
3. Search for **Electricity Prices & Planning**
4. **Select where the prices come from**: Tibber, [Octopus Energy Germany](octopus-germany.md), or [Energy-Charts](energy-charts.md), [ENTSO-E](entsoe.md) or [Nord Pool](nord-pool.md) for any other contract that follows the electricity exchange. The next steps are those for Tibber.
5. **Enter your API token** from [developer.tibber.com](https://developer.tibber.com/settings/access-token)
6. **Select your homes** — those with a running or upcoming contract are already selected
7. Select **Add homes** — the integration starts fetching price data

Each home gets its own device with its own sensors. Data typically arrives within 1–2 minutes.

### Adding Another Home

You connect a Tibber account once. To add another home of the same account later:

1. Go to **Settings → Devices & Services → Electricity Prices**
2. Select **Add home**
3. Select the home and confirm

For a home that belongs to a different Tibber account, select **Add service** on the same page and enter that account's token.

### Replacing the API Token

Open the **⋮** menu of the account and select **Reconfigure**. The new token has to belong to the same Tibber account. If Tibber no longer accepts the old token, Home Assistant asks you for a new one by itself. Your homes, entities and settings stay as they are.

## Settings of a Home

Every home has its own settings. Open them at:

**Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home

The gear icon next to the account is for something else: there you select the [appliance blueprints](automation-examples.md), which apply to all homes.

A menu appears with all configuration sections. Pick any section, adjust settings, then return to the menu — there is no required order. All sections have sensible defaults and can be revisited independently at any time.

```mermaid
graph LR
    Menu["⚙️ Settings of the home"]
    Menu --> GS["⚙️ General Settings"]
    Menu --> DS["💱 Currency Display"]
    Menu --> PR["📊 Price Rating"]
    Menu --> PL["🏷️ Price Level"]
    Menu --> VO["💨 Price Volatility"]
    Menu --> BP["💚 Best Price Period"]
    Menu --> PP["🔴 Peak Price Period"]
    Menu --> PT["📈 Price Trend"]
    Menu --> CD["📊 Chart Data Export"]
    Menu --> RD["🔄 Reset to Defaults"]

    style Menu fill:#e6f7ff,stroke:#00b9e7,stroke-width:2px
    style BP fill:#e6fff5,stroke:#00c853,stroke-width:2px
    style PP fill:#fff0f0,stroke:#ff5252,stroke-width:2px
```

| Section | What you configure |
|---------|-------------------|
| [☀️ Feed-In Price](feed-in-price.md) | What you get for feeding into the grid, for example from solar panels |
| [🧾 Price Components](price-components.md) | What you pay that your price source does not include: grid fee, taxes, margin, VAT |
| [⚙️ General Settings](config-general.md) | Extended descriptions, average sensor display mode (Median / Mean) |
| [💱 Currency Display](config-currency.md) | Base currency vs. subunit display, price precision |
| [📊 Price Rating](config-price-rating.md) | LOW / HIGH thresholds, hysteresis, gap tolerance |
| [🏷️ Price Level](config-price-level.md) | Gap tolerance for the price levels |
| [💨 Price Volatility](config-volatility.md) | CV thresholds for Moderate / High / Very High volatility |
| [💚 Best Price Period](config-best-price.md) | Cheap window detection: flex, distance, relaxation, runtime overrides |
| [🔴 Peak Price Period](config-peak-price.md) | Expensive window detection: same settings, opposite direction |
| [📈 Price Trend](config-price-trend.md) | Rising / Falling thresholds for trend sensors |
| [📊 Chart Data Export](config-chart-export.md) | Legacy chart export sensor (new setups: use [Chart Actions](chart-actions.md)) |

Advanced: [🔁 Runtime Override Entities](config-runtime-overrides.md) — number and switch entities for automating configuration changes at runtime.
