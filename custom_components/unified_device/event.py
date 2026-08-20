"""Event platform for Unified Device."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import (
    ATTR_EVENT_TYPE,
    ATTR_EVENT_TYPES,
    EventDeviceClass,
    EventEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .controller import UnifiedDeviceController
from .entity import UnifiedComponentEntity

_SOURCE_METADATA_ATTRIBUTES = {
    ATTR_EVENT_TYPE,
    ATTR_EVENT_TYPES,
    "device_class",
    "friendly_name",
}
_EVENT_FRESHNESS_SECONDS = 1.0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up unified events."""
    controller: UnifiedDeviceController = entry.runtime_data
    async_add_entities(
        UnifiedEvent(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.EVENT
    )


class UnifiedEvent(UnifiedComponentEntity, EventEntity):
    """Forward events from the active source without replaying old events."""

    def __init__(self, entry, controller, component) -> None:
        """Initialize event metadata and source versions."""
        super().__init__(entry, controller, component)
        source_entries = self.source_registry_entries()
        self._attr_event_types = list(
            dict.fromkeys(
                event_type
                for source_entry in source_entries
                for event_type in (source_entry.capabilities or {}).get(
                    ATTR_EVENT_TYPES, []
                )
            )
        )
        if source_entries:
            device_class = (
                source_entries[0].device_class
                or source_entries[0].original_device_class
            )
            if device_class:
                try:
                    self._attr_device_class = EventDeviceClass(device_class)
                except ValueError:
                    pass
        self._source_versions = {
            source.registry_entry_id: state.state if state is not None else None
            for source, state in self.source_states()
        }

    async def async_added_to_hass(self) -> None:
        """Subscribe to routed source updates."""
        self.async_on_remove(
            self._controller.async_add_listener(self._async_source_updated)
        )

    @callback
    def _async_source_updated(self) -> None:
        """Forward one fresh event from the currently active source."""
        active_source = self._controller.active_source(self._component.component_id)
        active_event: State | None = None

        for source, state in self.source_states():
            previous = self._source_versions.get(source.registry_entry_id)
            current = state.state if state is not None else None
            if current in (None, STATE_UNAVAILABLE, STATE_UNKNOWN):
                continue
            self._source_versions[source.registry_entry_id] = current
            if (
                state is not None
                and active_source is not None
                and source.registry_entry_id == active_source.registry_entry_id
                and current != previous
            ):
                active_event = state

        if active_event is not None:
            self._forward_event(active_event)
        self.async_write_ha_state()

    def _forward_event(self, state: State) -> None:
        """Forward one valid, newly generated source event."""
        event_type = state.attributes.get(ATTR_EVENT_TYPE)
        if event_type not in self.event_types or not _is_fresh_event(state):
            return
        attributes: dict[str, Any] = {
            key: value
            for key, value in state.attributes.items()
            if key not in _SOURCE_METADATA_ATTRIBUTES
        }
        self._trigger_event(event_type, attributes or None)


def _is_fresh_event(state: State) -> bool:
    """Return whether the source timestamp represents this state update."""
    event_time = dt_util.parse_datetime(state.state)
    return event_time is not None and (
        abs((state.last_updated - event_time).total_seconds())
        <= _EVENT_FRESHNESS_SECONDS
    )
