"""Diagnostics support for Unified Device."""

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .controller import UnifiedDeviceController


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return config-entry routing diagnostics without source credentials."""
    controller: UnifiedDeviceController = entry.runtime_data
    return {
        "entry": {
            "title": entry.title,
            "version": entry.version,
        },
        "runtime": controller.diagnostics(),
    }
