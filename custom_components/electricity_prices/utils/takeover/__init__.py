"""
Taking over a setup of the custom integration `tibber_prices`.

old_entries.py reads its config entries and says what they become here and what is in the way, identifiers.py translates
unique IDs and device identifiers, and references.py lists what a user wrote that names the old integration. None of
them changes anything. move.py moves the homes here, or gives them back.
"""

from .move import (
    ElectricityPricesTakeover,
    async_take_over_into,
    forget_finished_takeovers,
    prepare_takeover,
    takeover_entry,
)
from .old_entries import (
    ElectricityPricesOldAccount,
    ElectricityPricesOldHome,
    ElectricityPricesOldHomeProblem,
    find_old_accounts,
    translate_home,
    translate_options,
)
from .references import (
    ElectricityPricesReference,
    ElectricityPricesReferenceKind,
    ElectricityPricesReferences,
    async_find_references,
)

__all__ = [
    "ElectricityPricesOldAccount",
    "ElectricityPricesOldHome",
    "ElectricityPricesOldHomeProblem",
    "ElectricityPricesReference",
    "ElectricityPricesReferenceKind",
    "ElectricityPricesReferences",
    "ElectricityPricesTakeover",
    "async_find_references",
    "async_take_over_into",
    "find_old_accounts",
    "forget_finished_takeovers",
    "prepare_takeover",
    "takeover_entry",
    "translate_home",
    "translate_options",
]
