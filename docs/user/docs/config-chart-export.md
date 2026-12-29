---
sidebar_label: 📊 Chart Data Export
---

# 📊 Chart Data Export Sensor

**Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home → **📊 Chart Data Export**

---

:::caution Prefer the action
This sensor offers chart data to integrations and cards that can only read attributes. For new setups, use the **[get_chartdata action](chart-actions.md)** instead: it does not require a dedicated sensor, returns data on demand and takes the range, resolution and unit as parameters, rather than pushing a large list to every dashboard every 15 minutes. The sensor remains for consumers that can only read sensor attributes, such as [tibber-graph](chart-third-party.md).
:::

## What this page does

This configuration page controls whether the chart data export sensor is active. Leave it enabled if a dashboard or automation of yours reads it.

## Switching to actions

The [Chart Actions](chart-actions.md) page covers the recommended approach for fetching chart data via HA actions (formerly services), including ready-to-use examples for ApexCharts and other chart cards.

If you have existing automations or cards using the sensor, [Chart actions](chart-actions.md) shows how to switch.
