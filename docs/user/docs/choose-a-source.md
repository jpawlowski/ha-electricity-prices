---
sidebar_label: 🧭 Choose a Price Source
---

# Choose a price source

The price source is where the prices come from. In the setup, **Help me choose** asks four questions (your country, your supplier, how your price is set, and whether you would sign up at one more website; with a fixed price also what you are paid for feeding in) and recommends one. This page is the same answer in a table.

## The sources at a glance

| | [Tibber](installation.md#after-installation) | [Octopus Energy Germany](octopus-germany.md) | [Energy-Charts](energy-charts.md) | [ENTSO-E](entsoe.md) | [Nord Pool](nord-pool.md) |
|---|---|---|---|---|---|
| **For** | Tibber customers | Octopus customers in Germany | Contracts that follow the exchange | Contracts that follow the exchange | Contracts that follow the exchange, if nothing else fits |
| **Where** | Where you are a Tibber customer | Germany | [15 price zones](energy-charts.md#supported-price-zones) | Nearly all of Europe | [Most of its auction area](nord-pool.md#supported-price-zones) |
| **Account or token** | Tibber access token | Octopus login | None | Free token, up to three working days | None |
| **Price** | Whole price in Germany and the Netherlands; elsewhere parts may be missing | Whole price | Exchange price, you add your fees | Exchange price, you add your fees | Exchange price, you add your fees |
| **Past days** | Yes | Not with a dynamic tariff | Yes | Yes | Older days may be missing |
| **Keep in mind** | | New, tested with a real account for a fixed tariff only | | New, not tested with a real token | The terms of its website do not permit automatic extraction, access may be blocked. New, not tested against the service |

## Which one to take

- **You are a customer of Tibber or of Octopus Energy in Germany:** take your supplier's source. It knows your contract. In some countries, add the parts it leaves out under [Price Components](price-components.md).
- **Your price follows the exchange with another supplier:** take [Energy-Charts](energy-charts.md) if it has your zone, because it needs no account. Otherwise take [ENTSO-E](entsoe.md). In Norway, Sweden and Italy, Energy-Charts has only some of the zones. There, **Help me choose** recommends ENTSO-E if you accept an account, because it has all of them. If Energy-Charts has yours, take that.
- **Your price is fixed or depends on the time of day, with another supplier:** no source knows it. See [below](#a-fixed-price-or-one-by-time-of-day).
- **You want no account, no supplier's source fits, and Energy-Charts does not have your country** (Bulgaria, Estonia, Finland, Latvia, Lithuania, Romania): there is [Nord Pool](nord-pool.md). **The terms of its website do not permit automatic extraction.** Access may be blocked at any time, you use it at your own risk, and the setup asks you to confirm that. **Help me choose** recommends it only in this situation; with a free token, [ENTSO-E](entsoe.md) is the permitted way.
- **Your country is in no source:** there is nothing to set up. The sources of exchange prices cover the countries in the tables of [Energy-Charts](energy-charts.md#supported-price-zones) and [ENTSO-E](entsoe.md#supported-price-zones), and [Nord Pool](nord-pool.md#supported-price-zones).

## A fixed price or one by time of day

No source knows such a price at another supplier. Take exchange prices from [Energy-Charts](energy-charts.md) or [ENTSO-E](entsoe.md) and enter your own price under [Price Components](price-components.md) as **Fixed price instead of the exchange price**, with one entry per time window if it changes during the day, such as a high and a low tariff.

What it is good for also depends on what you feed into the grid, for example from solar panels:

| Your price | Payment for feeding in | What you get |
|---|---|---|
| Fixed or by time of day | Follows the exchange | Something to plan: when to use, store or feed in. Turn on the [feed-in price](feed-in-price.md) |
| By time of day | Fixed, none, or you don't feed in | Best and peak price periods follow your time windows. Enter a fixed payment as [feed-in price](feed-in-price.md) |
| The same all day | Fixed, none, or you don't feed in | Nothing to plan. The integration brings you little |

If you feed in and get nothing for it, as many do with a balcony power plant, the [feed-in price](feed-in-price.md) can stay turned off. Using or storing the energy yourself saves the full price.

You can set up more than one source at the same time, for example to compare.
