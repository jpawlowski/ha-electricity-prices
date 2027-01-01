---
sidebar_label: 🧾 Price Components
---

# Price components

Price sources deliver different prices. One states everything you pay per kWh, another only the price at the exchange. Under **Price Components** you add what yours does not include, so that all sensors, periods and actions work with the price you really pay.

Open them at **Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home → **🧾 Price Components**. With [exchange prices](exchange-prices.md), the setup already asks for them; if you put them off, the settings of the home remind you. If you only want the bare exchange price, turn on **I only want the bare exchange price** on this page, and the reminder ends.

## What your source includes

| Source | Includes | Usually missing |
|--------|----------|-----------------|
| [Exchange prices](exchange-prices.md) | Only the exchange price | Everything else, also VAT |
| [Octopus Energy Germany](octopus-germany.md) | Everything per kWh | Nothing |
| Tibber in Germany | Everything per kWh, also the grid fee | Nothing |
| Tibber in the Netherlands | Everything per kWh | Nothing; the grid is paid by connection |
| Tibber in Sweden | Exchange price, Tibber's margin (with its certificates), VAT | Grid fee and energy tax, which the grid company bills |
| Tibber in other countries | Exchange price, Tibber's margin, VAT | Not checked yet. Compare with your bill |

If your source includes everything, leave the list empty. The prices then stay exactly as the source states them.

## Adding components

The list starts with what households in your country usually pay. What is the same for everybody already has its amount, for example the electricity tax and nationwide levies. What depends on your supplier, your grid operator or your town is for you to fill in. The list marks these entries with ✏️. Amounts that ended within the last two weeks are still listed, because the prices of those days are calculated with them.

Select an entry to fill it in, delete what does not apply to you, and add what is missing. An entry without a value does not count; one with the value 0 counts as free. As long as an entry waits for its amount, the settings of the home name it.

:::warning Compare the amounts with your bill
The amounts filled in are official ones, and the page says when they were last compared with their sources. [Official amounts per country](official-amounts.md) lists them all, with sources and exceptions. They still need not fit you: some households pay a reduced rate, and laws change during the year.
:::
 The page shows how the saved entries make up your price right now, so you can compare it with your bill.

| Field | Meaning |
|-------|---------|
| **Type** | What the entry is, see below |
| **Name** | Optional. Without one, the entry is named after its type and times |
| **Value** | The amount per kWh in the main unit of your currency, such as €/kWh or kr/kWh. For some types in percent |
| **Amount is net** | On: VAT is added. Turn it off for a gross amount, which already contains VAT, or if there is none on it. So you can enter amounts the way your bill states them. It only matters for amounts, not for percentages |
| **Time windows**, **Days of the week**, **Months** | Limits the entry to these times. Empty means always |
| **First day**, **Last day** | When the amount is valid. Empty means no limit |

| Type | Counts as |
|------|-----------|
| **Grid fee**, **Electricity tax**, **Levies**, **Supplier margin**, **Other** | An amount per kWh |
| **Supplier margin in percent of the exchange price** | Percent of the exchange price. A negative price gets more negative |
| **Bonus** | An amount per kWh that lowers the price |
| **State support above a price** | Percent of what the exchange price is above the price in **Starts above** |
| **Fixed price instead of the exchange price** | Takes the place of the exchange price |
| **Percentage on other components** | Percent of what you select in **Based on**, see [below](#percentages-on-a-subtotal) |
| **VAT** | Percent on the exchange price and every entry marked for it. If your source includes VAT, it only counts on what you add |

The types that refer to the exchange price are only offered if your source tells it. Types your source already includes stay in the list, but do not count. They apply again if you use a source without them.

Monthly fees do not belong here: they do not change with the time of day.

A change applies at once, also to the prices of the past days.

### Amounts are in euro or kroner, not in cents

You always enter amounts in the main unit of your currency: €/kWh, kr/kWh, CHF/kWh and so on. The setting under [Currency Display](config-currency.md) does not change that; it only says how the sensors show prices. Bills and price sheets often state cents, øre or prices per MWh:

| On the bill | What you enter |
|-------------|----------------|
| 2.05 ct/kWh | 0.0205 |
| 36.2 öre/kWh | 0.362 |
| 20.50 €/MWh | 0.0205 |

If an amount is so high that it was most likely entered in cents, the integration asks: the setup shows the page once more, and submitting it again keeps the amount. Later, the settings of the home name the entry, but save it all the same. The limit is 0.50 per kWh in euro and Swiss francs, 5 in Danish, Norwegian and Swedish kroner, 2 in złoty, 12 in Czech koruna, 200 in forint and 2.50 in lei. It cannot find every mistake: 0.45 is low enough to be an amount in euro.

## Where to find your amounts

Grid fees and local charges depend on where you live. There is no public list for all of Europe that the integration could read, so you look them up once, and again when they change, usually at the turn of the year. What is the same in the whole country is [filled in already](official-amounts.md).

**Everywhere:** your last bill lists what you pay per kWh. Only amounts per kWh belong here, not those per month or year. A base fee is the same however much you use, so it says nothing about when electricity is cheap. From Home Assistant 2027.1 on, you can enter it in the Energy dashboard as a fixed cost. Look at whether an amount is net or already contains VAT, and set **Amount is net** to match.

**Germany:**

- Your **bill** has to state the grid fee, the concession fee (Konzessionsabgabe), the levies (Umlagen) and the electricity tax separately ([§ 40 EnWG](https://www.gesetze-im-internet.de/enwg_2005/__40.html)). Your supplier's margin is in the price sheet of your contract.
- For the coming year, and for grid fees that change with the time of day (module 3 of § 14a EnWG), take the **price sheet** (Preisblatt) of your grid operator. Operators publish preliminary ones in October and final ones in January. The site [VNBdigital](https://www.vnbdigital.de) finds the operator for your address.

**Austria:** the regulator [E-Control](https://www.e-control.at) sets the grid fees for each grid area. Your grid operator and your bill state them. From 2027 on, a part depends on your highest power. The integration cannot take that part into account, because it is no amount per kWh.

**Netherlands:** the [Belastingdienst](https://www.belastingdienst.nl) publishes the energy tax (energiebelasting) for each year, which is filled in, and your contract has the supplier's margin (inkoopvergoeding). The grid is paid by connection, so there is no grid fee per kWh. When the tax changes, give the old entry a **last day** and add the new amount with a **first day**: past prices stay right.

**Other countries:** the price list of your grid company has the grid fee, often with cheaper hours, and the tax office or the regulator has the electricity tax.

## Amounts that depend on the time

Add the component a second time with the same type and limit it. While the limited entry applies, it replaces the general one of its type.

**Example: grid fee in Norway**, cheaper at night and on weekends:

| Type | Value | Time windows | Days of the week |
|------|-------|--------------|------------------|
| Grid fee | 0.21 kr | | |
| Grid fee | 0.29 kr | `06:00-22:00` | Monday to Friday |

**Example: module 3 of § 14a EnWG in Germany**, with windows in two quarters:

| Type | Value | Time windows | Months |
|------|-------|--------------|--------|
| Grid fee | 0.08 € | | |
| Grid fee | 0.015 € | `00:00-06:00` | January to March, October to December |
| Grid fee | 0.13 € | `17:00-20:00` | January to March, October to December |

- A window can cross midnight (`22:00-06:00`) and starts and ends on a full quarter hour. `24:00` is the end of the day.
- Times are in the time zone of the home and follow daylight saving time.
- Two limited entries of one type must not overlap.
- A limited entry replaces **all** general entries of its type. If you have several, add up their amounts.

## Percentages on a subtotal

Some charges are a share of other items on the bill. Use the type **Percentage on other components** and select in **Based on** what it refers to.

**Example: Gebrauchsabgabe in Vienna**, 7 % on the grid fee:

| Type | Value | Based on |
|------|-------|----------|
| Grid fee | 0.08 € | |
| Percentage on other components | 7 % | Grid fee |

Leave **Based on** empty for the subtotal of everything **above** the entry in the list, the energy included. Drag the entry to its place.

**Example: electricity tax in Spain**, 5.1127 % on the energy and everything above it, before VAT:

| Type | Value | Based on |
|------|-------|----------|
| Supplier margin | 0.01 € | |
| Grid fee | 0.03 € | |
| Percentage on other components | 5.1127 % | |
| VAT | 21 % | |

A percentage refers to the amounts as they count in your price. If VAT is added to those, the percentage has it too.

A percentage can refer to another one: put the second below the first and leave **Based on** empty. Where the VAT entry is in the list makes no difference.

If your source already includes several items, **Energy** is its whole price.

## Contracts that bill by the hour

The exchange has a price for every quarter hour, but some contracts charge the average of each clock hour. Turn on **My contract bills by the hour** at the end of the form, and every price becomes that of its hour, in all sensors, periods, actions and cards.

The fees come on top of the average. If your grid fee changes at 17:30, so does your price.

If you feed in, the [feed-in price](feed-in-price.md) has a switch of its own.

## Amounts that change with the year

Add the component once per period, with its first and last day. You can enter the new amounts as soon as you know them, and prices of the past keep the amounts of their time. Give **both** entries dates: amounts of one type add up while they are valid at the same time.

Of VAT, state support, a fixed price and a margin in percent, only one can apply. There, an entry with dates replaces one without, for example for a temporary VAT rate.

| Type | Value | First day | Last day |
|------|-------|-----------|----------|
| Electricity tax | 0.0205 € | | 2026-12-31 |
| Electricity tax | 0.001 € | 2027-01-01 | 2027-12-31 |

### When an official amount changes

What you saved is yours: no update of the integration ever changes your list. An amount that is filled in has an end only if the next one is already known, and then both are in the list. Otherwise it stays valid until you change it, because an old amount is closer to your bill than none.

When an update brings a newer official amount and your list still has the old one, the settings of the home and the page **Price Components** say so, with the new amount and its first day. Give the old entry a **last day**, and add the new one with that **first day**. Some amounts are set for a limited time, such as a calendar year. Once that is over and the integration does not know the next amount yet, the same places say that the amount **has ended**. It still counts, so compare it with your bill. Give it its last day and add the amount from your bill from the next day on. Do the same if the amount has not changed: then the note goes away.

The integration recognizes an entry by its amount, so this also works for what you typed in yourself, but not for amounts that contain VAT.

## State support in Norway

- **Strømstøtte:** type **State support above a price**, value 90 %, **Starts above** the threshold without VAT.
- **Norgespris:** type **Fixed price instead of the exchange price**, with the price without VAT. It then takes the place of strømstøtte as well.

Both end at a monthly amount of energy. The integration does not know what you use, so it applies them to every kWh.

## Price levels

Once you add components or turn on billing by the hour, the integration works out the [price levels](exchange-prices.md#price-levels) itself, also for Tibber: the levels of the source belong to its own price.

## Limitations

- Public holidays count as the day of the week they are on.
- Prices per kW (demand charges) and monthly fees are not covered.
- The [amounts filled in](official-amounts.md) and the times in the lists for the countries are a starting point. Check them against your bill.
