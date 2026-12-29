"""
Taking over a setup of the custom integration `tibber_prices`.

old_entries.py reads its config entries and says what they become here and what is in the way, identifiers.py translates
unique IDs and device identifiers, and references.py lists what a user wrote that names the old integration. None of
them changes anything.
"""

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
    "async_find_references",
    "find_old_accounts",
    "translate_home",
    "translate_options",
]
