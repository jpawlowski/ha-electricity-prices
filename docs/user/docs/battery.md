# Battery Planning

Add a battery to a home, and a sensor tells what it should do now and why: **charge**, **hold**, run **normally** or **feed in**. The plan rests on the prices of the home, on what your house usually draws and on the solar forecast.

It **switches nothing**. Your automation acts on the recommendation, for example with the [battery blueprint](automation-examples.md#home-and-balcony-battery-follow-the-recommendation).

:::warning Experimental
Battery planning is **experimental** and has not been tried on a real device. Its sensors and attributes may change. Please [report any issues](https://github.com/jpawlowski/ha-electricity-prices/issues).
:::

## How much to expect

The gain over a battery that only covers the house is small for a small battery without feeding in. In a simulation with real prices of Germany and sun, it was about **6 euros a year** for a balcony battery, and about **43 euros** for a battery of 10 kWh. A simulation is not your house: it says how large the effect is, not what you will save. Larger price differences and permission to feed in can raise it.

## Add a battery

Open **Settings** > **Devices & services** > **Electricity Prices & Planning**, and select **Add battery** on the account of the home.

| Field | What to enter |
|-------|---------------|
| **Home** | Only asked with several homes, on a page of its own. A home has one battery. |
| **State of charge** | The entity of the battery that measures in percent. |
| **Usable capacity** | What fits between empty and full, in kWh. |
| **Charging power**, **Discharging power** | The most the battery takes and delivers, in W. |
| **May charge from the grid** | Off by default. |
| **May feed into the grid** | Off by default. It only counts if the home has a feed-in price. Your contract and your grid operator have to allow it. |
| **The Energy dashboard describes this home** | Only asked with several homes. It is a setting of the home, also under its **General Settings**. |

If your [Energy dashboard](#the-energy-dashboard) has exactly one battery, the page already contains what it knows: the state of charge, the capacity, and as powers the highest ones measured in the last four weeks. Compare them with the data sheet of your battery, as it may do more than it had to so far. Later changes in the dashboard do not change your settings.

The battery gets a device of its own, reached through the device of its home. It moves with its home when you change the price source, and is removed with it.

## Settings

Select the battery and **Battery settings**. Under **Advanced**:

| Setting | Default | Meaning |
|---------|---------|---------|
| **Reserve** | 10 % | Never used. |
| **Charge from the grid up to** | 100 % | The sun may still fill the battery completely. |
| **Round-trip efficiency** | 75 % | How much of the charged energy comes out again. |
| **Minimum advantage** | 2 ct per kWh (or the like) | What each kilowatt-hour from the battery has to gain. |
| **Fixed consumption** | 300 W | Used where the Energy dashboard does not tell the consumption. |

## The Energy dashboard

Set up the [Energy dashboard](https://www.home-assistant.io/docs/energy/) and the plan uses it:

- **Consumption**: what your house drew in the last weeks, per hour of the day and for weekdays and weekends. It needs the grid meters, and those of the solar system and the battery where you have them.
- **Sun**: the solar forecast of your solar integration.

The setup page says what it found and what is missing. Without it, the fixed consumption counts and no sun.

## Sensors

| Sensor | State |
|--------|-------|
| **Recommendation** | `charge`, `hold`, `normal` or `feed` |
| **Next change** | When the recommendation changes next, or unknown if it does not within the plan |
| **Expected saving** | What the plan saves until it ends, compared with always `normal` |

| Recommendation | Meaning |
|----------------|---------|
| `charge` | Charge from the grid at full power. |
| `hold` | Take nothing out of the battery; the sun may still charge it. |
| `normal` | The battery covers the house, the sun goes into it. |
| `feed` | Do not charge: deliver at full power, to the house and the grid, and let the sun go to the grid too. It can also mean only the sun, where the battery has nothing to give. |

The plan is made again at new prices, each quarter hour, and when the state of charge is more than 5 points off what was expected. A state lasts at least two quarter hours. If the state of charge cannot be read, the last plan stays for 30 minutes; after that the sensors are unavailable. If the entity is gone, a repair notice says so.

After a restart, the prices come first. Until the first plan is made, the sensors are unknown.

### When the state of charge stops

A connection can break without the entity becoming unavailable: it then keeps its last value. If the entity has reported nothing for **two hours**, although the plan expected the charge to move by at least 10 points, the value counts as one that cannot be read, and a repair notice names the entity. The plan is back once the entity reports again, at the next quarter hour at the latest. A battery that rests as planned does not trigger this. One that does not follow the recommendation can.

A value just outside, such as 100.4 % or -0.1 %, counts as full or empty. Anything further off counts as unreadable.

### Attributes of the recommendation

They are not recorded.

| Attribute | Content |
|-----------|---------|
| `reason` | Why, as a sentence in your language. |
| `plan` | One entry per change: `start`, `end`, `state`, `reason` (a code) and `numbers`. |
| `soc_forecast` | Pairs of the start of a quarter hour and the charge expected at its end, in percent. |
| `price_unit` | The unit of the prices in `numbers`. |
| `updated_at` | When the plan was made. |
| `inputs` | Where `consumption` and `sun` came from: `measured`, `forecast`, `fixed` or `nothing`. |

| Reason code | State | Numbers |
|-------------|-------|---------|
| `cheap_charge` | `charge` | `price`, `price_with_losses`, `later_price` |
| `kept_for_later` | `hold` | `price`, `later_price` |
| `at_reserve` | `hold`, `normal` | `price`, `soc_percent` |
| `not_worth_it` | `hold` | `price` |
| `covers_house` | `normal` | `price` |
| `stores_sun` | `normal` | `price`, `surplus_kwh` |
| `sells_high` | `feed` | `price`, `later_price` |
| `no_consumption` | `hold`, `normal` | `price`; nothing is known of the house, so nothing is bought |

A state can be shorter than two quarter hours where charging or feeding reaches its limit. A missing `later_price` means that the energy is kept beyond the known prices.

## Limits

- One battery per home. Several batteries are not planned together.
- Cars and appliances are not planned with it.
- The plan reaches as far as the prices are published, at most to the end of tomorrow.
- A forecast of consumption or sun is often wrong.
