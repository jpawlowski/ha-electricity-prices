"""
Taking over a setup of the custom integration `tibber_prices`.

old_entries.py reads its config entries and says what they become here and what is in the way, identifiers.py translates
unique IDs and device identifiers, and references.py lists what a user wrote that names the old integration. None of
them changes anything. move.py moves the homes here, or gives them back, and report.py
puts into words what the user should know.
"""

from .findings import ElectricityPricesReference, ElectricityPricesReferenceKind, ElectricityPricesReferences
from .move import (
    ElectricityPricesTakeover,
    async_abandon_takeover,
    async_take_over_into,
    has_taken_over,
    takeover_entry,
)
from .note import close_conclusion
from .old_entries import (
    ElectricityPricesOldAccount,
    ElectricityPricesOldHome,
    ElectricityPricesOldHomeProblem,
    find_old_accounts,
    translate_home,
    translate_options,
)
from .references import async_find_references
from .report import async_get_texts, conclude_takeover, format_homes, format_problems, format_references, report_outcome
from .resume import async_delete_old_entries, prepare_takeover, resume_takeovers

__all__ = [
    "ElectricityPricesOldAccount",
    "ElectricityPricesOldHome",
    "ElectricityPricesOldHomeProblem",
    "ElectricityPricesReference",
    "ElectricityPricesReferenceKind",
    "ElectricityPricesReferences",
    "ElectricityPricesTakeover",
    "async_abandon_takeover",
    "async_delete_old_entries",
    "async_find_references",
    "async_get_texts",
    "async_take_over_into",
    "close_conclusion",
    "conclude_takeover",
    "find_old_accounts",
    "format_homes",
    "format_problems",
    "format_references",
    "has_taken_over",
    "prepare_takeover",
    "report_outcome",
    "resume_takeovers",
    "takeover_entry",
    "translate_home",
    "translate_options",
]
