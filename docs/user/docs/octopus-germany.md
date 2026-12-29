---
sidebar_label: 🐙 Octopus Energy Germany
---

# Octopus Energy Germany

If you have an electricity contract with Octopus Energy in Germany, the integration reads the price of your tariff from your account. All taxes and fees are included, so there is nothing to enter by hand.

:::warning New, and only partly tested with a real account
This source was built from the public description of the Octopus API. For a **fixed tariff**, the sign-in, the setup and the price were confirmed with a real contract. **Time-of-use and dynamic tariffs** were not. Compare the prices with your contract, and [report](https://github.com/jpawlowski/ha-electricity-prices/issues) what does not match.
:::

:::info Not affiliated with Octopus Energy
This integration is not an official product of Octopus Energy and is not endorsed by it.
:::

## Supported tariffs

| Tariff | Prices |
|--------|--------|
| **Fixed price** | The same price all day. Best and peak price periods have little to work with. |
| **Time of use**, such as Octopus Go or Heat | The price of each time window |
| **Dynamic** | A price for every quarter hour of today, and of tomorrow once Octopus has it |

Gas and the monthly base fee are not covered. For feeding in, enter your payment as a [feed-in price](feed-in-price.md).

## Fewer entities with one price

With a fixed tariff and no grid fee by time of day, the price is the same all day. A home added then starts with most entities disabled, because they would only ever show that one price: averages, lowest and highest prices, price levels, trends, price phases and best and peak price periods. Enabled stay **Current Electricity Price** (`current_interval_price`), the one for the Energy dashboard, **⌀ Price Tomorrow** (`average_price_tomorrow`), which shows a new price before it starts, and what tells about the source, your contract and your home.

The rest is enabled once your price can vary, for example after a switch to Octopus Go, except what you disabled yourself. You can enable any of them under **Settings > Devices & services > Entities**.

A home you set up before keeps its entities as they are. Removing it and adding it again brings them back unchanged for 30 days, as Home Assistant remembers removed entities that long, so disable what you do not need by hand.

## Setup

1. Go to **Settings → Devices & Services** and select **+ Add Integration**
2. Search for **Electricity Prices & Planning**
3. Select **Octopus Energy Germany** as the source of the prices
4. Enter the email address and password of the Octopus app or website
5. Select your homes

Each electricity meter point (Marktlokation) is a home of its own. If you have two at the same address, for example one for a heat pump, the end of the meter point number tells them apart.

### Your login

Home Assistant stores your password, because Octopus asks for it again regularly. It is hidden in diagnostics. To change it, open the **⋮** menu of the account and select **Reconfigure**.

Octopus has marked the login with email and password as outdated and may turn it off. Another way that customers can use is not known yet. If it stops working, this source stops with it until there is an update.

## Grid fees by time of day

If you have **module 3 of § 14a EnWG**, Octopus knows the times and amounts of your grid operator. The integration adds the difference to the standard grid fee, with VAT:

```text
price of the tariff + (grid fee now − standard grid fee) × (1 + VAT)
```

This only happens if Octopus reports module 3 for your account. It then applies to every meter point of the account at the same grid operator, also to one that has no such grid fee.

Octopus does not say in which quarters of the year the windows apply. If your grid operator only uses them in some quarters, the prices in the others are wrong.

## Price levels

Octopus states no price level, so the integration works it out from the average of the 72 hours before, [the same way as for exchange prices](exchange-prices.md#price-levels). It needs about three days of prices of your contract, so a contract that has just started has no levels at first. With a fixed price, the level is NORMAL, unless grid fees by time of day change what you pay or the price itself has changed in the last three days.

## Limitations

- **Dynamic tariff:** Octopus has no prices of past days. The integration collects them from the day you set it up. For about three days there are no price levels, and best and peak price periods can be missing or less exact. For the same reason, a [time-travel view](time-travel.md) has no prices with this tariff.
- Account balance, meter readings and gas are not read.
- Smart charging of Intelligent Octopus is not known to the integration. If Octopus charges your car outside of the cheap window, the price shown is still that of the window.

## Coming from octopus_germany

If you use the `octopus_germany` integration today, see [how the two compare](coming-from-octopus-germany.md).
