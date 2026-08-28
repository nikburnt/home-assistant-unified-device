"""Config flow for Unified Device."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.const import CONF_NAME, Platform
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    BooleanSelector,
    DeviceSelector,
    DeviceSelectorConfig,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .const import (
    CONF_ADD_COMPONENT,
    CONF_ADD_MANUAL_COMPONENTS,
    CONF_COMPONENT_NAME,
    CONF_COMPONENTS,
    CONF_CONFIRM_TIMEOUT,
    CONF_DEVICE_UID,
    CONF_INCLUDE_COMPONENT,
    CONF_SOURCE_DEVICES,
    CONF_SOURCE_ENTITIES,
    DEFAULT_CONFIRM_TIMEOUT,
    DOMAIN,
)
from .discovery import (
    SuggestedComponent,
    enabled_entries_for_devices,
    suggest_components,
)
from .models import ComponentConfig


@dataclass(slots=True)
class _ComponentDraft:
    """One component being reviewed in the config flow."""

    suggestion: SuggestedComponent
    allowed_entity_ids: tuple[str, ...]
    component_id: str
    default_name: str
    default_entity_ids: tuple[str, ...]


class UnifiedDeviceConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure a unified device."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize flow state."""
        self._name = ""
        self._source_devices: list[str] = []
        self._device_uid = ""
        self._add_manual_components = False
        self._drafts: list[_ComponentDraft] = []
        self._draft_index = 0
        self._reviewed: list[ComponentConfig] = []
        self._used_entity_ids: set[str] = set()
        self._reconfigure_entry: config_entries.ConfigEntry | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select source devices."""
        errors: dict[str, str] = {}
        if user_input is not None:
            source_devices = list(dict.fromkeys(user_input[CONF_SOURCE_DEVICES]))
            if len(source_devices) < 2:
                errors[CONF_SOURCE_DEVICES] = "two_devices_required"
            elif not self._devices_exist(source_devices):
                errors[CONF_SOURCE_DEVICES] = "device_not_found"
            elif self._devices_already_configured(source_devices):
                errors[CONF_SOURCE_DEVICES] = "device_already_configured"
            else:
                self._name = user_input[CONF_NAME]
                self._source_devices = source_devices
                self._device_uid = uuid4().hex
                self._add_manual_components = user_input.get(
                    CONF_ADD_MANUAL_COMPONENTS, False
                )
                self._prepare_drafts()
                if not self._drafts:
                    errors[CONF_SOURCE_DEVICES] = "no_supported_entities"
                else:
                    return await self.async_step_component()

        return self.async_show_form(
            step_id="user",
            data_schema=self._device_schema(user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure source devices and logical components."""
        entry = self._get_reconfigure_entry()
        self._reconfigure_entry = entry
        errors: dict[str, str] = {}
        if user_input is not None:
            source_devices = list(dict.fromkeys(user_input[CONF_SOURCE_DEVICES]))
            if len(source_devices) < 2:
                errors[CONF_SOURCE_DEVICES] = "two_devices_required"
            elif not self._devices_exist(source_devices):
                errors[CONF_SOURCE_DEVICES] = "device_not_found"
            elif self._devices_already_configured(source_devices, entry.entry_id):
                errors[CONF_SOURCE_DEVICES] = "device_already_configured"
            else:
                self._name = user_input[CONF_NAME]
                self._source_devices = source_devices
                self._device_uid = entry.data[CONF_DEVICE_UID]
                self._add_manual_components = user_input.get(
                    CONF_ADD_MANUAL_COMPONENTS, False
                )
                self._prepare_drafts(entry)
                if not self._drafts:
                    errors[CONF_SOURCE_DEVICES] = "no_supported_entities"
                else:
                    return await self.async_step_component()

        defaults = {
            CONF_NAME: entry.title,
            CONF_SOURCE_DEVICES: entry.data[CONF_SOURCE_DEVICES],
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._device_schema(user_input or defaults),
            errors=errors,
        )

    async def async_step_component(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Review one suggested logical component."""
        draft = self._drafts[self._draft_index]
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_INCLUDE_COMPONENT]:
                source_entity_ids = list(user_input[CONF_SOURCE_ENTITIES])
                if not source_entity_ids:
                    errors[CONF_SOURCE_ENTITIES] = "source_required"
                elif len(source_entity_ids) != len(set(source_entity_ids)):
                    errors[CONF_SOURCE_ENTITIES] = "duplicate_source"
                elif any(
                    entity_id not in draft.allowed_entity_ids
                    for entity_id in source_entity_ids
                ):
                    errors[CONF_SOURCE_ENTITIES] = "invalid_source"
                elif self._used_entity_ids.intersection(source_entity_ids):
                    errors[CONF_SOURCE_ENTITIES] = "source_already_used"
                else:
                    registry = er.async_get(self.hass)
                    entries = [
                        registry.async_get(entity_id) for entity_id in source_entity_ids
                    ]
                    if any(entry is None or entry.disabled_by for entry in entries):
                        errors[CONF_SOURCE_ENTITIES] = "source_unavailable"
                    else:
                        self._reviewed.append(
                            ComponentConfig(
                                component_id=draft.component_id,
                                name=user_input[CONF_COMPONENT_NAME],
                                domain=draft.suggestion.domain,
                                source_entry_ids=tuple(
                                    entry.id for entry in entries if entry
                                ),
                            )
                        )
                        self._used_entity_ids.update(source_entity_ids)

            if not errors:
                self._draft_index += 1
                if self._draft_index < len(self._drafts):
                    return await self.async_step_component()
                if self._add_manual_components:
                    return await self.async_step_manual_component()
                if not self._reviewed:
                    self._draft_index -= 1
                    errors["base"] = "component_required"
                else:
                    return self._finish_flow()

        defaults = user_input or {
            CONF_INCLUDE_COMPONENT: True,
            CONF_COMPONENT_NAME: draft.default_name,
            CONF_SOURCE_ENTITIES: list(draft.default_entity_ids),
        }
        return self.async_show_form(
            step_id="component",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_INCLUDE_COMPONENT,
                        default=defaults[CONF_INCLUDE_COMPONENT],
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_COMPONENT_NAME,
                        default=defaults[CONF_COMPONENT_NAME],
                    ): TextSelector(),
                    vol.Required(
                        CONF_SOURCE_ENTITIES,
                        default=defaults[CONF_SOURCE_ENTITIES],
                    ): EntitySelector(
                        EntitySelectorConfig(
                            include_entities=list(draft.allowed_entity_ids),
                            multiple=True,
                            reorder=True,
                        )
                    ),
                }
            ),
            errors=errors,
            description_placeholders={
                "component": draft.suggestion.name,
                "domain": draft.suggestion.domain,
                "current": str(self._draft_index + 1),
                "total": str(len(self._drafts)),
            },
        )

    async def async_step_manual_component(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add an arbitrary same-domain logical component."""
        entries_by_device = enabled_entries_for_devices(self.hass, self._source_devices)
        allowed_entity_ids = tuple(
            entry.entity_id
            for device_id in self._source_devices
            for entry in entries_by_device[device_id]
            if entry.entity_id not in self._used_entity_ids
        )
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input[CONF_ADD_COMPONENT]:
                if self._reviewed:
                    return self._finish_flow()
                errors["base"] = "component_required"
            else:
                name = str(user_input.get(CONF_COMPONENT_NAME, "")).strip()
                source_entity_ids = list(user_input.get(CONF_SOURCE_ENTITIES, []))
                if not name:
                    errors[CONF_COMPONENT_NAME] = "component_name_required"
                elif not source_entity_ids:
                    errors[CONF_SOURCE_ENTITIES] = "source_required"
                elif len(source_entity_ids) != len(set(source_entity_ids)):
                    errors[CONF_SOURCE_ENTITIES] = "duplicate_source"
                elif self._used_entity_ids.intersection(source_entity_ids):
                    errors[CONF_SOURCE_ENTITIES] = "source_already_used"
                elif any(
                    entity_id not in allowed_entity_ids
                    for entity_id in source_entity_ids
                ):
                    errors[CONF_SOURCE_ENTITIES] = "invalid_source"
                else:
                    registry = er.async_get(self.hass)
                    entries = [
                        registry.async_get(entity_id) for entity_id in source_entity_ids
                    ]
                    if any(entry is None or entry.disabled_by for entry in entries):
                        errors[CONF_SOURCE_ENTITIES] = "source_unavailable"
                    elif len({entry.domain for entry in entries if entry}) != 1:
                        errors[CONF_SOURCE_ENTITIES] = "single_domain_required"
                    else:
                        domain = Platform(
                            next(entry.domain for entry in entries if entry)
                        )
                        self._reviewed.append(
                            ComponentConfig(
                                component_id=uuid4().hex,
                                name=name,
                                domain=domain,
                                source_entry_ids=tuple(
                                    entry.id for entry in entries if entry
                                ),
                            )
                        )
                        self._used_entity_ids.update(source_entity_ids)
                        return await self.async_step_manual_component()

        defaults = user_input or {
            CONF_ADD_COMPONENT: True,
            CONF_COMPONENT_NAME: "",
            CONF_SOURCE_ENTITIES: [],
        }
        return self.async_show_form(
            step_id="manual_component",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ADD_COMPONENT,
                        default=defaults[CONF_ADD_COMPONENT],
                    ): BooleanSelector(),
                    vol.Optional(
                        CONF_COMPONENT_NAME,
                        default=defaults.get(CONF_COMPONENT_NAME, ""),
                    ): TextSelector(),
                    vol.Optional(
                        CONF_SOURCE_ENTITIES,
                        default=defaults.get(CONF_SOURCE_ENTITIES, []),
                    ): EntitySelector(
                        EntitySelectorConfig(
                            include_entities=list(allowed_entity_ids),
                            multiple=True,
                            reorder=True,
                        )
                    ),
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the options flow."""
        return UnifiedDeviceOptionsFlow()

    def _device_schema(self, defaults: dict[str, Any] | None) -> vol.Schema:
        """Build the source-device form schema."""
        defaults = defaults or {}
        return vol.Schema(
            {
                vol.Required(
                    CONF_NAME, default=defaults.get(CONF_NAME, "Unified Device")
                ): TextSelector(),
                vol.Required(
                    CONF_SOURCE_DEVICES,
                    default=defaults.get(CONF_SOURCE_DEVICES, []),
                ): DeviceSelector(DeviceSelectorConfig(multiple=True)),
                vol.Required(
                    CONF_ADD_MANUAL_COMPONENTS,
                    default=defaults.get(CONF_ADD_MANUAL_COMPONENTS, False),
                ): BooleanSelector(),
            }
        )

    def _prepare_drafts(
        self, existing_entry: config_entries.ConfigEntry | None = None
    ) -> None:
        """Prepare review drafts and preserve component IDs on reconfigure."""
        suggestions = suggest_components(self.hass, self._source_devices)
        entries_by_device = enabled_entries_for_devices(self.hass, self._source_devices)
        allowed_by_domain: dict[Platform, tuple[str, ...]] = {}
        for domain in Platform:
            allowed = tuple(
                entry.entity_id
                for device_id in self._source_devices
                for entry in entries_by_device[device_id]
                if entry.domain == domain
            )
            if allowed:
                allowed_by_domain[domain] = allowed

        existing_components = (
            [
                ComponentConfig.from_dict(item)
                for item in existing_entry.data[CONF_COMPONENTS]
            ]
            if existing_entry
            else []
        )
        registry = er.async_get(self.hass)
        drafts: list[_ComponentDraft] = []
        claimed_existing_ids: set[str] = set()
        for existing in existing_components:
            allowed_entity_ids = allowed_by_domain.get(existing.domain, ())
            default_entity_ids = tuple(
                entry.entity_id
                for source_id in existing.source_entry_ids
                if (entry := registry.async_get(source_id)) is not None
                and not entry.disabled_by
                and entry.entity_id in allowed_entity_ids
            )
            claimed_existing_ids.update(default_entity_ids)
            drafts.append(
                _ComponentDraft(
                    suggestion=SuggestedComponent(
                        name=existing.name,
                        domain=existing.domain,
                        entity_ids=default_entity_ids,
                    ),
                    allowed_entity_ids=allowed_entity_ids,
                    component_id=existing.component_id,
                    default_name=existing.name,
                    default_entity_ids=default_entity_ids,
                )
            )

        for suggestion in suggestions:
            default_entity_ids = tuple(
                entity_id
                for entity_id in suggestion.entity_ids
                if entity_id not in claimed_existing_ids
            )
            if not default_entity_ids:
                continue
            drafts.append(
                _ComponentDraft(
                    suggestion=suggestion,
                    allowed_entity_ids=allowed_by_domain[suggestion.domain],
                    component_id=uuid4().hex,
                    default_name=suggestion.name,
                    default_entity_ids=default_entity_ids,
                )
            )

        self._drafts = drafts
        self._draft_index = 0
        self._reviewed = []
        self._used_entity_ids = set()

    def _finish_flow(self) -> ConfigFlowResult:
        """Create or update the config entry."""
        data = {
            CONF_DEVICE_UID: self._device_uid,
            CONF_SOURCE_DEVICES: self._source_devices,
            CONF_COMPONENTS: [component.as_dict() for component in self._reviewed],
        }
        if self._reconfigure_entry is not None:
            return self.async_update_and_abort(
                self._reconfigure_entry,
                title=self._name,
                data=data,
            )
        return self.async_create_entry(
            title=self._name,
            data=data,
            options={CONF_CONFIRM_TIMEOUT: DEFAULT_CONFIRM_TIMEOUT},
        )

    def _devices_exist(self, device_ids: list[str]) -> bool:
        """Return whether every selected registry device exists."""
        registry = dr.async_get(self.hass)
        return all(
            registry.async_get(device_id) is not None for device_id in device_ids
        )

    def _devices_already_configured(
        self, device_ids: list[str], current_entry_id: str | None = None
    ) -> bool:
        """Prevent one source device from belonging to two unified devices."""
        selected = set(device_ids)
        return any(
            entry.entry_id != current_entry_id
            and selected.intersection(entry.data.get(CONF_SOURCE_DEVICES, []))
            for entry in self._async_current_entries()
        )


class UnifiedDeviceOptionsFlow(config_entries.OptionsFlow):
    """Configure command confirmation timing."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_CONFIRM_TIMEOUT,
                        default=self.config_entry.options.get(
                            CONF_CONFIRM_TIMEOUT, DEFAULT_CONFIRM_TIMEOUT
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=1,
                            max=30,
                            step=0.5,
                            mode=NumberSelectorMode.BOX,
                        )
                    )
                }
            ),
        )
