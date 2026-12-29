---
comments: false
---

# User Documentation

Welcome to **Electricity Prices & Planning**, an integration for Home Assistant! It brings quarter-hourly electricity prices into Home Assistant, from Tibber, [Octopus Energy Germany](octopus-germany.md) or for any other contract that follows the [electricity exchange](exchange-prices.md), and helps you plan around them: price ratings, best and peak price periods, forecasts and trends, scheduling actions, blueprints and dashboard cards of its own.

:::info Not affiliated with Tibber
This is an independent, community-maintained integration. It is **not** an official Tibber product and is **not** affiliated with or endorsed by Tibber AS.
:::

## 📚 Documentation

-   **[Installation](installation.md)** - How to install from the Marketplace and configure the integration
-   **[Choose a price source](choose-a-source.md)** - Which source suits your supplier, contract and country
-   **[Exchange Prices](exchange-prices.md)** - Use it without Tibber, with your own price components
-   **[Configuration](configuration.md)** - Setting up your Tibber API token and price thresholds
-   **[Price Forecast](price-forecast.md)** - Predicted prices for the days after tomorrow, from EpexPredictor
-   **[Period Calculation](period-calculation.md)** - How Best/Peak Price periods are calculated and configured
-   **[Sensors](sensors-overview.md)** - Available sensors, their states, and attributes
-   **[Dynamic Icons](dynamic-icons.md)** - State-based automatic icon changes
-   **[Dynamic Icon Colors](icon-colors.md)** - Using icon_color attribute for color-coded dashboards
-   **[Actions](actions.md)** - Scheduling, chart, and data actions for automations and dashboards
-   **[Dashboard Cards](dashboard-cards.md)** - ✨ The integration's own cards: forecast, now and the price chart
-   **[Chart Examples](chart-examples.md)** - Example configurations for ApexCharts Card
-   **[Automation Examples](automation-examples.md)** - Ready-to-use automation recipes
-   **[Troubleshooting](troubleshooting.md)** - Common issues and solutions

## 🚀 Quick Start

1. **Install from the Marketplace** ([how](installation.md))
2. **Add Integration** in Home Assistant → Settings → Devices & Services
3. **Enter Tibber API Token** (get yours at [developer.tibber.com](https://developer.tibber.com/))
4. **Configure Price Thresholds** (optional, defaults work for most users)
5. **Start Using Sensors** in automations, dashboards, and scripts!

## ✨ Key Features

-   **Quarter-hourly precision** - 15-minute intervals for accurate price tracking
-   **Statistical analysis** - Trailing/leading 24h averages for context
-   **Price ratings** - LOW/NORMAL/HIGH classification based on your thresholds
-   **Best/Peak hour detection** - Automatic detection of cheapest/peak periods with configurable filters ([learn how](period-calculation.md))
-   **Dashboard cards of its own** - Forecast, now and a price chart read with a cursor, nothing to install ([see the cards](dashboard-cards.md))
-   **Chart metadata sensor** - Dynamic chart configuration for optimal visualization
-   **Flexible currency display** - Choose base currency (€, kr) or subunit (ct, øre) with smart defaults per currency

## 🔗 Useful Links

-   [GitHub Repository](https://github.com/jpawlowski/ha-electricity-prices)
-   [Issue Tracker](https://github.com/jpawlowski/ha-electricity-prices/issues)
-   [Release Notes](https://github.com/jpawlowski/ha-electricity-prices/releases)
-   [Home Assistant Community](https://community.home-assistant.io/)

## 🤝 Need Help?

-   Check the [Troubleshooting Guide](troubleshooting.md)
-   Search [existing issues](https://github.com/jpawlowski/ha-electricity-prices/issues)
-   Open a [new issue](https://github.com/jpawlowski/ha-electricity-prices/issues/new) if needed

---

**Note:** These guides are for end users. If you want to contribute to development, see the [Developer Documentation](https://github.com/jpawlowski/ha-electricity-prices/tree/main/docs/development).
