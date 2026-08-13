"""Update platform for Unified Device."""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity
from homeassistant.components.update.const import (
    ATTR_AUTO_UPDATE,
    ATTR_BACKUP,
    ATTR_IN_PROGRESS,
    ATTR_INSTALLED_VERSION,
    ATTR_LATEST_VERSION,
    ATTR_RELEASE_SUMMARY,
    ATTR_RELEASE_URL,
    ATTR_TITLE,
    ATTR_UPDATE_PERCENTAGE,
    ATTR_VERSION,
    UpdateEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import UnifiedDeviceController
from .entity import UnifiedComponentEntity

_ROUTABLE_FEATURES = (
    UpdateEntityFeature.INSTALL
    | UpdateEntityFeature.SPECIFIC_VERSION
    | UpdateEntityFeature.PROGRESS
    | UpdateEntityFeature.BACKUP
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up unified updates."""
    controller: UnifiedDeviceController = entry.runtime_data
    async_add_entities(
        UnifiedUpdate(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.UPDATE
    )


class UnifiedUpdate(UnifiedComponentEntity, UpdateEntity):
    """Firmware update routed through one capable source."""

    def __init__(self, entry, controller, component) -> None:
        """Initialize update metadata."""
        super().__init__(entry, controller, component)
        if (source_entry := self.primary_registry_entry()) is None:
            return
        device_class = source_entry.device_class or source_entry.original_device_class
        if device_class:
            try:
                self._attr_device_class = UpdateDeviceClass(device_class)
            except ValueError:
                pass

    @property
    def supported_features(self) -> UpdateEntityFeature:
        """Return the union of safely routable source features."""
        features = UpdateEntityFeature(0)
        for _, state in self.source_states():
            if state is not None:
                features |= UpdateEntityFeature(
                    state.attributes.get("supported_features", 0)
                )
        return features & _ROUTABLE_FEATURES

    @property
    def installed_version(self) -> str | None:
        """Return installed version from the active source."""
        return self._attribute(ATTR_INSTALLED_VERSION)

    @property
    def latest_version(self) -> str | None:
        """Return latest version from the active source."""
        return self._attribute(ATTR_LATEST_VERSION)

    @property
    def release_summary(self) -> str | None:
        """Return release summary from the active source."""
        return self._attribute(ATTR_RELEASE_SUMMARY)

    @property
    def release_url(self) -> str | None:
        """Return release URL from the active source."""
        return self._attribute(ATTR_RELEASE_URL)

    @property
    def title(self) -> str | None:
        """Return update title from the active source."""
        return self._attribute(ATTR_TITLE)

    @property
    def auto_update(self) -> bool:
        """Return auto-update state from the active source."""
        return bool(self._attribute(ATTR_AUTO_UPDATE, False))

    @property
    def in_progress(self) -> bool | None:
        """Return update progress state from the active source."""
        return self._attribute(ATTR_IN_PROGRESS, False)

    @property
    def update_percentage(self) -> int | float | None:
        """Return update percentage from the active source."""
        return self._attribute(ATTR_UPDATE_PERCENTAGE)

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        """Install through one source supporting the full request."""
        data: dict[str, Any] = {ATTR_BACKUP: backup}
        if version is not None:
            data[ATTR_VERSION] = version
        await self.async_route_action(
            "install",
            data,
            source_predicate=lambda _source, state: _supports_install(
                state.attributes.get("supported_features", 0), version, backup
            ),
        )

    async def async_skip(self) -> None:
        """Skip the active update without changing route health on operation error."""
        await self.async_route_action("skip")

    async def async_clear_skipped(self) -> None:
        """Clear skipped version through one healthy source."""
        await self.async_route_action("clear_skipped")

    def _attribute(self, name: str, default=None):
        """Return one active source attribute."""
        state = self.source_state
        return state.attributes.get(name, default) if state else default


def _supports_install(features: int, version: str | None, backup: bool) -> bool:
    """Return whether one source supports the complete install request."""
    supported = UpdateEntityFeature(features)
    return (
        UpdateEntityFeature.INSTALL in supported
        and (version is None or UpdateEntityFeature.SPECIFIC_VERSION in supported)
        and (not backup or UpdateEntityFeature.BACKUP in supported)
    )
