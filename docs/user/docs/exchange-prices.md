---
sidebar_label: 📈 Exchange Prices
---

# Exchange prices

Many electricity contracts follow the price at the electricity exchange: each quarter hour costs what the day-ahead auction decided, plus the fees of your supplier and your grid. If you have such a contract, you do not need an account with your supplier. Select **Exchange prices** as the price source, choose your price zone, then the services that deliver the prices, and enter your fees.

You get the same sensors, periods, actions and cards as with any other source.

## The services

All services publish the results of the same auction, so the price is the same whoever delivers it. Only the conversion into a currency outside the euro can differ a little, because Nord Pool converts itself.

| | [SMARD](smard.md) | [ENTSO-E](entsoe.md) | [Nord Pool](nord-pool.md) |
|---|---|---|---|
| **Zones** | [15 price zones](smard.md#supported-price-zones) | [Nearly all of Europe](entsoe.md#supported-price-zones) | [Most of its auction area](nord-pool.md#supported-price-zones) |
| **Account or token** | None | Free token, up to three working days | None |
| **Past days** | Yes | Yes | Older days may be missing |
| **Keep in mind** | Its files are not a documented API | Often slow to answer. New, tried with a real token for one zone | The terms of its website do not permit automatic extraction, access may be blocked. New, not tested against the service |

## Setup

1. Go to **Settings → Devices & Services** and select **+ Add Integration**
2. Search for **Electricity Prices & Planning**
3. Select **Exchange prices** as the source of the prices
4. Select your price zone. The list is sorted by name; where the country set in Home Assistant has a single zone, it is selected already
5. Choose the services: the list has those that have your zone. **First service** is asked first, the others stand in. Preselected is one that needs no account and whose terms allow the use, otherwise ENTSO-E
6. If you chose ENTSO-E, enter your [token](entsoe.md#get-a-token). If you chose Nord Pool, confirm that you [take the risk](nord-pool.md)
7. Say whether to enter your [fees and taxes](#price-components) now or later

To add another zone or another home later, select **Add home** on the page of the integration. If none of your services has the zone, the next step offers those that do; the one you choose is added behind the others. There is one entry for exchange prices.

To change the services, their order or the token later, select **Reconfigure** in the menu of the entry. Your homes, entities, history and settings stay as they are.

## When a second service is worth it

With one service, an outage of that service means no new prices until it works again; the integration keeps what it already has, including tomorrow's once they are there. A second service covers this. Add one if your automations depend on the prices every day. In the zones that [SMARD](smard.md) has, a free [ENTSO-E token](entsoe.md#get-a-token) gives you a second source that is permitted and does not need the first: it stands in when SMARD fails or lacks prices.

## How standing in works

For every request, the integration asks the first service that has your zone. It asks the next one only for days that

- the first one failed for,
- have gaps up to today, or
- lack tomorrow although the auction must have published it, which is from 14:00 Central European Time. Before that, a missing tomorrow is normal and no reason to ask anybody else.

Each answer takes a whole delivery day (midnight to midnight Central European Time) from one service, so that no currency conversion changes within a day. Only where part of a day was already stored and the rest arrives later can a day hold both; outside the euro, the two conversions may then differ a little. When no service has the whole day, the integration takes the most complete one and writes that into the log once. When a service failed and a day up to today has no price from anybody, the request counts as failed: an action reports `price_data_unavailable`, and you see it in the log. What did arrive is kept, so the sensors go on with it. The sensors only count it as an outage when today is missing, or tomorrow after 14:00 Central European Time.

Two more rules protect you and the services:

- **A whole day of exactly zero** for every quarter hour is taken for a fault of that service, and the next one is asked. For a day that must be published by now, it is believed if the others say the same or have nothing to say. For tomorrow before 14:00, every one of them has to say the same. While one of them does not answer, the day waits.
- **A service that fails is left alone** for a while: 10 minutes after an outage, an hour after a refusal or a rejected token, and as long as it asks for after a "too many requests". After a failure, it is not tried again within the same request. A service that only stands in is asked at most once an hour for a day up to today that it had nothing to add to.

**What it costs:** on a normal day, one request per service you actually need; SMARD serves files, so a price zone costs about two requests for them. While the first one has everything, the others are not asked at all. Homes and [time-travel views](time-travel.md) in one zone share the requests.

**A rejected ENTSO-E token** raises a repair notice whenever the integration does not ask you to sign in again: you renew the token with **Reconfigure**, and until then the other services are asked. The integration only asks you to sign in again when no other selected service has your zone.

**Which service delivered** today's prices is in the `price_service` attribute of the **Data Lifecycle Status** sensor, and for every day in the diagnostics. The attribution names the services you chose.

## Several homes in one zone

Everybody in a zone has the same price at the exchange, but not the same fees. The grid fee, above all, differs from place to place. So you can set up each home of its own, also when several are in the same zone.

**Example:** you have a house in Hamburg and a holiday house in the Allgäu, both in `DE-LU`. Select **Add home**, choose Germany and Luxembourg again and give the second one a name, such as "Holiday house". Each home has its own device and sensors, and its own price components: enter the grid fee of the house in Hamburg for the one, that of the holiday house for the other.

The prices of a zone are fetched once for all homes and views in it, so another home costs the services no further request.

## Price components

The exchange price comes without fees and taxes. So the setup ends with a question for each zone, as does adding a home later or moving a home here from a source with finished prices:

- **Enter fees and taxes now:** you enter what your supplier and your grid operator charge. [Taxes and levies](price-components.md#taxes-and-levies) that are the same for everybody count automatically. Have your last bill and the price list of your grid operator at hand.
- **Enter them later:** only the taxes and levies count so far. The settings of the home say at the top that the rest is missing, until you have entered it. If only some amounts are missing, such as the grid fee, it names those.
- **Use the bare exchange price**, or **the exchange price plus VAT:** for a [fixed tariff](fixed-tariff.md), where you only want the signal. Nothing reminds you.

You can change your answer later under [Price Components](price-components.md).

**Without your fees, all prices are too low**, and percentages and price levels swing far more than what you pay.

**Example for Germany in 2026:** 0.075 € for margin, tax and levies, 0.08 € grid fee and 19 % VAT turn an exchange price of 0.10 € into 0.3035 € per kWh. You enter all amounts in €, also where the sensors show cents.

## Price levels

The exchange states no price level, so the integration works it out: it compares what you pay with your average of the three days before, the way Tibber does it.

| Level | Price compared with the average |
|-------|--------------------------------|
| **VERY_CHEAP** | up to 60 % |
| **CHEAP** | up to 90 % |
| **NORMAL** | below 115 % |
| **EXPENSIVE** | below 140 % |
| **VERY_EXPENSIVE** | 140 % and more |

Where that average is close to zero, as in sunny weeks with bare exchange prices, the distance to it counts against a quarter of the spread of those three days instead (90th minus 10th percentile), so that tiny differences don't jump from **VERY_CHEAP** to **VERY_EXPENSIVE**.

The limits were compared with the levels Tibber states for a home in Sweden in December 2026. Of 1,536 quarter hours, 1,529 had the same level, and the prices of the other seven were within half a percentage point of a limit.

## Data updates

Tomorrow's prices are published around 13:00. The integration looks for them from then on every 15 minutes until it has them. Prices in another currency than euro are converted with the last [rate of the European Central Bank](https://www.ecb.europa.eu) from before the auction, except where Nord Pool delivers them. Your supplier may use another rate, so expect small differences outside the euro.

## Limitations

- The price components apply to all days that are shown. A [time-travel view](time-travel.md) also calculates the past with the components of today.
- When all your services are down, the integration uses the prices it already has.
