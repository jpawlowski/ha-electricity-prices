"""ElectricityPricesEntity class."""

from functools import cached_property
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
from custom_components.electricity_prices.entity_utils.constant_price import KEYS_WITHOUT_MEANING, MARKER, price_varies
from custom_components.electricity_prices.entity_utils.device import build_device_info, entity_unique_id
from custom_components.electricity_prices.utils.attribute_specs import declared_keys, excluded_keys, report_undeclared
from custom_components.electricity_prices.utils.translations import get_attribution
from homeassistant.helpers.update_coordinator import CoordinatorEntity

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.helpers.entity import EntityDescription
    from homeassistant.helpers.entity_registry import EntityOptionsType


class ElectricityPricesEntity(CoordinatorEntity[ElectricityPricesDataUpdateCoordinator]):
    """ElectricityPricesEntity class."""

    _attr_has_entity_name = True
    entity_description: EntityDescription
    _marked_for_constant_price = False

    def __init__(
        self,
        coordinator: ElectricityPricesDataUpdateCoordinator,
        entity_description: EntityDescription,
    ) -> None:
        """
        Initialize.

        Args:
            coordinator: Coordinator feeding this entity. The entities of a time-travel
                view get their own device; the platform must additionally pass
                `config_subentry_id` to async_add_entities so Home Assistant files
                that device under the subentry.
            entity_description: Description of this entity. The unique ID is
                built from its key, on that of the home.

        """
        super().__init__(coordinator)

        self.entity_description = entity_description
        self._attr_unique_id = entity_unique_id(
            coordinator.home_config.unique_id, entity_description.key, coordinator.view
        )

        language = coordinator.hass.config.language or "en"
        self._attr_attribution = get_attribution(language, coordinator.home_config.data_credit)
        self._attr_translation_placeholders = {"provider": coordinator.home_config.source_name(language)}

        # Device info is shared across all platforms - see entity_utils/device.py
        self._attr_device_info = build_device_info(coordinator, coordinator.view)

        # Home Assistant reads this only when it creates the entity, so nothing that exists is ever disabled
        if (
            entity_description.key in KEYS_WITHOUT_MEANING
            and entity_description.entity_registry_enabled_default
            and price_varies(coordinator) is False
        ):
            self._attr_entity_registry_enabled_default = False
            # Where new entities are disabled anyway, that is the user's wish and stays
            self._marked_for_constant_price = not coordinator.config_entry.pref_disable_new_entities

    def get_initial_entity_options(self) -> EntityOptionsType | None:
        """Note in the registry what was disabled for a constant price, to tell it apart from the rest later."""
        options = super().get_initial_entity_options()
        if self._marked_for_constant_price:
            return {**(options or {}), DOMAIN: {MARKER: True}}
        return options

    @property
    def attribution(self) -> str | None:
        """Return who to credit, with the reserve of a service once it delivered prices that are shown."""
        extra = self.coordinator.home_config.provider.extra_credits(self.coordinator.delivered_by)
        # The translated sentence ends with the names, so further ones follow them
        return "; ".join(filter(None, (self._attr_attribution, *extra)))

    @cached_property
    def _declared_attribute_keys(self) -> frozenset[str]:
        """Return the attribute keys this entity's description declares (worked out once)."""
        return declared_keys(self.entity_description)

    def _apply_recorder_exclusions(self, *extra: str) -> None:
        """
        Leave the attributes out of the recorder that this entity's description doesn't keep.

        Every declared attribute is excluded unless it is declared `history=True`, so what the
        recorder stores is decided per entity, where the attribute is declared. Home Assistant sets
        `_state_info` for each entity (`async_internal_added_to_hass`, before `async_added_to_hass`)
        and reads it on every state write; this adds to the set it started with. A class-level
        `_unrecorded_attributes` would apply to every entity of the class alike.
        """
        info = self._state_info
        self._state_info = {
            **info,
            "unrecorded_attributes": info["unrecorded_attributes"]
            | excluded_keys(self.entity_description)
            | set(extra),
        }

    def _screen_attributes(self, attributes: Mapping[str, Any]) -> None:
        """
        Check what the entity exposes against its declaration.

        An attribute without a declaration is reported (see `report_undeclared`) and left out of the
        recorder from then on: what nobody decided to keep doesn't fill the database, whatever branch of
        a builder produced it.
        """
        undeclared = report_undeclared(self.entity_description, attributes, self._declared_attribute_keys)
        info = self._state_info
        if undeclared and info is not None and not undeclared <= info["unrecorded_attributes"]:
            self._state_info = {**info, "unrecorded_attributes": info["unrecorded_attributes"] | undeclared}

    @property
    def available(self) -> bool:
        """
        Return if entity is available.

        Entity is unavailable when:
        - Coordinator has not completed first update (no data yet)
        - Coordinator has encountered an error (last_update_success = False)

        Note: Auth failures are handled by coordinator's update method,
        which raises ConfigEntryAuthFailed and triggers reauth flow.
        """
        # Return False if coordinator not ready or has errors
        # Return True if coordinator has data (bool conversion handles None/empty)
        return self.coordinator.last_update_success and bool(self.coordinator.data)
