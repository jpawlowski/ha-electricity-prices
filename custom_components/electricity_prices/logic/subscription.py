"""
Contract phases.

A contract can be set up before it starts and keeps its data after it ended. The
integration treats the three phases differently:

* ``pending``: the start lies in the future and the source has not confirmed the
  contract as running. It has no prices then, so nothing is fetched and only the
  entities that need no prices exist. A contract confirmed before its start already
  has prices, often weeks ahead, and is ``active``.
* ``active``: the normal case, also assumed when the dates are unknown and for a
  source without contracts.
* ``ended``: the end has passed. The clock of the entities stops on the last day of
  the contract (see ``get_subscription_last_interval_start``).

Pure functions, no Home Assistant dependencies.
"""

from datetime import datetime, timedelta
from typing import Protocol

PHASE_PENDING = "pending"
PHASE_ACTIVE = "active"
PHASE_ENDED = "ended"


class _Contract(Protocol):
    """The fields of a contract the phases depend on; ``ElectricityPricesContract`` in ``api/`` has them."""

    @property
    def start(self) -> datetime | None: ...
    @property
    def end(self) -> datetime | None: ...
    @property
    def state(self) -> str: ...


def get_subscription_last_interval_start(contract: _Contract | None) -> datetime | None:
    """
    Return the start of the last quarter hour inside the contract, or None if it is open-ended.

    The end is the first moment after the contract. The entities of an ended
    contract stay on the day before it, at its last interval: a moment inside
    that interval, not its very end, because a clock a second before midnight
    would be rounded up to the next day's first interval.
    """
    if contract is None or contract.end is None:
        return None
    last = contract.end - timedelta(seconds=1)
    return last.replace(minute=last.minute - last.minute % 15, second=0, microsecond=0)


def get_subscription_phase(contract: _Contract | None, now: datetime) -> str:
    """
    Return the phase of a contract at ``now``.

    Without a contract or without usable dates the phase is ``active``. Before the
    start only a running contract is: its source has the prices already.
    """
    if contract is None:
        return PHASE_ACTIVE
    if contract.start is not None and contract.start > now and contract.state != "running":
        return PHASE_PENDING
    if contract.end is not None and contract.end <= now:
        return PHASE_ENDED
    return PHASE_ACTIVE


def has_no_price_yet(contract: _Contract | None, now: datetime) -> bool:
    """
    Return True if the source cannot have a current price for this contract.

    While pending or ended, and right at the start while the source still waits for
    the switch of supplier: the dates say the contract runs, there is no price for
    it yet.
    """
    if get_subscription_phase(contract, now) != PHASE_ACTIVE:
        return True
    return contract is not None and contract.state == "awaiting"
