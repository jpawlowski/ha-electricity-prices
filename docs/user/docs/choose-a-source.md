---
sidebar_label: 🧭 Choose a Price Source
---

# Choose a price source

The price source is where the prices come from. The setup offers three: **Tibber** if Tibber is your supplier, **Octopus Energy Germany** if Octopus is your supplier in Germany, and **Exchange prices** for any other contract that follows the exchange.

## The sources at a glance

| | [Tibber](installation.md#after-installation) | [Octopus Energy Germany](octopus-germany.md) | [Exchange prices](exchange-prices.md) |
|---|---|---|---|
| **For** | Tibber customers | Octopus customers in Germany | Contracts that follow the exchange |
| **Where** | Where you are a Tibber customer | Germany | Nearly all of Europe |
| **Account or token** | Tibber access token | Octopus login | Depends on the [service](exchange-prices.md#the-services): none for SMARD and Nord Pool, a free token for ENTSO-E |
| **Price** | Whole price in Germany and the Netherlands; elsewhere parts may be missing | Whole price | Exchange price, you add your fees |
| **Past days** | Yes | Not with a dynamic tariff | Yes |
| **Keep in mind** | | Time-of-use and dynamic tariffs not tried with a real account yet | Several services can stand in for one another |

## Which one to take

- **You are a customer of Tibber or of Octopus Energy in Germany:** take your supplier's source. It knows your contract. In some countries, add the parts it leaves out under [Price Components](price-components.md). Their prices are a different kind, so exchange prices do not stand in for them.
- **Your price follows the exchange with another supplier:** take [exchange prices](exchange-prices.md).
- **Your price is fixed or depends on the time of day, with another supplier:** no source knows it. See [below](#a-fixed-price-or-one-by-time-of-day).
- **Your country is in no service:** there is nothing to set up. The services cover the countries in the tables of [SMARD](smard.md#supported-price-zones), [ENTSO-E](entsoe.md#supported-price-zones) and [Nord Pool](nord-pool.md#supported-price-zones).

## Which services of exchange prices

- **[SMARD](smard.md)** if it has your zone, because it needs no account.
- **[ENTSO-E](entsoe.md)** if SMARD does not have your zone. In Norway, Sweden and Italy, SMARD has only some of the zones (NO2, SE4 and IT-North). For the others, such as NO1 or SE3, the setup preselects ENTSO-E. ENTSO-E is also a good second service.
- **[Nord Pool](nord-pool.md)** only if you want no account and SMARD does not have your country (Bulgaria, Estonia, Finland, Latvia, Lithuania, Romania). **The terms of its website do not permit automatic extraction.** Access may be blocked at any time, you use it at your own risk, and the setup asks you to confirm that. The setup never preselects it while another service has your zone; with a free token, [ENTSO-E](entsoe.md) is the permitted way.

## A fixed price or one by time of day

No source knows such a price at another supplier. Take [exchange prices](exchange-prices.md) and enter your own price under [Price Components](price-components.md) as **Fixed price instead of the exchange price**, with one entry per time window if it changes during the day, such as a high and a low tariff.

What it is good for also depends on what you feed into the grid, for example from solar panels:

| Your price | Payment for feeding in | What you get |
|---|---|---|
| Fixed or by time of day | Follows the exchange | Something to plan: when to use, store or feed in. Turn on the [feed-in price](feed-in-price.md) |
| By time of day | Fixed, none, or you don't feed in | Best and peak price periods follow your time windows. Enter a fixed payment as [feed-in price](feed-in-price.md) |
| The same all day | Fixed, none, or you don't feed in | Planning saves you no money |
| The same all day, and you want to use electricity when there is plenty of it | Any | The exchange price shows when that is. **Do not enter your fixed price** |

With a fixed price, a low price at the exchange still shows that there is much electricity. To plan around that, take exchange prices and leave your fixed price out; the prices shown are then not what you pay. [Use electricity when there is plenty of it](fixed-tariff.md) shows how. In Germany and Austria, [wind and sun](wind-and-sun.md) shows it without a second source.

If you feed in and get nothing for it, as many do with a balcony power plant, the [feed-in price](feed-in-price.md) can stay turned off. Using or storing the energy yourself saves the full price.

You can set up more than one source at the same time, for example to compare.
