"""Switch platform for Unified Device."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON, EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_DEVICE_UID, DOMAIN
from .controller import UnifiedDeviceController
from .entity import UnifiedComponentEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up unified switches."""
    controller: UnifiedDeviceController = entry.runtime_data
    entities = [
        UnifiedSwitch(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.SWITCH
    ]
    entities.append(UnifiedVerboseLoggingSwitch(entry, controller))
    async_add_entities(entities)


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


class UnifiedVerboseLoggingSwitch(SwitchEntity, RestoreEntity):
    """Enable detailed runtime logs for one logical device."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "verbose_logging"

    def __init__(
        self,
        entry: ConfigEntry,
        controller: UnifiedDeviceController,
    ) -> None:
        """Initialize the verbose logging switch."""
        device_uid = entry.data[CONF_DEVICE_UID]
        self._attr_unique_id = f"{device_uid}_verbose_logging"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_uid)},
            name=entry.title,
            manufacturer="Unified Device",
            model="Logical Device",
        )
        self._controller = controller

    @property
    def is_on(self) -> bool:
        """Return whether detailed logs are enabled for this device."""
        return self._controller.verbose_logging_enabled

    async def async_added_to_hass(self) -> None:
        """Restore the setting and subscribe to controller updates."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            self._controller.async_set_verbose_logging(last_state.state == STATE_ON)
        self.async_on_remove(
            self._controller.async_add_listener(self.async_write_ha_state)
        )

    async def async_turn_on(self, **kwargs) -> None:
        """Enable detailed logs for this logical device."""
        self._controller.async_set_verbose_logging(True)

    async def async_turn_off(self, **kwargs) -> None:
        """Disable detailed logs for this logical device."""
        self._controller.async_set_verbose_logging(False)
