"""Switch platform for Unified Device."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import UnifiedDeviceController
from .entity import UnifiedComponentEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up unified switches."""
    controller: UnifiedDeviceController = entry.runtime_data
    async_add_entities(
        UnifiedSwitch(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.SWITCH
    )


class UnifiedSwitch(UnifiedComponentEntity, SwitchEntity):
    """Switch routed among ordered source switches."""

    @property
    def is_on(self) -> bool | None:
        """Return authoritative switch state."""
        state = self.source_state
        if state is None:
            return None
        return state.state == STATE_ON

    async def async_turn_on(self, **kwargs) -> None:
        """Turn on through the first working source."""
        await self.async_route_action(
            "turn_on",
            expected_state=lambda state: state.state == STATE_ON,
        )

    async def async_turn_off(self, **kwargs) -> None:
        """Turn off through the first working source."""
        await self.async_route_action(
            "turn_off",
            expected_state=lambda state: state.state == STATE_OFF,
        )
