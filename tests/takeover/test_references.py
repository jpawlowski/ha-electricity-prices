"""Listing what a user wrote that names tibber_prices."""

from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry, MockModule, mock_integration
import yaml

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.takeover import (
    ElectricityPricesReferenceKind as Kind,
    async_find_references,
)
from custom_components.electricity_prices.utils.takeover.changed_values import find_changed_values
from custom_components.electricity_prices.utils.takeover.findings import (
    ElectricityPricesFieldChange as Change,
    ElectricityPricesNewIds,
    ElectricityPricesReferencePlace as Place,
)
from custom_components.electricity_prices.utils.takeover.references import (
    ACTIONS,
    BLUEPRINTS,
    CARDS,
    COLORS,
    find_in_config,
)
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from tests.conftest import TEST_HOME_ID, TEST_USER_ID, home_subentry

from .common import OLD_ENTRY_ID, old_entry, register_device

INTEGRATION = Path(__file__).parents[2] / "custom_components" / DOMAIN
IDS = ElectricityPricesNewIds({"entry-1": "device-1"}, {"entry-1": "account-1"})


@pytest.fixture
def config_dir(hass: HomeAssistant, tmp_path: Path) -> None:
    """Keep the blueprints that automations and scripts bring along out of the shared folder."""
    hass.config.config_dir = str(tmp_path)


@pytest.mark.unit
def test_every_replacement_exists() -> None:
    """What the list tells the user to write has to be there."""
    services = yaml.safe_load((INTEGRATION / "services.yaml").read_text(encoding="utf-8"))
    blueprints = {file.stem for file in (INTEGRATION / "blueprints/automation" / DOMAIN).glob("*.yaml")}
    cards = "".join(file.read_text(encoding="utf-8") for file in (INTEGRATION / "frontend/cards").glob("*.js"))

    assert services.keys() >= ACTIONS
    assert blueprints >= BLUEPRINTS
    assert all(f'customElements.define("electricity-prices-{card}"' in cards for card in CARDS)
    assert all(f"--electricity-prices-{color}-color" in cards for color in COLORS)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("config", "expected"),
    [
        pytest.param(
            {"action": "tibber_prices.get_price", "data": {"entry_id": "entry-1", "start_time": "x"}},
            [
                (
                    Kind.ACTION,
                    "tibber_prices.get_price",
                    "electricity_prices.get_price",
                    (Change("entry_id", "device_id", "device-1"),),
                )
            ],
            id="action-with-a-home",
        ),
        pytest.param(
            {"service": "tibber_prices.get_chartdata", "data": {"entry_id": "entry-1", "view_id": "device-9"}},
            [
                (
                    Kind.ACTION,
                    "tibber_prices.get_chartdata",
                    "electricity_prices.get_chartdata",
                    (Change("entry_id", "device_id", "device-9"), Change("view_id", "device_id", "device-9")),
                )
            ],
            id="action-with-a-view",
        ),
        pytest.param(
            {"action": "tibber_prices.refresh_user_data", "data": {"entry_id": "entry-1"}},
            [
                (
                    Kind.ACTION,
                    "tibber_prices.refresh_user_data",
                    "electricity_prices.refresh_user_data",
                    (Change("entry_id", "entry_id", "account-1"),),
                )
            ],
            id="action-of-the-account",
        ),
        pytest.param(
            {"tap_action": {"action": "perform-action", "perform_action": "tibber_prices.unknown"}},
            [(Kind.ACTION, "tibber_prices.unknown", None, ())],
            id="action-without-a-counterpart",
        ),
        pytest.param(
            {"use_blueprint": {"path": "tibber_prices/appliance_smart_plug.yaml", "input": {"entry_id": "entry-1"}}},
            [
                (
                    Kind.BLUEPRINT,
                    "tibber_prices/appliance_smart_plug.yaml",
                    "electricity_prices/appliance_smart_plug.yaml",
                    (Change("entry_id", "home_device", "device-1"),),
                )
            ],
            id="blueprint",
        ),
        pytest.param(
            {"use_blueprint": {"path": "tibber_prices/heat_pump_smart_boost.yaml", "input": {"price_sensor": "a.b"}}},
            [
                (
                    Kind.BLUEPRINT,
                    "tibber_prices/heat_pump_smart_boost.yaml",
                    "electricity_prices/heat_pump_smart_boost.yaml",
                    (Change("price_sensor", "level_sensor"),),
                )
            ],
            id="blueprint-with-another-sensor",
        ),
        pytest.param(
            {"cards": [{"type": "custom:tibber-prices-now-card"}, {"type": "custom:tibber-prices-gone-card"}]},
            [
                (Kind.CARD, "custom:tibber-prices-now-card", "custom:electricity-prices-now-card", ()),
                (Kind.CARD, "custom:tibber-prices-gone-card", None, ()),
            ],
            id="cards",
        ),
        pytest.param(
            {"style": "ha-card { --tibber-prices-very-cheap-color: green }"},
            [(Kind.COLOR, "--tibber-prices-very-cheap-color", "--electricity-prices-very-cheap-color", ())],
            id="color",
        ),
        pytest.param(
            {"trigger": "event", "event_type": "tibber_prices_data_updated"},
            [(Kind.EVENT, "tibber_prices_data_updated", "electricity_prices_data_updated", ())],
            id="event",
        ),
        pytest.param(
            {"value_template": "{{ integration_entities('tibber_prices') | count }}"},
            [
                (
                    Kind.TEMPLATE,
                    "integration_entities('tibber_prices')",
                    "integration_entities('electricity_prices')",
                    (),
                )
            ],
            id="template",
        ),
        pytest.param(
            {"filter": {"include": [{"integration": "tibber_prices"}]}},
            [(Kind.DOMAIN, "tibber_prices", "electricity_prices", ())],
            id="filter",
        ),
        pytest.param(
            {"data_generator": 'hass.callWS({"domain": "tibber_prices", "service_data": {"entry_id": "entry-1"}})'},
            [
                (
                    Kind.DOMAIN,
                    "tibber_prices",
                    "electricity_prices",
                    (Change("entry_id", "device_id", "device-1"),),
                )
            ],
            id="javascript",
        ),
        pytest.param(
            {
                "entity": "sensor.tibber_prices_total",
                "a": "sensor.x_tibber_prices.y",
                "b": "/local/tibber_prices/x.yaml",
            },
            [],
            id="entity-ids-and-paths",
        ),
    ],
)
def test_names_of_the_old_integration_are_found(config: Any, expected: list[tuple[Any, ...]]) -> None:
    findings = [(item.kind, item.found, item.use, item.fields) for item in find_in_config(config, IDS)]

    assert findings == expected


@pytest.mark.integration
@pytest.mark.usefixtures("config_dir")
async def test_automations_scripts_and_dashboards_are_searched(hass: HomeAssistant) -> None:
    entry = old_entry()
    entry.add_to_hass(hass)
    device = register_device(hass, entry)
    call = {"action": "tibber_prices.get_price", "data": {"entry_id": OLD_ENTRY_ID}, "response_variable": "prices"}
    disabled = er.async_get(hass).async_get_or_create(
        "automation", "automation", "off", disabled_by=er.RegistryEntryDisabler.USER
    )
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "washer",
                    "alias": "Washer",
                    "triggers": {"trigger": "event", "event_type": "go"},
                    # The same twice is one thing to change
                    "actions": [call, call],
                },
                {"id": "off", "alias": "Off", "triggers": {"trigger": "event", "event_type": "go"}, "actions": [call]},
                {"id": "other", "alias": "Other", "triggers": {"trigger": "event", "event_type": "go"}, "actions": []},
            ]
        },
    )
    assert await async_setup_component(hass, "script", {"script": {"plan": {"alias": "Plan", "sequence": [call]}}})
    assert await async_setup_component(
        hass,
        "lovelace",
        {"lovelace": {"dashboards": {"in-yaml": {"mode": "yaml", "filename": "x.yaml", "title": "Y"}}}},
    )
    await (
        hass.data[LOVELACE_DATA]
        .dashboards[None]
        .async_save({"title": "Home", "views": [{"cards": [{"type": "custom:tibber-prices-chart-card"}]}]})
    )

    result = await async_find_references(hass, [OLD_ENTRY_ID])

    assert [(item.owner, item.owner_name, item.kind) for item in result.found] == [
        ("automation.washer", "Washer", Kind.ACTION),
        ("script.plan", "Plan", Kind.ACTION),
        ("lovelace", "Home", Kind.CARD),
    ]
    assert result.found[0].fields == (Change("entry_id", "device_id", device.id),)
    assert result.unread == (disabled.entity_id, "in-yaml")


@pytest.mark.integration
@pytest.mark.usefixtures("config_dir")
async def test_after_the_move_the_same_home_is_named(hass: HomeAssistant) -> None:
    """The subentry of the home has the ID of the old entry, wherever the device is now."""
    old_entry().add_to_hass(hass)
    account = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"tibber_{TEST_USER_ID}",
        data={"provider": "tibber"},
        subentries_data=[home_subentry(subentry_id=OLD_ENTRY_ID)],
    )
    account.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=account.entry_id,
        config_subentry_id=OLD_ENTRY_ID,
        identifiers={(DOMAIN, f"tibber_{TEST_USER_ID}_{TEST_HOME_ID}")},
    )
    actions = [
        {"action": "tibber_prices.get_price", "data": {"entry_id": OLD_ENTRY_ID}},
        {"action": "tibber_prices.refresh_user_data", "data": {"entry_id": OLD_ENTRY_ID}},
    ]
    assert await async_setup_component(hass, "script", {"script": {"plan": {"sequence": actions}}})

    price, refresh = (await async_find_references(hass, [OLD_ENTRY_ID])).found

    assert price.fields == (Change("entry_id", "device_id", device.id),)
    assert refresh.fields == (Change("entry_id", "entry_id", account.entry_id),)


@pytest.mark.integration
@pytest.mark.usefixtures("config_dir")
async def test_an_automation_from_a_blueprint_names_the_blueprint_once(hass: HomeAssistant, tmp_path: Path) -> None:
    """What the blueprint of the old integration does inside is not the user's to change; that of a copy is."""
    text = (
        "blueprint:\n  name: X\n  domain: automation\n  input:\n    entry_id:\n      default: ''\n"
        "triggers:\n  - trigger: event\n    event_type: go\nactions:\n  - action: tibber_prices.get_price\n"
    )
    uses = [("Old", "tibber_prices/appliance_smart_plug.yaml"), ("Copy", "mine/copy.yaml")]
    for _, path in uses:
        file = tmp_path / "blueprints/automation" / path
        file.parent.mkdir(parents=True)
        file.write_text(text, encoding="utf-8")
    assert await async_setup_component(
        hass, "automation", {"automation": [{"alias": name, "use_blueprint": {"path": path}} for name, path in uses]}
    )

    result = await async_find_references(hass, [OLD_ENTRY_ID])

    assert [(item.owner, item.found) for item in result.found] == [
        ("automation.old", "tibber_prices/appliance_smart_plug.yaml"),
        ("automation.copy", "tibber_prices.get_price"),
    ]


def _registered(hass: HomeAssistant, entry: MockConfigEntry, key: str, name: str) -> str:
    entity = er.async_get(hass).async_get_or_create(
        "sensor", "tibber_prices", f"{entry.entry_id}_{key}", config_entry=entry, suggested_object_id=name
    )
    return entity.entity_id


@pytest.mark.integration
@pytest.mark.usefixtures("config_dir")
@pytest.mark.parametrize(
    ("key", "text", "expected"),
    [
        pytest.param(
            "current_interval_price_rating",
            "{{ state_attr('sensor.mine', 'level_id') }}",
            [(Kind.RENAMED_ATTRIBUTE, "level_id", "rating_id")],
            id="renamed",
        ),
        pytest.param(
            "best_price_remaining_minutes",
            "{{ states.sensor.mine.attributes.remaining_minutes > 600 }}",
            [(Kind.MINUTES, "remaining_minutes", "remaining_minutes")],
            id="seconds-before",
        ),
        pytest.param(
            "best_price_next_in_minutes",
            "{{ states('sensor.mine') == '0' }}",
            [(Kind.NO_PERIOD, "sensor.mine", None)],
            id="no-period",
        ),
        pytest.param("current_interval_price_level", "{{ state_attr('sensor.mine', 'level_id') }}", [], id="level"),
        pytest.param("current_interval_price_rating", "{{ states('sensor.mine') }}", [], id="no-attribute"),
        pytest.param(
            "current_interval_price_rating", "{{ state_attr('sensor.mine_too', 'level_id') }}", [], id="another-entity"
        ),
    ],
)
async def test_values_that_changed_since_1_1_0_are_found(
    hass: HomeAssistant, key: str, text: str, expected: list[tuple[Any, ...]]
) -> None:
    """A value can only be told by the entity it belongs to, whose ID is the user's choice."""
    entry = old_entry()
    entry.add_to_hass(hass)
    assert _registered(hass, entry, key, "mine") == "sensor.mine"
    steps = [{"condition": "template", "value_template": text}]
    assert await async_setup_component(hass, "script", {"script": {"plan": {"sequence": steps}}})

    found = (await async_find_references(hass, [OLD_ENTRY_ID])).found

    assert [(item.kind, item.found, item.use) for item in found] == expected
    assert all(item.entity_id == "sensor.mine" for item in found)


@pytest.mark.integration
@pytest.mark.usefixtures("config_dir")
async def test_helpers_made_in_the_user_interface_are_searched(hass: HomeAssistant) -> None:
    """They keep their templates in the options of a config entry."""
    options = {"name": "Homes", "state": "{{ integration_entities('tibber_prices') | count }}"}
    MockConfigEntry(domain="template", title="Homes", options=options).add_to_hass(hass)
    MockConfigEntry(domain="template", title="Other", options={"state": "{{ 1 }}"}).add_to_hass(hass)
    old_entry().add_to_hass(hass)

    [item] = (await async_find_references(hass, [OLD_ENTRY_ID])).found

    assert (item.place, item.owner_name, item.kind) == (Place.HELPER, "Homes", Kind.TEMPLATE)


RATING_AND_LEVEL = ElectricityPricesNewIds(
    {}, {}, {"sensor.rating": "x_current_interval_price_rating", "sensor.left": "x_best_price_remaining_minutes"}
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("config", "expected"),
    [
        pytest.param(
            [{"entity": "sensor.rating"}, {"entity": "sensor.level", "attribute": "level_id"}], [], id="another-card"
        ),
        pytest.param(
            {"type": "entity", "entity": "sensor.rating", "attribute": "level_id"},
            [(Kind.RENAMED_ATTRIBUTE, "sensor.rating")],
            id="same-card",
        ),
        pytest.param(
            {"trigger": "numeric_state", "entity_id": ["sensor.left"], "attribute": "remaining_minutes"},
            [(Kind.MINUTES, "sensor.left")],
            id="list-of-entities",
        ),
        pytest.param(
            "{{ state_attr('sensor.level', 'level_id') }} {{ states('sensor.left') }}",
            [],
            id="same-template-of-another",
        ),
        pytest.param(
            {"variables": {"rating": "sensor.rating"}, "then": [{"if": "{{ state_attr(rating, 'level_id') }}"}]},
            [(Kind.MAYBE_RENAMED_ATTRIBUTE, "sensor.rating")],
            id="through-a-variable",
        ),
        *(
            pytest.param(
                {
                    "triggers": {"trigger": "state", "entity_id": "sensor.rating"},
                    "if": f"{{{{ {read} == 'LOW' and states('sensor.other') }}}}",
                },
                [(Kind.MAYBE_RENAMED_ATTRIBUTE, "sensor.rating")],
                id=name,
            )
            for name, read in {
                "trigger": "trigger.to_state.attributes.level_id",
                "trigger-by-key": "trigger.to_state.attributes['level_id']",
                "trigger-get": "trigger.to_state.attributes.get('level_id')",
                "trigger-entity": "state_attr(trigger.entity_id, 'level_id')",
                "this": "this.attributes.level_id",
            }.items()
        ),
        pytest.param(
            "{{ trigger.id == 'x' and state_attr('sensor.rating', 'level_id') }}",
            [(Kind.RENAMED_ATTRIBUTE, "sensor.rating")],
            id="trigger-for-something-else",
        ),
    ],
)
def test_an_attribute_belongs_to_the_entity_beside_it(config: Any, expected: list[tuple[Any, ...]]) -> None:
    """In one card or template; where none stands beside it, the entities of the same place may be meant."""
    assert [(item.kind, item.entity_id) for item in find_changed_values(config, RATING_AND_LEVEL)] == expected


@pytest.mark.integration
@pytest.mark.usefixtures("config_dir")
@pytest.mark.parametrize(("version", "expected"), [("1.1.0", [Kind.MINUTES, Kind.NO_PERIOD]), ("1.2.0-beta.1", [])])
async def test_later_versions_tell_times_as_here(hass: HomeAssistant, version: str, expected: list[Kind]) -> None:
    mock_integration(hass, MockModule("tibber_prices", partial_manifest={"version": version}), built_in=False)
    entry = old_entry()
    entry.add_to_hass(hass)
    _registered(hass, entry, "best_price_next_in_minutes", "mine")
    steps = [{"condition": "template", "value_template": "{{ state_attr('sensor.mine', 'next_in_minutes') < 5 }}"}]
    assert await async_setup_component(hass, "script", {"script": {"plan": {"sequence": steps}}})

    result = await async_find_references(hass, [OLD_ENTRY_ID])

    assert [item.kind for item in result.found] == expected
    assert result.has_old_times == bool(expected)
