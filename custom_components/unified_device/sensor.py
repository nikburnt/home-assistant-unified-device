"""Sensor platform for Unified Device."""

from __future__ import annotations

from typing import Any, ClassVar

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import RoutingStatus
from .controller import UnifiedDeviceController
from .entity import UnifiedComponentEntity, UnifiedDiagnosticEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up unified and routing diagnostic sensors."""
    controller: UnifiedDeviceController = entry.runtime_data
    entities: list[SensorEntity] = [
        UnifiedSensor(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.SENSOR
    ]
    entities.extend(
        (
            RoutingStatusSensor(entry, controller),
            LastRoutingChangeSensor(entry, controller),
        )
    )
    async_add_entities(entities)


class UnifiedSensor(UnifiedComponentEntity, SensorEntity):
    """Read-only sensor using the best available source."""

    def __init__(self, entry, controller, component) -> None:
        """Initialize sensor metadata."""
        super().__init__(entry, controller, component)
        source_entries = self.source_registry_entries()
        if not source_entries:
            return
        source_entry = source_entries[0]
        device_class = source_entry.device_class or source_entry.original_device_class
        if device_class:
            try:
                self._attr_device_class = SensorDeviceClass(device_class)
            except ValueError:
                pass
        self._attr_native_unit_of_measurement = source_entry.unit_of_measurement
        capabilities = source_entry.capabilities or {}
        if state_class := capabilities.get("state_class"):
            try:
                self._attr_state_class = SensorStateClass(state_class)
            except ValueError:
                pass
        options = list(
            dict.fromkeys(
                option
                for entry in source_entries
                for option in (entry.capabilities or {}).get("options", [])
            )
        )
        if options:
            self._attr_options = options

    @property
    def native_value(self) -> Any:
        """Return the authoritative sensor value."""
        state = self.source_state
        if state is None:
            return None
        device_class = getattr(self, "_attr_device_class", None)
        if device_class in (SensorDeviceClass.TIMESTAMP, SensorDeviceClass.UPTIME):
            return dt_util.parse_datetime(state.state)
        if device_class is SensorDeviceClass.DATE:
            return dt_util.parse_date(state.state)
        if getattr(self, "_attr_state_class", None) is not None:
            try:
                return float(state.state)
            except ValueError:
                return None
        return state.state


class RoutingStatusSensor(UnifiedDiagnosticEntity, SensorEntity):
    """Summarize current route selection."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options: ClassVar[list[str]] = [status.value for status in RoutingStatus]

    def __init__(self, entry, controller) -> None:
        """Initialize routing status sensor."""
        super().__init__(entry, controller, "routing_status", "Routing Status")

    @property
    def native_value(self) -> str:
        """Return routing summary."""
        return self._controller.routing_status

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose each component's active source."""
        return {
            "active_sources": {
                runtime.config.name: self._controller.component_attributes(
                    runtime.config.component_id
                )["active_source"]
                for runtime in self._controller.components.values()
            }
        }


class LastRoutingChangeSensor(UnifiedDiagnosticEntity, SensorEntity):
    """Timestamp of the latest routing transition."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, entry, controller) -> None:
        """Initialize routing timestamp sensor."""
        super().__init__(
            entry, controller, "last_routing_change", "Last Routing Change"
        )

    @property
    def native_value(self):
        """Return latest routing transition time."""
        return self._controller.last_routing_change
