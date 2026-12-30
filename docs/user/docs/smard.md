---
sidebar_label: "⚡ Service: SMARD"
---

# SMARD

A service of [exchange prices](exchange-prices.md) without an account. SMARD is the market data portal of the German Federal Network Agency. The setup preselects it for the price zones it has.

:::info Not affiliated with SMARD or Energy-Charts
The prices come from [SMARD](https://www.smard.de) of the German Federal Network Agency (Bundesnetzagentur), under the license [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Where SMARD does not deliver, they can come from [Energy-Charts](https://www.energy-charts.info) of the Fraunhofer Institute for Solar Energy Systems ISE. Neither of them supports or endorses this integration.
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

**SMARD** is asked first. It serves a file for each week, which the integration keeps until a price that should be there is missing from it, so a price zone costs about two requests for that file on a normal day. Tomorrow's prices are expected from 13:00 Central European Time; when SMARD itself publishes them is not documented. Each installation waits up to ten minutes more, so that not all of them ask at once; the first request after a restart does not wait. On 29 December 2026, two files that already held the next day had been written at 11:50 (Switzerland) and 13:25 (Germany) Central European Time, one observation that says little about other days. A request that fails is repeated after ten minutes, then less often, at least once an hour.

**Energy-Charts** is a reserve. It is only asked for what SMARD failed for or has a gap in, and for tomorrow from 14:00 Central European Time. After a failure it is left alone for a day; while SMARD fails or today lacks prices, for an hour. Its API was [reported unavailable](https://github.com/evcc-io/evcc/discussions/34886) in October 2026 and did not answer on 29 December 2026. The attribution names it only when it delivered prices that are shown, and the diagnostics say for every day which of the two it was.

## What was tried

The prices of this service ran on a development instance, delivered by SMARD. Energy-Charts itself did not answer at that time.
