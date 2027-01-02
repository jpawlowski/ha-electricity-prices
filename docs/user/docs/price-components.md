---
sidebar_label: 🧾 Price Components
---

# Price components

Price sources deliver different prices. One states everything you pay per kWh, another only the price at the exchange. Under **Price Components** you add what yours does not include, so that all sensors, periods and actions work with the price you really pay.

Open them at **Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home → **🧾 Price Components**. The menu shows how your price adds up right now, grouped by area, and has one page for each of the three areas to view and edit your entries:

| Page | What is in it | When it changes |
|------|---------------|-----------------|
| **🔌 Electricity Supplier** | Margin, bonus, fixed price, billing by the hour | With your supplier or its price |
| **🏠 Grid and Location** | Grid fee, and what depends on your town or region | At the turn of the year, or when you move |
| **🏛️ Taxes and Levies** | What is the same for everybody, including VAT | When the law changes; the integration can [keep it up to date](#taxes-and-levies) |

**🪄 Something Changes** holds what is not about a single entry: [new values from a day on](#new-values-from-a-day-on) and [the bare exchange price](#only-the-exchange-price).

With [exchange prices](exchange-prices.md), the setup already asks for the first two. If you put them off, the settings of the home remind you.

## What your source includes

| Source | Includes | Usually missing |
|--------|----------|-----------------|
| [Exchange prices](exchange-prices.md) | Only the exchange price | Everything else, also VAT |
| [Octopus Energy Germany](octopus-germany.md) | Everything per kWh | Nothing |
| Tibber in Germany | Everything per kWh, also the grid fee | Nothing |
| Tibber in the Netherlands | Everything per kWh | Nothing; the grid is paid by connection |
| Tibber in Sweden | Exchange price, Tibber's margin (with its certificates), VAT | Grid fee and energy tax, which the grid company bills |
| Tibber in other countries | Exchange price, Tibber's margin, VAT | Not checked yet. Compare with your bill |

If your source includes everything, leave the lists empty. The prices then stay exactly as the source states them.

## Adding components

The lists start with what households in your country usually pay. What depends on your supplier, your grid operator or your town is for you to fill in, and is marked with ✏️.

Select an entry to fill it in, delete what does not apply to you, and add what is missing. An entry without a value does not count; one with the value 0 counts as free. As long as an entry waits for its amount, the settings of the home name it.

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

Each list offers the types that belong there. The types that refer to the exchange price are only offered if your source tells it. Types your source already includes stay in the list, but do not count. They apply again if you use a source without them.

Monthly fees do not belong here: they do not change with the time of day.

A change applies at once, also to the prices of the past days. To keep those, use [new values from a day on](#new-values-from-a-day-on).

### How your price adds up

The menu lists every item under its area, without VAT, the way you enter it. The VAT has a line of its own under **Taxes and Levies**. What you entered as a gross amount, or what your source delivers with VAT, is marked **(with VAT)** and is not part of that line. Compare the result with your bill.

## Taxes and levies

With exchange prices, **Keep taxes and levies up to date automatically** is on. The official amounts of your country then count without you entering anything, and new ones come with updates of the integration. Each amount counts on the days it applies to, so past prices keep the old one. The page shows the amounts of today, until when they apply and what follows if that is known. [Official amounts per country](official-amounts.md) lists them all, with sources and exceptions.

:::warning Compare the amounts with your bill
Official amounts need not fit you: some households pay a reduced rate, and laws change during the year. An update can change your prices.
:::

**To enter them yourself,** turn the switch off. You get a list filled with the same amounts, so your price stays the same until you change something. From then on, nothing but you changes the list. When you turn the switch on again, your list is deleted.

If your source contains a part of the price already, such as Tibber in Sweden, the switch is off at first. Turn it on to add what is missing. What your source includes never counts twice.

There is no switch if the integration knows no amounts for your country, or if your prices are in another currency. You then only have the list.

### When an official amount has ended

Some amounts are set for a limited time, such as a calendar year. Once that is over and the integration does not know the next amount, the last one goes on counting, because an old amount is closer to your bill than none. The settings of the home say so:

- **With automatic updates,** update the integration and compare the amount with your bill. If yours has changed before an update brings it, you can turn the switch off and enter it.
- **With your own list,** give the old entry its **last day** and add the amount from your bill from the next day on, even if it is the same. Then the note goes away. The same note tells you when a newer official amount is known.

The integration recognizes an entry of your list by its amount, so this also works for what you typed in, but not for amounts that contain VAT.

## New values from a day on

If you change your supplier, move, or get a new price sheet, do not overwrite the old amounts: past prices would change as well. Select **🪄 Something Changes** instead, then **New Supplier or Price from a Day on** or **New Grid Fees from a Day on**.

1. Enter the first day of the new values. It can be in the future or in the past.
2. The list shows everything that counts from that day on. Change the amounts, delete what no longer applies and add what is new.

What counted until then ends on the day before and stays in the list. Entries you leave as they are go on. If you had already entered something for a later day, the page names it: it stays unless you delete it. You can do this as often as you like.

**My contract bills by the hour** has no first day. Change it on the page **Electricity Supplier** once it applies.

## Only the exchange price

With exchange prices, the page **📉 Bare Exchange Price** under **🪄 Something Changes** says which price counts: the one with fees and taxes, the exchange price, or the exchange price plus VAT. This helps with a [fixed tariff](fixed-tariff.md), where you only want the signal. Your entries are kept, and the reminder about missing fees ends. **Exchange price plus VAT** is only offered if the VAT is known, from the official amounts or from your list.

### Amounts are in euro or kroner, not in cents

You always enter amounts in the main unit of your currency: €/kWh, kr/kWh, CHF/kWh and so on. The setting under [Currency Display](config-currency.md) does not change that; it only says how the sensors show prices. Bills and price sheets often state cents, øre or prices per MWh:

| On the bill | What you enter |
|-------------|----------------|
| 2.05 ct/kWh | 0.0205 |
| 36.2 öre/kWh | 0.362 |
| 20.50 €/MWh | 0.0205 |

If an amount is so high that it was most likely entered in cents, the integration asks: the setup shows the page once more, and submitting it again keeps the amount. Later, the settings of the home name the entry, but save it all the same. The limit is 0.50 per kWh in euro and Swiss francs, 5 in Danish, Norwegian and Swedish kroner, 2 in złoty, 12 in Czech koruna, 200 in forint and 2.50 in lei. It cannot find every mistake: 0.45 is low enough to be an amount in euro.

## Where to find your amounts

Grid fees and local charges depend on where you live. There is no public list for all of Europe that the integration could read, so you look them up once, and again when they change, usually at the turn of the year. What is the same in the whole country [counts by itself](official-amounts.md).

**Everywhere:** your last bill lists what you pay per kWh. Only amounts per kWh belong here, not those per month or year. A base fee is the same however much you use, so it says nothing about when electricity is cheap. From Home Assistant 2027.1 on, you can enter it in the Energy dashboard as a fixed cost. Look at whether an amount is net or already contains VAT, and set **Amount is net** to match.

**Germany:**

- Your **bill** has to state the grid fee, the concession fee (Konzessionsabgabe), the levies (Umlagen) and the electricity tax separately ([§ 40 EnWG](https://www.gesetze-im-internet.de/enwg_2005/__40.html)). Your supplier's margin is in the price sheet of your contract.
- For the coming year, and for grid fees that change with the time of day (module 3 of § 14a EnWG), take the **price sheet** (Preisblatt) of your grid operator. Operators publish preliminary ones in October and final ones in January. The site [VNBdigital](https://www.vnbdigital.de) finds the operator for your address.

**Austria:** the regulator [E-Control](https://www.e-control.at) sets the grid fees for each grid area. Your grid operator and your bill state them. From 2027 on, a part depends on your highest power. The integration cannot take that part into account, because it is no amount per kWh.

**Netherlands:** the [Belastingdienst](https://www.belastingdienst.nl) publishes the energy tax (energiebelasting) for each year, which counts automatically, and your contract has the supplier's margin (inkoopvergoeding). The grid is paid by connection, so there is no grid fee per kWh.

**Other countries:** the price list of your grid company has the grid fee, often with cheaper hours, and the tax office or the regulator has the electricity tax.

## Amounts that depend on the time

Add the component a second time with the same type and limit it. While the limited entry applies, it replaces the general one of its type in the same list. An own levy for the evening does not replace the official ones.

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
- A limited entry replaces **all** general entries of its type in its list. If you have several, add up their amounts.

## Percentages on a subtotal

Some charges are a share of other items on the bill. Use the type **Percentage on other components** and select in **Based on** what it refers to.

**Example: Gebrauchsabgabe in Vienna**, 7 % on the grid fee:

| Type | Value | Based on |
|------|-------|----------|
| Grid fee | 0.08 € | |
| Percentage on other components | 7 % | Grid fee |

Leave **Based on** empty for the subtotal of everything **above** the entry, the energy included. Drag the entry to its place. The lists count one after the other: supplier, grid and location, taxes and levies. So a percentage in a later list also counts on what is in the lists before it.

**Example: electricity tax in Spain**, 5.1127 % on the energy and everything above it, before VAT. It is one of the official amounts, so you do not have to enter it:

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

The exchange has a price for every quarter hour, but some contracts charge the average of each clock hour. Turn on **My contract bills by the hour** on the page **Electricity Supplier**, and every price becomes that of its hour, in all sensors, periods, actions and cards.

The fees come on top of the average. If your grid fee changes at 17:30, so does your price.

If you feed in, the [feed-in price](feed-in-price.md) has a switch of its own.

## Amounts with a first and a last day

[New values from a day on](#new-values-from-a-day-on) sets the days for you. You can also enter them yourself: add the component once per period, and prices of the past keep the amounts of their time. Give **both** entries dates: amounts of one type add up while they are valid at the same time.

Of VAT, state support, a fixed price and a margin in percent, only one can apply, in all lists together. Your own entry comes before an official amount, and within a list, an entry with dates replaces one without, for example for a temporary VAT rate.

| Type | Value | First day | Last day |
|------|-------|-----------|----------|
| Electricity tax | 0.0205 € | | 2026-12-31 |
| Electricity tax | 0.001 € | 2027-01-01 | 2027-12-31 |

## State support in Norway

Enter it under **Grid and Location**, because the grid company settles it, whoever your supplier is.

- **Strømstøtte:** type **State support above a price**, value 90 %, **Starts above** the threshold without VAT.
- **Norgespris:** type **Fixed price instead of the exchange price**, with the price without VAT. It then takes the place of strømstøtte as well.

Both end at a monthly amount of energy. The integration does not know what you use, so it applies them to every kWh.

## Price levels

Once you add components or turn on billing by the hour, the integration works out the [price levels](exchange-prices.md#price-levels) itself, also for Tibber: the levels of the source belong to its own price.

## Limitations

- Public holidays count as the day of the week they are on.
- Prices per kW (demand charges) and monthly fees are not covered.
- The [official amounts](official-amounts.md) and the entries the lists start with are a starting point. Check them against your bill.
