"""What the tests of the blueprints share."""

from collections.abc import Generator
from types import CodeType
from typing import Any

import jinja2
import pytest

from homeassistant.helpers.template import TemplateEnvironment
from homeassistant.util import dt as dt_util


@pytest.fixture(autouse=True, scope="session")
def translate_a_template_once() -> Generator[None]:
    """
    Keep the code Jinja makes from a template for all tests of a run.

    Every test loads the same blueprint with hundreds of templates, and Home Assistant keeps their code per instance
    only: that was half of the time these tests took.
    """
    original = jinja2.Environment.compile
    kept: dict[tuple[Any, ...], CodeType] = {}

    def compile_once(self: jinja2.Environment, source: Any, *args: Any, **kwargs: Any) -> Any:
        if not isinstance(self, TemplateEnvironment) or not isinstance(source, str) or args or kwargs:
            return original(self, source, *args, **kwargs)
        # Jinja works out constant expressions while it translates, which may take the time zone.
        key = (source, self.limited, str(dt_util.get_default_time_zone()))
        if key not in kept:
            kept[key] = original(self, source)
        return kept[key]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(jinja2.Environment, "compile", compile_once)
        yield
