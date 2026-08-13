"""Select platform for Unified Device."""

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_OPTION, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import UnifiedDeviceController
from .entity import UnifiedComponentEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up unified selects."""
    controller: UnifiedDeviceController = entry.runtime_data
    async_add_entities(
        UnifiedSelect(entry, controller, runtime.config)
        for runtime in controller.components.values()
        if runtime.config.domain == Platform.SELECT
    )


class UnifiedSelect(UnifiedComponentEntity, SelectEntity):
    """Select whose options are the union of its sources."""

    @property
    def current_option(self) -> str | None:
        """Return the authoritative selected option."""
        state = self.source_state
        return state.state if state is not None else None

    @property
    def options(self) -> list[str]:
        """Return all options supported by at least one source."""
        options: list[str] = []
        for _, state in self.source_states():
            if state is None:
                continue
            for option in state.attributes.get("options", []):
                if option not in options:
                    options.append(option)
        return options

    async def async_select_option(self, option: str) -> None:
        """Select an option through one source supporting it."""
        await self.async_route_action(
            "select_option",
            {ATTR_OPTION: option},
            expected_state=lambda state: state.state == option,
            source_predicate=lambda _source, state: (
                option in state.attributes.get("options", [])
            ),
        )
