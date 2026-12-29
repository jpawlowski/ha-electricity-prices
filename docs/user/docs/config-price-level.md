---
sidebar_label: 🏷️ Price Level
---

# 🏷️ Price Level Gap Tolerance

**Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home → **🏷️ Price Level**

---

Each interval has a price level, from your price source (Tibber) or [calculated](exchange-prices.md#price-levels): VERY_CHEAP, CHEAP, NORMAL, EXPENSIVE, or VERY_EXPENSIVE. In practice, a single interval can jump to a different level briefly before jumping back — creating isolated "noise" intervals that make sensors flicker.

Gap tolerance smooths this out.

## Setting

| Setting | Default | Description |
|---------|---------|-------------|
| **Gap tolerance** | 1 | Number of consecutive "mismatched" intervals to fill in automatically |

### Example

With gap tolerance = 1, a lone NORMAL interval surrounded by CHEAP on both sides is automatically corrected to CHEAP:

```
Before:  CHEAP  CHEAP  NORMAL  CHEAP  CHEAP
After:   CHEAP  CHEAP  CHEAP   CHEAP  CHEAP
                        ↑ filled in
```

With gap tolerance = 0, no smoothing is applied and every interval uses the level as it is.

## Notes

- This applies to the price level (separate from the [Price Rating](config-price-rating.md) which is calculated by this integration)
- Increasing gap tolerance beyond 2 is rarely useful — larger gaps usually represent genuine price differences
- The gap tolerance here only affects level sensors; the separate gap tolerance in [Best Price](config-best-price.md) and [Peak Price](config-peak-price.md) settings controls period merging behavior
