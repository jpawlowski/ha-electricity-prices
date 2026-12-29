# Data & Utility Actions

Actions for fetching raw price data and managing integration state.

---

## electricity_prices.get_price

**Purpose:** Fetches raw price interval data for any time range. Uses intelligent caching — only intervals not already cached are fetched from your price source.

**Parameters:**

| Parameter | Description | Required |
|-----------|-------------|----------|
| `device_id` | Device of the home or time-travel view, see [Choosing the home](actions.md#choosing-the-home) | Only with several homes |
| `start_time` | Start of the time range | Yes |
| `end_time` | End of the time range | Yes |

**Example:**

<details>
<summary>Show YAML: Get Price</summary>

```yaml
service: electricity_prices.get_price
data:
    device_id: YOUR_DEVICE_ID
    start_time: "2025-11-01T00:00:00"
    end_time: "2025-11-02T00:00:00"
response_variable: price_data
```

</details>

**Response Format:**

<details>
<summary>Show JSON: Get Price Response</summary>

```json
{
    "success": true,
    "home_id": "abc-123",
    "start_time": "2025-11-01T00:00:00+01:00",
    "end_time": "2025-11-02T00:00:00+01:00",
    "interval_count": 96,
    "price_info": [
        {
            "startsAt": "2025-11-01T00:00:00+01:00",
            "total": 0.2534,
            "energy": 0.1218,
            "tax": 0.1316
        }
    ]
}
```

</details>

`energy` (the price without taxes and fees) and `tax` are only filled where the price source splits the price: Tibber and exchange prices do, Octopus Energy Germany does not.

**Use cases:**
- Fetching historical price data for analysis
- Comparing prices across arbitrary date ranges
- Building custom charts with historical data

**Note:** Times are automatically converted to your home's time zone. The interval pool caches previously fetched intervals, so repeated calls for the same range are fast.

### Checking the Result

The response always has the expected shape — even when no data could be returned — so your automations never have to guard against missing fields. Use the `success` flag to tell apart two very different situations:

| Situation | `success` | `price_info` | What it means |
|-----------|-----------|--------------|---------------|
| Data returned | `true` | populated | Prices are available for the range. |
| No prices for the range *yet* | `true` | `[]` (`interval_count: 0`) | **Not an error.** Tomorrow's prices are usually published around 13:00 Central European Time, but the underlying day-ahead auction can be delayed — occasionally the data only appears later in the afternoon or evening (and on rare auction failures, not at all for that day). Before that, a range covering tomorrow legitimately returns empty. Retry later. |
| Price source unavailable | `false` (`reason: "price_data_unavailable"`) | `[]` | A temporary API outage prevented the fetch on an uncached range. Existing sensors keep working from cache; retry later. |

:::tip Distinguishing "no data yet" from "outage"
Check `success` first. `success: true` with an empty `price_info` means **the request worked, there simply are no prices for that range yet** (typically tomorrow before the day-ahead prices are published — usually around 13:00, but sometimes later in the afternoon or evening). `success: false` means **the API call itself failed** — treat it as a transient error and retry later.
:::

```yaml
# Example: only act when prices are actually available
- if: "{{ price_data.success and price_data.interval_count > 0 }}"
  then:
    - service: notify.mobile_app
      data:
        message: "Got {{ price_data.interval_count }} price intervals."
- if: "{{ not price_data.success }}"
  then:
    # Outage of the price source — retry later, sensors keep running from cache
    - delay: "00:30:00"
```

---

## electricity_prices.refresh_user_data

**Purpose:** Reads your homes and contracts from the price source again, without waiting for the daily update.

**Example:**

<details>
<summary>Show YAML: Refresh User Data</summary>

```yaml
service: electricity_prices.refresh_user_data
```

</details>

If you have more than one entry, select one in the action UI, or pass its ID as `entry_id`. All homes of the entry are refreshed.

**Note:** This data is otherwise read once a day. Trigger this action only when you need immediate updates (for example after changing your contract).
