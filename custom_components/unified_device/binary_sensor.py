"""Binary sensor platform for Unified Device."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import UnifiedDeviceController
from .entity import UnifiedComponentEntity, UnifiedDiagnosticEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up unified binary sensors and the routing problem indicator."""
    controller: UnifiedDeviceController = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        UnifiedBinarySensor(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.BINARY_SENSOR
    ]
    entities.append(RoutingProblemBinarySensor(entry, controller))
    async_add_entities(entities)


class UnifiedBinarySensor(UnifiedComponentEntity, BinarySensorEntity):
    """Binary sensor using the best available source."""

    def __init__(self, entry, controller, component) -> None:
        """Initialize binary sensor metadata."""
        super().__init__(entry, controller, component)
        if (source_entry := self.primary_registry_entry()) is None:
            return
        device_class = source_entry.device_class or source_entry.original_device_class
        if device_class:
            try:
                self._attr_device_class = BinarySensorDeviceClass(device_class)
            except ValueError:
                pass

    @property
    def is_on(self) -> bool | None:
        """Return authoritative binary state."""
        state = self.source_state
        return None if state is None else state.state == STATE_ON


class RoutingProblemBinarySensor(UnifiedDiagnosticEntity, BinarySensorEntity):
    """Indicate failover, conflict, or an unavailable route."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, entry, controller) -> None:
        """Initialize routing problem sensor."""
        super().__init__(entry, controller, "routing_problem", "Routing Problem")

    @property
    def is_on(self) -> bool:
        """Return whether any route is not fully primary and healthy."""
        return self._controller.has_routing_problem

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose affected components and latest change."""
        affected = {
            runtime.config.name: self._controller.component_attributes(
                runtime.config.component_id
            )
            for runtime in self._controller.components.values()
            if runtime.active_index != 0 or runtime.conflict_indexes
        }
        return {
            "routing_status": self._controller.routing_status,
            "last_routing_change": (
                self._controller.last_routing_change.isoformat()
                if self._controller.last_routing_change
                else None
            ),
            "affected_components": affected,
        }
