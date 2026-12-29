<!-- ha-marketplace:exclude-start -->

# Electricity Prices & Planning

<div align="center">
  <img src="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/images/header.svg" alt="Electricity Prices & Planning" width="600">
</div>

<!-- ha-marketplace:exclude-end -->

<!-- blueprint-origin:start -->
<!-- Optional: move or delete this block. If you keep the seals, leave them unchanged; the sentence is yours.
     The release notes get them from .github/release-notes/footer.md. -->
<a href="https://github.com/jpawlowski/ha-integration-blueprint/blob/main/docs/blueprint/BUILT_ON.md#cared-for">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/jpawlowski/ha-integration-blueprint/main/docs/blueprint/assets/cared-for-dark.svg">
    <img src="https://raw.githubusercontent.com/jpawlowski/ha-integration-blueprint/main/docs/blueprint/assets/cared-for-light.svg" alt="Cared for by a person" width="120" height="120" align="right">
  </picture>
</a>
<a href="https://github.com/jpawlowski/ha-integration-blueprint/blob/main/docs/blueprint/BUILT_ON.md#built-to-last">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/jpawlowski/ha-integration-blueprint/main/docs/blueprint/assets/built-to-last-dark.svg">
    <img src="https://raw.githubusercontent.com/jpawlowski/ha-integration-blueprint/main/docs/blueprint/assets/built-to-last-light.svg" alt="Built to last, HA Blueprint" width="120" height="120" align="right">
  </picture>
</a>

AI tools help build this. Deciding what goes in and keeping it working still takes a person's time.

<!-- blueprint-origin:end -->

<!-- ha-marketplace:exclude-start -->

[![GitHub Release][releases-shield]][releases]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](LICENSE)

[![Project Maintenance][maintenance-shield]][user_profile]
[![Checks][checks-shield]][checks]

<a href="https://www.buymeacoffee.com/jpawlowski" target="_blank"><img src="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/images/bmc-button.svg" alt="Buy Me A Coffee" height="41" width="174"></a>

<!-- ha-marketplace:exclude-end -->

**Run the dishwasher, charge the car and heat water when electricity is cheap.** This integration for Home Assistant reads your quarter-hourly electricity prices and tells you which hours are cheap, which are expensive and what tomorrow brings. It works with **Tibber**, with **Octopus Energy in Germany**, and with other contracts that follow the electricity exchange.

📚 **[Documentation](https://jpawlowski.github.io/ha-electricity-prices/user/)** · [Choose a price source](https://jpawlowski.github.io/ha-electricity-prices/user/choose-a-source) · [Sensor reference](https://jpawlowski.github.io/ha-electricity-prices/user/sensor-reference) · [FAQ](https://jpawlowski.github.io/ha-electricity-prices/user/faq) · [Changelog](https://github.com/jpawlowski/ha-electricity-prices/releases)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/docs/user/static/img/dashboard-overview-dark.jpg">
  <img src="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/docs/user/static/img/dashboard-overview.jpg" width="800" alt="Dashboard with the price now as a gauge, today and tomorrow, the coming hours and parts of the day, and the price chart below">
</picture>

## What you get

- **The best and worst times of the day.** **Best Price Period** and **Peak Price Period** are sensors that turn on during the cheapest and the most expensive stretches. Switch the dishwasher on with one, lower the heating with the other.
- **The right window for a job.** Ask for "3 hours of charging before 07:00" or "a dishwasher run tonight" and an action returns the start time. It can plan several appliances without overlap.
- **Tomorrow, as soon as it is published.** Lowest, highest and average price, price levels and periods for tomorrow. An optional forecast reaches further, clearly marked as a forecast.
- **Is now a good time?** A price level from very cheap to very expensive, a rating against the last 24 hours, the average of the next 1 to 12 hours and the direction prices are going.
- **The price you really pay.** Add grid fee, taxes and your supplier's margin where your source leaves them out, also with cheaper grid fees at certain times of day, or for a contract that bills by the hour.
- **Solar and batteries.** Enter what you get for feeding in and see the best times to feed in. Plan the dear hours of a small balcony battery.

## Price sources

|                               | [Tibber](https://jpawlowski.github.io/ha-electricity-prices/user/tibber)                               | [Octopus Energy Germany](https://jpawlowski.github.io/ha-electricity-prices/user/octopus-germany) | [Exchange prices](https://jpawlowski.github.io/ha-electricity-prices/user/exchange-prices)                         |
| ----------------------------- | ------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| **For**                       | Tibber customers                                                                                       | Octopus customers in Germany                                                                      | Other contracts that follow the exchange                                                                           |
| **Countries**                 | Where you are a Tibber customer                                                                        | Germany                                                                                           | Most of Europe, [by service](https://jpawlowski.github.io/ha-electricity-prices/user/exchange-prices#the-services) |
| **You need**                  | An [access token](https://developer.tibber.com/settings/access-token)                                  | The login of the Octopus app                                                                      | Nothing, or a free token for ENTSO-E                                                                               |
| **Price**                     | Finished price in Germany and the Netherlands. Elsewhere you add what is missing, such as the grid fee | Finished price                                                                                    | Exchange price only. You add your fees and taxes                                                                   |
| **Past prices**               | Yes                                                                                                    | Yes, except with a dynamic tariff                                                                 | Yes                                                                                                                |
| **Tried with a real account** | Yes                                                                                                    | For a fixed tariff only, not for time-of-use and dynamic                                          | SMARD needs none, and its prices were tried. ENTSO-E and Nord Pool: not yet                                        |

Exchange prices come from one of three services, and one can stand in for another when it fails:

| Service                                                                                               | Price zones                                                      | You need     | Keep in mind                                                                                                            |
| ----------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- | ------------ | ----------------------------------------------------------------------------------------------------------------------- |
| [SMARD](https://jpawlowski.github.io/ha-electricity-prices/user/smard), with Energy-Charts in reserve | 15, among them Germany, Austria, Switzerland and the Netherlands | Nothing      | Preselected                                                                                                             |
| [ENTSO-E](https://jpawlowski.github.io/ha-electricity-prices/user/entsoe)                             | Nearly all of Europe                                             | A free token | Not tried with a real token yet                                                                                         |
| [Nord Pool](https://jpawlowski.github.io/ha-electricity-prices/user/nord-pool)                        | Most of its auction area                                         | Nothing      | Its website terms do not permit automatic extraction, so you use it at your own risk. Not tried against the service yet |

A **forecast** for the days after tomorrow is optional. It comes from [EpexPredictor](https://jpawlowski.github.io/ha-electricity-prices/user/price-forecast), for some price zones and not with Octopus.

### Tibber customers

You get Tibber's finished price and its own five price levels for every quarter hour, earlier prices on demand, and details of your home as sensors, such as your grid company. Each of your homes gets its own device. [More about Tibber](https://jpawlowski.github.io/ha-electricity-prices/user/tibber).

### Octopus Energy customers in Germany

You get the price of your own tariff (fixed, time of use such as Go or Heat, or dynamic), with all taxes and fees. With module 3 of § 14a EnWG, the cheaper and dearer grid fee times are included. Each electricity meter point is a home of its own. The integration does not show your account balance or control Intelligent Octopus. [More about Octopus](https://jpawlowski.github.io/ha-electricity-prices/user/octopus-germany), and a [comparison with the `octopus_germany` integration](https://jpawlowski.github.io/ha-electricity-prices/user/coming-from-octopus-germany).

### With a fixed tariff

You pay the same all day, so there is no money to save by waiting. You can still run things when there is plenty of electricity: take exchange prices and do not enter your fixed price. A low exchange price usually means much wind and sun compared with the demand in your price zone. [Use electricity when there is plenty of it](https://jpawlowski.github.io/ha-electricity-prices/user/fixed-tariff). In Germany and Austria, a sensor can also say [how much of the consumption wind and sun are expected to cover](https://jpawlowski.github.io/ha-electricity-prices/user/wind-and-sun).

<!-- ha-marketplace:exclude-start -->

## Install

You need Home Assistant 2026.12 or newer. Open this repository in the Marketplace and select **Download**. It loads without a restart.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jpawlowski&repository=ha-electricity-prices&category=integration)

To install by hand, download `electricity_prices.zip` from the [latest release](https://github.com/jpawlowski/ha-electricity-prices/releases/latest), unpack it into `custom_components/electricity_prices/` and restart Home Assistant.

<!-- ha-marketplace:exclude-end -->

## Set up

Add the integration under **Settings** > **Devices & services**, or with this button:

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=electricity_prices)

Pick your price source, and you end up with one device per home:

- **Tibber:** enter your access token and select your homes.
- **Octopus Energy Germany:** sign in with your email address and password, then select your meter points.
- **Exchange prices:** select your price zone and the services to ask. The setup ends by asking for your fees and taxes; you can also enter them later under **Price Components** in the settings of the home (the gear icon). Without them, the prices are too low.

The sensors have prices within a few minutes. Everything else has defaults; change them with the gear icon next to your home. [Installation guide](https://jpawlowski.github.io/ha-electricity-prices/user/installation) · [Configuration](https://jpawlowski.github.io/ha-electricity-prices/user/configuration)

## Dashboard cards

The cards come with the integration. Add them from the card picker and pick your home.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/docs/user/static/img/cards/now-dark.jpg">
  <img src="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/docs/user/static/img/cards/now.jpg" width="800" alt="Now card as a tile, as a gauge on today’s scale and as a clock of the coming twelve hours">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/docs/user/static/img/cards/forecast-dark.jpg">
  <img src="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/docs/user/static/img/cards/forecast.jpg" width="800" alt="Forecast card with the price now, the coming hours as bars, the parts of the day, and today and tomorrow">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/docs/user/static/img/cards/chart-dark.jpg">
  <img src="https://raw.githubusercontent.com/jpawlowski/ha-electricity-prices/main/docs/user/static/img/cards/chart.jpg" width="800" alt="Chart card: the price curve in the price level colors, with the price at the cursor above">
</picture>

There are a **Now**, a **Forecast**, a **Chart** and an **Energy** card (the chart with your Energy dashboard data) and a tile feature. The action `electricity_prices.get_dashboard_yaml` builds a whole dashboard view for your home. [Cards](https://jpawlowski.github.io/ha-electricity-prices/user/dashboard-cards) · [Dashboard examples](https://jpawlowski.github.io/ha-electricity-prices/user/dashboard-examples)

## Entities

A home has up to 166 entities: prices, statistics, levels and ratings, trends, volatility, periods with their countdowns, feed-in prices, and switches and numbers that tune the periods. 78 are enabled from the start; fewer appear if your source does not tell a detail, or if you do not turn on the feed-in price, the forecast or wind and sun. The [sensor reference](https://jpawlowski.github.io/ha-electricity-prices/user/sensor-reference) lists them in five languages.

## Actions

| Action (`electricity_prices.…`)                    | What it does                                                                   |
| -------------------------------------------------- | ------------------------------------------------------------------------------ |
| `find_cheapest_block`, `find_most_expensive_block` | The cheapest or most expensive stretch of a given length                       |
| `find_cheapest_hours`, `find_most_expensive_hours` | The same, but the hours may be split                                           |
| `find_cheapest_schedule`                           | Several appliances without overlap                                             |
| `plan_charging`                                    | Charging schedule for a battery or car from its state of charge (experimental) |
| `plan_battery`                                     | Dear hours and one charging block for a small battery (experimental)           |
| `get_price`, `get_chartdata`                       | Prices for any time range, also for charts                                     |
| `get_apexcharts_yaml`, `get_dashboard_yaml`        | Ready-made card and dashboard YAML                                             |
| `refresh_user_data`                                | Read your homes and contracts from the price source again                      |

[Actions](https://jpawlowski.github.io/ha-electricity-prices/user/actions)

## Automations and blueprints

```yaml
automation:
  - alias: "Start the dishwasher when electricity is cheap"
    triggers:
      - trigger: state
        entity_id: binary_sensor.my_home_best_price_period # "my_home" is your home
        to: "on"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.dishwasher
```

Blueprints do more of the work. Four for dishwasher, washing machine and dryer (Home Connect or a smart plug) you select in the settings of the integration. Others are imported by link: EV charging, water heater, heat pump, home battery, balcony battery and a laundry day. [Automation examples](https://jpawlowski.github.io/ha-electricity-prices/user/automation-examples)

## Also useful

- **Several homes**, also several in one price zone with their own fees.
- **[Time-travel views](https://jpawlowski.github.io/ha-electricity-prices/user/time-travel)** show a home as it was days or a year ago, to rehearse an automation.
- **Changing supplier:** [move a home to another source](https://jpawlowski.github.io/ha-electricity-prices/user/configuration#changing-the-price-source-of-a-home) and keep its entities, settings and history.

## Limits and help

The integration reads prices, not your consumption, and it is not an energy management system. See [Known limitations](https://jpawlowski.github.io/ha-electricity-prices/user/known-limitations).

If Home Assistant asks you to sign in again, enter a new token or password; your homes and settings stay. For a bug report, attach the diagnostics file (**⋮** > **Download diagnostics**; secrets are removed). [Troubleshooting](https://jpawlowski.github.io/ha-electricity-prices/user/troubleshooting) · [FAQ](https://jpawlowski.github.io/ha-electricity-prices/user/faq) · [Report an issue](https://github.com/jpawlowski/ha-electricity-prices/issues/new)

<!-- ha-marketplace:exclude-start -->

## Contributing

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to set up a development environment (GitHub Codespaces, a dev container, or without one). See also the [architecture guide](docs/development/ARCHITECTURE.md).

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/jpawlowski/ha-electricity-prices?quickstart=1)

<!-- ha-marketplace:exclude-end -->

## Not affiliated

This is an independent community integration. It is not a product of any supplier or service it uses, and none of them endorses it, including Tibber, Octopus Energy, Bundesnetzagentur (SMARD), Fraunhofer ISE (Energy-Charts), ENTSO-E, Nord Pool and EpexPredictor.

Data credits: [Bundesnetzagentur | SMARD.de](https://www.smard.de) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), in reserve [Energy-Charts.info](https://www.energy-charts.info) · [ENTSO-E Transparency Platform](https://transparency.entsoe.eu) · wind and sun forecasts of Bundesnetzagentur | SMARD.de · exchange rates of the [European Central Bank](https://www.ecb.europa.eu) · forecast by [EpexPredictor](https://github.com/b3nn0/EpexPredictor) (BSD 3-Clause), with data from Energy-Charts.info, ENTSO-E and [Open-Meteo.com](https://open-meteo.com).

## AI-assisted development

> [!NOTE]
> **Transparency notice:** This integration is developed with AI coding agents (GitHub Copilot, Claude, and others). AI assistance by itself neither guarantees nor rules out software quality. See [`AI_POLICY.md`](AI_POLICY.md).
>
> - **AI assistance:** predominant
> - **Human review:** partial
> - **Automated tests:** linting (Ruff), type checking (Pyright), hassfest and a pytest suite in CI
> - **Real-device or service testing:** runs daily in the maintainer's own Home Assistant with a real Tibber account; an Octopus fixed tariff was confirmed with a real contract
> - **Maturity and known limitations:** young, so breaking changes can happen; `plan_charging` and `plan_battery` are experimental; see [Known limitations](https://jpawlowski.github.io/ha-electricity-prices/user/known-limitations)
>
> If something behaves unexpectedly, please [open an issue](https://github.com/jpawlowski/ha-electricity-prices/issues/new).

## License

MIT, see [LICENSE](LICENSE).

<!-- ha-marketplace:exclude-start -->

**Made with ❤️ by [@jpawlowski][user_profile]**

<!-- ha-marketplace:exclude-end -->

[checks]: https://github.com/jpawlowski/ha-electricity-prices/actions/workflows/lint.yml
[checks-shield]: https://img.shields.io/github/actions/workflow/status/jpawlowski/ha-electricity-prices/lint.yml?branch=main&label=checks&style=for-the-badge
[releases]: https://github.com/jpawlowski/ha-electricity-prices/releases
[releases-shield]: https://img.shields.io/github/release/jpawlowski/ha-electricity-prices.svg?style=for-the-badge
[commits-shield]: https://img.shields.io/github/commit-activity/y/jpawlowski/ha-electricity-prices.svg?style=for-the-badge
[commits]: https://github.com/jpawlowski/ha-electricity-prices/commits/main
[license-shield]: https://img.shields.io/github/license/jpawlowski/ha-electricity-prices.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-%40jpawlowski-blue.svg?style=for-the-badge
[user_profile]: https://github.com/jpawlowski
