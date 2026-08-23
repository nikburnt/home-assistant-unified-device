"""Set up Unified Device."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import SUPPORTED_PLATFORMS
from .controller import UnifiedDeviceController


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a unified device config entry."""
    controller = UnifiedDeviceController(hass, entry)
    entry.runtime_data = controller
    await controller.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    await hass.config_entries.async_forward_entry_setups(entry, SUPPORTED_PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a unified device config entry."""
    if not await hass.config_entries.async_unload_platforms(entry, SUPPORTED_PLATFORMS):
        return False
    controller: UnifiedDeviceController = entry.runtime_data
    await controller.async_stop()
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload after options change."""
    hass.config_entries.async_schedule_reload(entry.entry_id)
