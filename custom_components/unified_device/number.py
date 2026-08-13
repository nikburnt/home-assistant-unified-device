"""Number platform for Unified Device."""

from __future__ import annotations

from homeassistant.components.number import (
    DEFAULT_MAX_VALUE,
    DEFAULT_MIN_VALUE,
    DEFAULT_STEP,
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import UnifiedDeviceController
from .entity import UnifiedComponentEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up unified numbers."""
    controller: UnifiedDeviceController = entry.runtime_data
    async_add_entities(
        UnifiedNumber(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.NUMBER
    )


class UnifiedNumber(UnifiedComponentEntity, NumberEntity):
    """Number routed to the first source supporting the requested value."""

    def __init__(self, entry, controller, component) -> None:
        """Initialize number metadata."""
        super().__init__(entry, controller, component)
        if (source_entry := self.primary_registry_entry()) is None:
            return
        device_class = source_entry.device_class or source_entry.original_device_class
        if device_class:
            try:
                self._attr_device_class = NumberDeviceClass(device_class)
            except ValueError:
                pass
        self._attr_native_unit_of_measurement = source_entry.unit_of_measurement

    @property
    def native_value(self) -> float | None:
        """Return authoritative numeric value."""
        state = self.source_state
        if state is None:
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    @property
    def native_min_value(self) -> float:
        """Return the lowest value supported by any source."""
        values = [
            float(state.attributes["min"])
            for _, state in self.source_states()
            if state is not None and "min" in state.attributes
        ]
        return min(values, default=DEFAULT_MIN_VALUE)

    @property
    def native_max_value(self) -> float:
        """Return the highest value supported by any source."""
        values = [
            float(state.attributes["max"])
            for _, state in self.source_states()
            if state is not None and "max" in state.attributes
        ]
        return max(values, default=DEFAULT_MAX_VALUE)

    @property
    def native_step(self) -> float:
        """Return the finest positive step supported by any source."""
        values = [
            float(state.attributes["step"])
            for _, state in self.source_states()
            if state is not None and float(state.attributes.get("step", 0)) > 0
        ]
        return min(values, default=DEFAULT_STEP)

    @property
    def mode(self) -> NumberMode:
        """Return authoritative display mode."""
        state = self.source_state
        try:
            return (
                NumberMode(state.attributes.get("mode", NumberMode.AUTO))
                if state
                else NumberMode.AUTO
            )
        except ValueError:
            return NumberMode.AUTO

    async def async_set_native_value(self, value: float) -> None:
        """Set a value through the first source whose range includes it."""
        await self.async_route_action(
            "set_value",
            {"value": value},
            expected_state=lambda state: _matches_number(state.state, value),
            source_predicate=lambda _source, state: (
                float(state.attributes.get("min", DEFAULT_MIN_VALUE))
                <= value
                <= float(state.attributes.get("max", DEFAULT_MAX_VALUE))
            ),
        )


def _matches_number(state: str, expected: float) -> bool:
    """Compare a reported numeric state to a requested value."""
    try:
        return abs(float(state) - expected) <= 1e-6
    except ValueError:
        return False
