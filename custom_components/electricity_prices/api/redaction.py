"""
The keys whose values never leave Home Assistant unredacted: in diagnostics and in the API response log.

Both end up attached to public issues. Entry titles are built from the home's address, so they go too, as do the home id and anything that identifies a person, a place or a
credential. Matching is by key name at any depth.
"""

from typing import Any, Final

REDACTED: Final = "**REDACTED**"

REDACT_KEYS: Final = frozenset(
    {
        "access_token",
        "account_id",
        "account_name",
        "address",
        "api_key",
        "api_token",
        "consumption_ean",
        "email",
        "grid_area_code",
        "grid_company",
        "home_id",
        "id",
        "latitude",
        "longitude",
        "name",
        "password",
        "production_ean",
        "title",
        "token",
        "username",
    }
)
"""Keys of this integration's own data, and common ones. A source adds those of its answers as `redact_keys`."""


def redact_data(data: Any, keys: frozenset[str] = REDACT_KEYS) -> Any:
    """Return a copy with the values of the keys replaced, as Home Assistant's `async_redact_data` does."""
    if isinstance(data, list):
        return [redact_data(item, keys) for item in data]
    if not isinstance(data, dict):
        return data
    return {
        key: REDACTED if key in keys and value is not None and value != "" else redact_data(value, keys)
        for key, value in data.items()
    }


def partial_redact(value: object) -> str:
    """Keep the first and last four characters of an ID, or nothing of a short one."""
    if not isinstance(value, str) or len(value) < 16:
        return REDACTED
    return f"{value[:4]}***{value[-4:]}"
