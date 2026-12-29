---
comments: false
---

# Glossary

Quick reference for terms used throughout the documentation.

## A

**Access Token**
: A personal key that lets the integration read data: Tibber's from [developer.tibber.com](https://developer.tibber.com/settings/access-token), or the security token of [ENTSO-E](entsoe.md#get-a-token).

**Attributes**
: Additional data attached to each sensor (timestamps, statistics, metadata). Access via `state_attr()` in templates.

## B

**Best Price Period**
: Automatically detected time window with favorable electricity prices. Ideal for scheduling dishwashers, heat pumps, EV charging.

**Binary Sensor**
: Sensor with ON/OFF state (e.g., "Best Price Period Active"). Used in automations as triggers.

## C

**Currency Display Mode**
: Configurable setting for how prices are shown. Choose base currency (€, kr) or subunit (ct, øre). Smart defaults apply: EUR → subunit, NOK/SEK/DKK → base.

**Coordinator**
: The part of the integration that fetches prices and updates the sensors. It checks every 15 minutes and asks the price source only for prices it does not have yet.

## D

**Device ID** (`device_id`)
: The ID Home Assistant gives each device. Every home and every [time-travel view](time-travel.md) is a device, and the [actions](actions.md#choosing-the-home) use this ID to know which one you mean. In the action UI you select the device; you only see the ID in YAML.

**Dynamic Icons**
: Icons that change based on sensor state (e.g., battery icons showing price level). See [Dynamic Icons](dynamic-icons.md).

## F

**Flex (Flexibility)**
: Configuration parameter controlling how strict period detection is. Higher flex = more periods found, but potentially at higher prices.

## I

**Interval**
: 15-minute time slot with fixed electricity price (00:00-00:15, 00:15-00:30, etc.).

## L

**Level**
: Price classification from VERY_CHEAP to VERY_EXPENSIVE against the average of the 72 hours before. It comes from Tibber, or is [calculated](exchange-prices.md#price-levels) for other sources and when you add price components.

## M

**Min Distance**
: Threshold requiring periods to be at least X% below daily average. Prevents detecting "cheap" periods during expensive days.

## P

**Peak Price Period**
: Time window with highest electricity prices. Use to avoid heavy consumption.

**Price Components**
: What you pay per kWh that your price source does not include, such as grid fee or taxes. See [Price components](price-components.md).

**Price Source**
: Where the prices come from: Tibber, Octopus Energy Germany or exchange prices. See [Choose a price source](choose-a-source.md).

**Price Zone**
: An area with one price at the electricity exchange, such as `DE-LU` or `NO2`.

**Price Info**
: Complete dataset with all intervals (yesterday, today, tomorrow) including enriched statistics.

## Q

**Quarter-Hourly**
: 15-minute precision (4 intervals per hour, 96 per day).

## R

**Rating**
: Price classification LOW, NORMAL or HIGH. It compares the price with the average of the 24 hours before; by default, 10 % below is LOW and 10 % above is HIGH.

**Relaxation**
: Automatic loosening of period detection filters when target period count isn't met. Ensures you always get usable periods.

## S

**State**
: Current value of a sensor (e.g., price in ct/kWh, "ON"/"OFF" for binary sensors).

**State Class**
: Home Assistant classification for long-term statistics (MEASUREMENT, TOTAL, or none).

## T

**Trailing Average**
: Average price over the past 24 hours from current interval.

**Leading Average**
: Average price over the next 24 hours from current interval.

**Trend**
: Directional price movement indicator. Simple trends compare current price to future averages (1h–12h). Current trend is the direction of prices right now, from 1.5 hours back to 1.5 hours ahead. Uses a 5-level scale: strongly_falling, falling, stable, rising, strongly_rising.

**Trend Hysteresis**
: Stability mechanism for trend change prediction. Requires 2 consecutive intervals confirming a different trend before reporting a change. Prevents false alarms from single-interval price spikes.

## V

**V-Shaped Day** (also: U-Shaped Day)
: Informal term for a day where prices dip to a minimum in the middle and rise again on both sides. Both V-shaped (sharp, brief dip) and U-shaped (broad, extended plateau) days are classified as **`valley`** by the [Day Pattern sensor](sensors-price-phases.md#day-pattern-sensors). The Best Price Period covers only the absolute minimum, but favorable conditions may last much longer. See [V-Shaped Days](concepts.md#v-shaped-and-u-shaped-price-days).

**Volatility**
: How much prices swing: low, moderate, high or very high. High volatility means timing saves more.

---

💡 **See Also:**
- [Core Concepts](concepts.md) - In-depth explanations
- [Sensors Overview](sensors-overview.md) - How sensors use these concepts
- [Period Calculation](period-calculation.md) - Deep dive into period detection
