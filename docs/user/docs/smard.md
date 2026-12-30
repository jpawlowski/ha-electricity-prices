---
sidebar_label: "⚡ Service: SMARD"
---

# SMARD

A service of [exchange prices](exchange-prices.md) without an account. SMARD is the market data portal of the German Federal Network Agency. The setup preselects it for the price zones it has.

:::info Not affiliated with SMARD
The prices come from [SMARD](https://www.smard.de) of the German Federal Network Agency (Bundesnetzagentur), under the license [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). It does not support or endorse this integration.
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

SMARD serves a file for each week, which the integration keeps until a price that should be there is missing from it, so a price zone costs about two requests for that file on a normal day. Tomorrow's prices are expected from 13:00 Central European Time; when SMARD itself publishes them is not documented. Each installation waits up to ten minutes more, so that not all of them ask at once; the first request after a restart does not wait. On 29 December 2026, two files that already held the next day had been written at 11:50 (Switzerland) and 13:25 (Germany) Central European Time, one observation that says little about other days. A request that fails is repeated after ten minutes, then less often, at least once an hour.

Where SMARD fails or lacks prices and SMARD is your only service, the integration keeps what it has and asks again. A [second service](exchange-prices.md#when-a-second-service-is-worth-it), such as [ENTSO-E](entsoe.md), delivers what SMARD lacks: [how standing in works](exchange-prices.md#how-standing-in-works).

## What was tried

The prices of this service ran on a development instance.
