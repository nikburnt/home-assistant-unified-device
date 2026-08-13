"""Shared public entity support for Unified Device."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONF_DEVICE_UID, DOMAIN
from .controller import UnifiedDeviceController
from .models import ComponentConfig


class UnifiedComponentEntity(Entity):
    """Base entity backed by one logical component."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        entry: ConfigEntry,
        controller: UnifiedDeviceController,
        component: ComponentConfig,
    ) -> None:
        """Initialize a component entity."""
        self._entry = entry
        self._controller = controller
        self._component = component
        self._attr_name = component.name
        self._attr_unique_id = f"{entry.data[CONF_DEVICE_UID]}_{component.component_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data[CONF_DEVICE_UID])},
            name=entry.title,
            manufacturer="Unified Device",
            model="Logical Device",
        )
        self._copy_registry_metadata()

    async def async_added_to_hass(self) -> None:
        """Subscribe to route updates."""
        self.async_on_remove(
            self._controller.async_add_listener(self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        """Return whether the component has a usable route."""
        return self._controller.active_source(self._component.component_id) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose compact route diagnostics."""
        return self._controller.component_attributes(self._component.component_id)

    @property
    def source_state(self):
        """Return current authoritative HA state."""
        return self._controller.active_state(self._component.component_id)

    def source_registry_entries(self) -> list[er.RegistryEntry]:
        """Return currently available source registry entries in priority order."""
        registry = er.async_get(self._controller.hass)
        return [
            entry
            for source_id in self._component.source_entry_ids
            if (entry := registry.async_get(source_id)) is not None
        ]

    def primary_registry_entry(self) -> er.RegistryEntry | None:
        """Return the first source registry entry that still exists."""
        entries = self.source_registry_entries()
        return entries[0] if entries else None

    def source_states(self):
        """Return ordered source runtimes and states."""
        return self._controller.source_states(self._component.component_id)

    async def async_route_action(
        self,
        service: str,
        data: dict[str, Any] | None = None,
        *,
        expected_state: Callable | None = None,
        source_predicate: Callable | None = None,
    ) -> None:
        """Route one entity action through the controller."""
        await self._controller.async_command(
            self._component.component_id,
            service,
            data,
            expected_state=expected_state,
            source_predicate=source_predicate,
        )

    def _copy_registry_metadata(self) -> None:
        """Copy safe common registry metadata from the highest-priority source."""
        registry = er.async_get(self._controller.hass)
        entry = registry.async_get(self._component.source_entry_ids[0])
        if entry is None:
            return
        self._attr_entity_category = entry.entity_category


class UnifiedDiagnosticEntity(Entity):
    """Base device-level diagnostic entity."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        entry: ConfigEntry,
        controller: UnifiedDeviceController,
        key: str,
        name: str,
    ) -> None:
        """Initialize a diagnostic entity."""
        self._controller = controller
        self._attr_unique_id = f"{entry.data[CONF_DEVICE_UID]}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data[CONF_DEVICE_UID])},
            name=entry.title,
            manufacturer="Unified Device",
            model="Logical Device",
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to route updates."""
        self.async_on_remove(
            self._controller.async_add_listener(self.async_write_ha_state)
        )
