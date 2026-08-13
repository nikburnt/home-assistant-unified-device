"""Button platform for Unified Device."""

from homeassistant.components.button import ButtonEntity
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
    """Set up unified buttons."""
    controller: UnifiedDeviceController = entry.runtime_data
    async_add_entities(
        UnifiedButton(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.BUTTON
    )


class UnifiedButton(UnifiedComponentEntity, ButtonEntity):
    """Button routed through one healthy source."""

    async def async_press(self) -> None:
        """Press the first healthy source button."""
        await self.async_route_action("press")
