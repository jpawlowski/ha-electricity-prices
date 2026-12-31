"""
Guards on placeholder syntax in the shipped translations.

The frontend renders these strings through ICU MessageFormat, where an ASCII single
quote before a brace starts an escape. A message written as `'{name}'` therefore
reaches the user as the literal text `{name}` - quotes consumed, value never
substituted. The backend substitutes with plain str.format() and is unaffected, so
the two disagree: the log line looks correct while the dialog shows the placeholder
name. Hassfest rejects it, but only after a push.

An apostrophe inside a word (`Tibber's`, `view's`) is not an escape - ICU only treats
a quote specially when a brace, or another quote, follows it directly.
"""

import json
from pathlib import Path
import re
from typing import Any

import pytest

INTEGRATION = Path(__file__).parent.parent / "custom_components/electricity_prices"
TRANSLATIONS = INTEGRATION / "translations"

# A quote that ICU would read as starting an escape sequence.
ICU_ESCAPE = re.compile(r"'(?=[{}'])")

PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _strings(node: Any, path: str = "") -> list[tuple[str, str]]:
    """Flatten a translation file to (dotted path, string) pairs."""
    if isinstance(node, dict):
        return [pair for key, value in node.items() for pair in _strings(value, f"{path}.{key}".lstrip("."))]
    if isinstance(node, list):
        return [pair for index, value in enumerate(node) for pair in _strings(value, f"{path}[{index}]")]
    return [(path, node)] if isinstance(node, str) else []


def _locale_files() -> list[Path]:
    files = sorted(TRANSLATIONS.glob("*.json"))
    assert files, "no translation files found"
    return files


@pytest.mark.unit
@pytest.mark.parametrize("path", _locale_files(), ids=lambda p: p.stem)
def test_no_icu_escape_before_a_brace(path: Path) -> None:
    """No string may quote a brace, which would suppress substitution in the UI."""
    offenders = [
        (key, value)
        for key, value in _strings(json.loads(path.read_text(encoding="utf-8")))
        if ICU_ESCAPE.search(value)
    ]

    assert not offenders, (
        f"{path.name}: ICU would treat these quotes as escapes and print the placeholder "
        f"name instead of its value - use typographic quotes: {offenders}"
    )


@pytest.mark.unit
@pytest.mark.parametrize("folder", ["translations", "custom_translations"])
def test_every_locale_uses_the_same_placeholders(folder: str) -> None:
    """A translation must not invent or drop a placeholder the code does not supply.

    An unknown name raises at substitution time; a dropped one silently hides detail
    that the English message promises.
    """
    files = sorted((INTEGRATION / folder).glob("*.json"))
    assert len(files) == len(_locale_files())
    english = dict(_strings(json.loads((INTEGRATION / folder / "en.json").read_text(encoding="utf-8"))))
    mismatches = [
        (path.stem, key, sorted(set(PLACEHOLDER.findall(value))), sorted(set(PLACEHOLDER.findall(english[key]))))
        for path in files
        for key, value in _strings(json.loads(path.read_text(encoding="utf-8")))
        if key in english and set(PLACEHOLDER.findall(value)) != set(PLACEHOLDER.findall(english[key]))
    ]

    assert not mismatches, f"placeholders differ from en.json: {mismatches}"


# The steps of the setup that the dialog of a home shows again when the home moves to an account that is new
SHARED_STEPS = (
    "tibber",
    "octopus_germany",
    "exchange",
    "service_entsoe",
    "service_nord_pool",
    "fees",
    "fees_components",
)


@pytest.mark.unit
@pytest.mark.parametrize("path", _locale_files(), ids=lambda p: p.stem)
def test_the_dialog_of_a_home_has_the_texts_of_the_setup(path: Path) -> None:
    """Home Assistant keeps the texts of the two flows apart, and they must not drift."""
    texts = json.loads(path.read_text(encoding="utf-8"))
    setup, home = texts["config"], texts["config_subentries"]["home"]

    assert {step: home["step"][step] for step in SHARED_STEPS} == {step: setup["step"][step] for step in SHARED_STEPS}
    shared_errors = home["error"].keys() & setup["error"].keys()
    assert {key: home["error"][key] for key in shared_errors} == {key: setup["error"][key] for key in shared_errors}
    assert home["progress"]["check_token"] == setup["progress"]["check_token"]
