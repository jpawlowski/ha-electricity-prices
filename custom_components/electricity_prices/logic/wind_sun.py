"""Find the stretch with the most wind and sun."""

from datetime import datetime, timedelta

type Shares = list[tuple[datetime, float]]
"""Quarter hours in the order of time: where each starts, in UTC, and the share of wind and sun in percent."""

QUARTER_HOUR = timedelta(minutes=15)


def find_best_stretch(shares: Shares, length: int) -> Shares | None:
    """
    Return the quarter hours in a row with the highest mean share, the earliest of equal ones.

    Args:
        shares: The quarter hours to choose from.
        length: How many in a row.

    Returns:
        The quarter hours, or None if there are not so many in a row.

    """
    best: Shares | None = None
    best_sum = float("-inf")
    for first in range(len(shares) - length + 1):
        stretch = shares[first : first + length]
        if stretch[-1][0] - stretch[0][0] != (length - 1) * QUARTER_HOUR:
            continue
        if (total := sum(share for _, share in stretch)) > best_sum + 1e-9:
            best, best_sum = stretch, total
    return best
