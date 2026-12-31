"""The translated attribute names (state_attributes); script/hooks/lint-check.post.sh checks that they are current."""

from itertools import product
import json
from pathlib import Path
import re

import pytest

REPO = Path(__file__).parent.parent

TRANSLATIONS = REPO / "custom_components" / "electricity_prices" / "translations"
KEY = re.compile(r"^[a-z0-9_-]+$")
LANGUAGES = json.loads((REPO / "script" / "i18n" / "attribute-names.json").read_text(encoding="utf-8"))["languages"]


@pytest.mark.unit
def test_attribute_names_are_valid_and_the_same_in_every_language() -> None:
    """Keys follow Hassfest's pattern, and each entity has the same attributes in every language."""
    texts = {
        language: json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8"))["entity"]
        for language in LANGUAGES
    }
    for language, (platform, entities) in product(LANGUAGES, texts["en"].items()):
        for entity, content in entities.items():
            actual = texts[language][platform][entity].get("state_attributes", {})
            assert list(actual) == list(content.get("state_attributes", {})), f"{language}: {platform}.{entity}"
            for attribute, names in actual.items():
                assert KEY.match(attribute), f"{language}: {platform}.{entity}.{attribute}"
                assert names["name"].strip(), f"{language}: {platform}.{entity}.{attribute}"
