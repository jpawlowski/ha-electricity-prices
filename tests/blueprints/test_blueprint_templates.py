"""Mistakes in a blueprint that show without running it."""

from difflib import SequenceMatcher
from pathlib import Path
import re
from typing import Any

import pytest

from homeassistant.util.yaml import load_yaml_dict

BLUEPRINTS = Path(__file__).parents[2] / "custom_components/electricity_prices/blueprints/automation/electricity_prices"

STATE = "(states(operation_state_sensor).split('.') | last | lower)"
# Core has a sensor with three states as the door, the other two a binary sensor.
CORE_DOOR = {
    "is_state(door_sensor, 'o": "BINARY(door_sensor, 'o",
    "BINARY(door_sensor, 'open')": "is_state(door_sensor, 'on')",
    "states(door_sensor) == 'open'": "is_state(door_sensor, 'on')",
    "states(door_sensor) in ['closed', 'locked']": "is_state(door_sensor, 'off')",
}
SEND = "actions/choose/Plan/choose/Send the program/parallel"
# Where Home Connect Alt and Core differ from Home Connect Local on purpose. Each needs a test of its own for them.
OWN = {
    "triggers/state finished",
    "triggers/state dried",
    "triggers/state began",
    "triggers/state over",
    "triggers/event dried",
    "variables/program_entity",
    "variables/finish_sensor",
    "variables/anticrease_entity",
    *(f"variables/texts/{language}/actual" for language in ("de", "en", "nb", "nl", "sv")),
    "conditions/value_template",
    "actions/variables/announced",
    "actions/choose/Count consumption and cost/template",
    "actions/choose/Program runs/variables/seconds",
    "actions/choose/Program began/template",
    "actions/choose/Dryer run over",
    "actions/choose/Dryer run over/template",
    "actions/choose/Program finished/id",
    "actions/choose/Program finished/value_template",
    "actions/choose/Program finished/then/data/program",
    "actions/choose/Program finished/variables/crease_minutes",
    "actions/choose/Program finished/variables/m_wet",
    "actions/choose/Reminder due/default/then/variables/crease_left",
    "actions/choose/A program starts to run/electricity_prices.change_automation_memory",
    "actions/choose/Plan/variables reported_seconds",
    "actions/choose/Plan/data/program",
    "actions/choose/Plan/variables/known_seconds",
    "actions/choose/Plan/choose/Send the program/variables/sent_at",
    f"{SEND}/action",
    f"{SEND}/data",
    f"{SEND}/wait_template",
    f"{SEND}/variables at_once",
    f"{SEND}/variables m_duration",
    f"{SEND}/variables real",
    f"{SEND}/variables/message",
}


def _as_local(node: Any, kind: str) -> Any:
    """Write what the appliance's entities report the way Home Connect Local does."""
    if isinstance(node, list):
        return [_as_local(each, kind) for each in node]
    if isinstance(node, dict):
        entity = str(node.get("entity_id"))
        if "operation_state_sensor" in entity and node.get("condition") == "state" and kind != "home_connect_alt":
            state = node["state"]
            wanted = f"in {state}" if isinstance(state, list) else f"== '{state}'"
            return {"condition": "template", "value_template": f"{{{{ {STATE} {wanted} }}}}"}
        if "door_sensor" in entity and kind == "home_connect":
            doors = {"open": "on", "['closed', 'locked']": "off"}
            node = {
                key: doors.get(str(value), f"{value}?") if key in ("from", "to") else value
                for key, value in node.items()
            }
        return {key: _as_local(value, kind) for key, value in node.items()}
    text = " ".join(str(node).split())
    if kind == "home_connect":
        for core, local in CORE_DOOR.items():
            text = text.replace(core, local)
    if kind != "home_connect_alt":
        text = re.sub(r"states\(operation_state_sensor\) (?=in|==)", f"{STATE} ", text)
    return text


def _name(step: Any) -> str:
    """Name a step by what it is, as its place in the list says nothing."""
    if "variables" in step:
        return f"variables {next(iter(step['variables']))}"
    if "trigger" in step:
        return f"{step['trigger']} {step.get('id')}"
    return str(step.get("alias") or step.get("action") or step.get("condition") or next(iter(step)))


def _differences(one: Any, other: Any, path: str) -> set[str]:
    """Return where two parts of a blueprint differ, the lists on the way left out."""
    if one == other:
        return set()
    if isinstance(one, dict) and isinstance(other, dict):
        return {
            found
            for key in one.keys() | other.keys()
            for found in _differences(
                one.get(key), other.get(key), path if key in ("sequence", "conditions") else f"{path}/{key}"
            )
        }
    if not (isinstance(one, list) and isinstance(other, list) and all(isinstance(each, dict) for each in one + other)):
        return {path}
    found: set[str] = set()
    matcher = SequenceMatcher(None, [repr(each) for each in one], [repr(each) for each in other], autojunk=False)
    for kind, start, end, other_start, other_end in matcher.get_opcodes():
        left, right = one[start:end], other[other_start:other_end]
        if kind == "replace" and [each.keys() for each in left] == [each.keys() for each in right]:
            for each, partner in zip(left, right, strict=True):
                found |= _differences(each, partner, f"{path}/{each['alias']}" if "alias" in each else path)
        elif kind != "equal":
            found |= {f"{path}/{_name(each)}" for each in left + right}
    return found


def test_home_connect_blueprints_share_their_logic() -> None:
    """
    What is right in one of the three files is right in all, so a behaviour is tested with one of them.

    A path that fails here was changed in one file only: change the others too, or add it to OWN with a test for them.
    """
    kinds = ("home_connect_local", "home_connect_alt", "home_connect")
    parts = ("mode", "max", "trigger_variables", "triggers", "conditions", "variables", "actions")
    local, *others = (
        {part: _as_local(blueprint.get(part), kind) for part in parts}
        for kind in kinds
        for blueprint in [load_yaml_dict(str(BLUEPRINTS / f"appliance_{kind}.yaml"))]
    )

    for kind, other in zip(kinds[1:], others, strict=True):
        found = {place for part in parts for place in _differences(local[part], other[part], part)}
        assert found <= OWN, f"appliance_{kind}.yaml: {sorted(found - OWN)}"


@pytest.mark.parametrize("path", sorted(BLUEPRINTS.glob("*.yaml")), ids=lambda path: path.stem)
def test_stored_window_start_is_parsed_before_use(path: Path) -> None:
    """A variable holding a time is text in the next step, so arithmetic on it raises."""
    unparsed = re.findall(r"\b\w*_window_start(?: [+-] |\s*\|\s*as_local)", path.read_text())

    assert unparsed == []
