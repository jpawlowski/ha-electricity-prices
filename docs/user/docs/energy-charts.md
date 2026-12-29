---
sidebar_label: "⚡ Service: Energy-Charts"
---

# Energy-Charts

A service of [exchange prices](exchange-prices.md) without an account. The setup preselects it for the price zones it has.

:::info Not affiliated with Energy-Charts or SMARD
The prices come from [Energy-Charts](https://www.energy-charts.info) of the Fraunhofer Institute for Solar Energy Systems ISE and from [SMARD](https://www.smard.de) of the German Federal Network Agency (Bundesnetzagentur), under the license [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Neither of them supports or endorses this integration.
:::

## Supported price zones

| Zone | Country | Prices in |
|------|---------|-----------|
| `DE-LU` | Germany and Luxembourg | EUR |
| `AT` | Austria | EUR |
| `BE` | Belgium | EUR |
| `CH` | Switzerland | CHF |
| `CZ` | Czechia | CZK |
| `DK1`, `DK2` | Denmark, west and east | DKK |
| `FR` | France | EUR |
| `HU` | Hungary | HUF |
| `IT-North` | Italy, north | EUR |
| `NL` | Netherlands | EUR |
| `NO2` | Norway, south | NOK |
| `PL` | Poland | PLN |
| `SE4` | Sweden, south | SEK |
| `SI` | Slovenia | EUR |

Other zones are missing because their prices may not be passed on. For those, use [ENTSO-E](entsoe.md). [Nord Pool](nord-pool.md) has some of them too, at your own risk.

## How it delivers

**Energy-Charts** is asked first. When it does not answer, the same prices come from **SMARD** for the next hour. Where its answer has gaps, SMARD fills them.

## What was tried

The prices of this service ran on a development instance, delivered by SMARD. Energy-Charts itself did not answer at that time.
