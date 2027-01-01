"""The language of the texts a dialog puts together itself, which has to be that of the person who sees it."""

from typing import TYPE_CHECKING, Any

from homeassistant.components.frontend.storage import DATA_STORAGE
from homeassistant.helpers.http import current_request

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import FlowHandler

    _Base = FlowHandler[Any, Any, Any]
else:
    _Base = object


LANGUAGES = ("de", "en", "nb", "nl", "sv")
"""Those the integration is translated into."""


def _translated(language: str) -> str:
    """Return the translation the frontend shows for a language, English where there is none."""
    base = language.partition("-")[0].lower()
    base = "nb" if base == "no" else base
    return base if base in LANGUAGES else "en"


def find_dialog_language(hass: HomeAssistant) -> str:
    """
    Return the language of whoever sent the current request.

    It is the one chosen in the profile, else the first one of the browser, as the frontend does it, else the one of
    Home Assistant.
    """
    default = hass.config.language or "en"
    if (request := current_request.get()) is None:
        return _translated(default)
    chosen = None
    if (user := request.get("hass_user")) is not None:
        store = hass.data.get(DATA_STORAGE, {}).get(user.id)
        # The frontend reads its settings before it shows anything, so they are loaded by now
        if store is not None and store.done() and not store.cancelled() and store.exception() is None:
            chosen = (store.result().data.get("language") or {}).get("language")
    chosen = chosen or request.headers.get("Accept-Language", "").split(",")[0].split(";")[0].strip()
    return _translated(default if chosen in ("", "*") else chosen)


class ElectricityPricesDialogLanguage(_Base):
    """
    Mixed into every flow that puts texts together.

    What is stored, such as the title of an entry, has the language of Home Assistant instead, as everybody sees it.
    """

    _found_language: str | None = None

    @property
    def _language(self) -> str:
        """Return the language of the dialog, which stays the same while it is open."""
        if self._found_language is None:
            self._found_language = find_dialog_language(self.hass)
        return self._found_language
