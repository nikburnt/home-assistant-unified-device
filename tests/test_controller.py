"""Tests for Unified Device routing."""

from __future__ import annotations

import asyncio
import logging

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    Platform,
)
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.unified_device import controller as controller_module
from custom_components.unified_device.const import (
    CONF_COMPONENTS,
    CONF_CONFIRM_TIMEOUT,
    CONF_DEVICE_UID,
    CONF_SOURCE_DEVICES,
    RoutingStatus,
)
from custom_components.unified_device.controller import UnifiedDeviceController
from custom_components.unified_device.models import ComponentConfig

PRIMARY = "switch.primary"
FALLBACK = "switch.fallback"
COMPONENT_ID = "relay"


def make_entry(
    source_ids: list[str],
    *,
    confirm_timeout: float = 0.05,
    domain: Platform = Platform.SWITCH,
) -> ConfigEntry:
    """Create one-switch unified device config entry."""
    component = ComponentConfig(
        component_id=COMPONENT_ID,
        name="Relay",
        domain=domain,
        source_entry_ids=tuple(source_ids),
    )
    return MockConfigEntry(
        domain="unified_device",
        title="Test Device",
        data={
            CONF_DEVICE_UID: "device-uid",
            CONF_SOURCE_DEVICES: ["native", "matter"],
            CONF_COMPONENTS: [component.as_dict()],
        },
        options={CONF_CONFIRM_TIMEOUT: confirm_timeout},
        version=1,
    )


def test_verbose_logging_is_scoped_to_one_controller(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Only the enabled device promotes detailed messages to the normal log."""
    enabled = UnifiedDeviceController(hass, make_entry(["primary", "fallback"]))
    disabled = UnifiedDeviceController(hass, make_entry(["primary", "fallback"]))
    caplog.set_level(logging.INFO, logger=controller_module.__name__)

    enabled.async_set_verbose_logging(True)
    caplog.clear()
    enabled._log_verbose("enabled device detail")
    disabled._log_verbose("disabled device detail")

    assert "enabled device detail" in caplog.text
    assert "disabled device detail" not in caplog.text
    assert enabled.diagnostics()["verbose_logging_enabled"]
    assert not disabled.diagnostics()["verbose_logging_enabled"]


def register_sources(hass: HomeAssistant) -> tuple[str, str]:
    """Register two stable source entity entries."""
    source_config = MockConfigEntry(domain="test", title="Sources")
    source_config.add_to_hass(hass)
    registry = er.async_get(hass)
    primary = registry.async_get_or_create(
        "switch",
        "test",
        "primary",
        config_entry=source_config,
        suggested_object_id="primary",
    )
    fallback = registry.async_get_or_create(
        "switch",
        "test",
        "fallback",
        config_entry=source_config,
        suggested_object_id="fallback",
    )
    assert primary.entity_id == PRIMARY
    assert fallback.entity_id == FALLBACK
    return primary.id, fallback.id


async def start_controller(
    hass: HomeAssistant, *, confirm_timeout: float = 0.05
) -> UnifiedDeviceController:
    """Start a controller with both source switches off."""
    source_ids = register_sources(hass)
    hass.states.async_set(PRIMARY, STATE_OFF)
    hass.states.async_set(FALLBACK, STATE_OFF)
    await hass.async_block_till_done()
    controller = UnifiedDeviceController(
        hass, make_entry(list(source_ids), confirm_timeout=confirm_timeout)
    )
    await controller.async_start()
    return controller


async def test_unavailable_primary_fails_over_and_recovers(
    hass: HomeAssistant,
) -> None:
    """A valid primary report restores priority after unavailable."""
    controller = await start_controller(hass)

    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert controller.active_source(COMPONENT_ID).entity_id == FALLBACK
    assert controller.routing_status is RoutingStatus.FAILOVER

    hass.states.async_set(PRIMARY, STATE_OFF)
    await hass.async_block_till_done()
    assert controller.active_source(COMPONENT_ID).entity_id == PRIMARY
    assert controller.routing_status is RoutingStatus.PRIMARY
    await controller.async_stop()


async def test_same_state_report_recovers_but_conflict_keeps_fallback(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """state_reported catches recovery without prematurely publishing conflict."""
    controller = await start_controller(hass)
    calls: list[str] = []

    async def turn_on(call: ServiceCall) -> None:
        entity_id = call.data[ATTR_ENTITY_ID]
        calls.append(entity_id)
        if entity_id == FALLBACK:
            hass.states.async_set(FALLBACK, STATE_ON)

    hass.services.async_register("switch", "turn_on", turn_on)
    await controller.async_command(
        COMPONENT_ID,
        "turn_on",
        expected_state=lambda state: state.state == STATE_ON,
    )
    assert calls == [PRIMARY, FALLBACK]
    assert controller.active_source(COMPONENT_ID).entity_id == FALLBACK

    with caplog.at_level(logging.WARNING):
        hass.states.async_set(PRIMARY, STATE_OFF)
        await hass.async_block_till_done()
        hass.states.async_set(PRIMARY, STATE_OFF)
        await hass.async_block_till_done()

    runtime = controller.components[COMPONENT_ID]
    assert runtime.sources[0].degraded_reason is None
    assert runtime.conflict_indexes == {0}
    assert controller.active_source(COMPONENT_ID).entity_id == FALLBACK
    assert sum("source conflict" in record.message for record in caplog.records) == 1

    hass.states.async_set(PRIMARY, STATE_ON)
    await hass.async_block_till_done()
    assert controller.active_source(COMPONENT_ID).entity_id == PRIMARY
    assert runtime.conflict_indexes == set()
    await controller.async_stop()


async def test_active_fallback_report_restores_agreeing_primary(
    hass: HomeAssistant,
) -> None:
    """Agreement caused by a fallback report restores the primary immediately."""
    controller = await start_controller(hass)

    hass.states.async_set(PRIMARY, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    hass.states.async_set(PRIMARY, STATE_ON)
    await hass.async_block_till_done()

    runtime = controller.components[COMPONENT_ID]
    assert controller.active_source(COMPONENT_ID).entity_id == FALLBACK
    assert runtime.conflict_indexes == {0}

    hass.states.async_set(FALLBACK, STATE_ON)
    await hass.async_block_till_done()

    assert controller.active_source(COMPONENT_ID).entity_id == PRIMARY
    assert runtime.conflict_indexes == set()
    assert controller.routing_status is RoutingStatus.PRIMARY
    await controller.async_stop()


async def test_operation_error_does_not_fail_over(hass: HomeAssistant) -> None:
    """A functional Home Assistant error fails only the requested operation."""
    controller = await start_controller(hass)
    calls: list[str] = []

    async def turn_on(call: ServiceCall) -> None:
        calls.append(call.data[ATTR_ENTITY_ID])
        raise HomeAssistantError("Firmware server unavailable")

    hass.services.async_register("switch", "turn_on", turn_on)
    with pytest.raises(HomeAssistantError, match="Firmware server unavailable"):
        await controller.async_command(COMPONENT_ID, "turn_on")

    assert calls == [PRIMARY]
    assert controller.components[COMPONENT_ID].sources[0].degraded_reason is None
    assert controller.active_source(COMPONENT_ID).entity_id == PRIMARY
    await controller.async_stop()


async def test_explicit_connection_error_uses_fallback(hass: HomeAssistant) -> None:
    """An explicit communication failure degrades only that source."""
    controller = await start_controller(hass)
    calls: list[str] = []

    async def turn_on(call: ServiceCall) -> None:
        entity_id = call.data[ATTR_ENTITY_ID]
        calls.append(entity_id)
        if entity_id == PRIMARY:
            raise ConnectionError("offline")
        hass.states.async_set(FALLBACK, STATE_ON)

    hass.services.async_register("switch", "turn_on", turn_on)
    await controller.async_command(
        COMPONENT_ID,
        "turn_on",
        expected_state=lambda state: state.state == STATE_ON,
    )

    assert calls == [PRIMARY, FALLBACK]
    assert controller.components[COMPONENT_ID].sources[0].degraded_reason == (
        "communication_error"
    )
    assert controller.active_source(COMPONENT_ID).entity_id == FALLBACK
    await controller.async_stop()


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("aioshelly.exceptions", "DeviceConnectionError"),
        ("matter_server.common.errors", "NodeNotResolving"),
    ],
)
async def test_wrapped_integration_connection_error_uses_fallback(
    hass: HomeAssistant, module: str, name: str
) -> None:
    """Known Shelly and Matter communication causes survive HA wrapping."""
    controller = await start_controller(hass)
    calls: list[str] = []
    cause_type = type(name, (Exception,), {"__module__": module})

    async def turn_on(call: ServiceCall) -> None:
        entity_id = call.data[ATTR_ENTITY_ID]
        calls.append(entity_id)
        if entity_id == PRIMARY:
            try:
                raise cause_type("offline")
            except Exception as err:
                raise HomeAssistantError("Source communication failed") from err
        hass.states.async_set(FALLBACK, STATE_ON)

    hass.services.async_register("switch", "turn_on", turn_on)
    await controller.async_command(
        COMPONENT_ID,
        "turn_on",
        expected_state=lambda state: state.state == STATE_ON,
    )

    assert calls == [PRIMARY, FALLBACK]
    assert controller.components[COMPONENT_ID].sources[0].degraded_reason == (
        "communication_error"
    )
    assert controller.active_source(COMPONENT_ID).entity_id == FALLBACK
    await controller.async_stop()


async def test_wrapped_functional_error_does_not_fail_over(
    hass: HomeAssistant,
) -> None:
    """A Matter update failure remains an operation error, not source failure."""
    controller = await start_controller(hass)
    calls: list[str] = []
    update_error = type(
        "UpdateError", (Exception,), {"__module__": "matter_server.common.errors"}
    )

    async def turn_on(call: ServiceCall) -> None:
        calls.append(call.data[ATTR_ENTITY_ID])
        try:
            raise update_error("Firmware server unavailable")
        except Exception as err:
            raise HomeAssistantError("Update failed") from err

    hass.services.async_register("switch", "turn_on", turn_on)
    with pytest.raises(HomeAssistantError, match="Update failed"):
        await controller.async_command(COMPONENT_ID, "turn_on")

    assert calls == [PRIMARY]
    assert controller.components[COMPONENT_ID].sources[0].degraded_reason is None
    assert controller.active_source(COMPONENT_ID).entity_id == PRIMARY
    await controller.async_stop()


async def test_update_timeout_does_not_mark_device_unhealthy(
    hass: HomeAssistant,
) -> None:
    """A generic update timeout may be an Internet failure, not a device failure."""
    source_config = MockConfigEntry(domain="test", title="Update Sources")
    source_config.add_to_hass(hass)
    registry = er.async_get(hass)
    primary = registry.async_get_or_create(
        Platform.UPDATE,
        "test",
        "primary-update",
        config_entry=source_config,
        suggested_object_id="primary_update",
    )
    fallback = registry.async_get_or_create(
        Platform.UPDATE,
        "test",
        "fallback-update",
        config_entry=source_config,
        suggested_object_id="fallback_update",
    )
    hass.states.async_set(primary.entity_id, STATE_ON)
    hass.states.async_set(fallback.entity_id, STATE_ON)
    await hass.async_block_till_done()
    controller = UnifiedDeviceController(
        hass,
        make_entry([primary.id, fallback.id], domain=Platform.UPDATE),
    )
    await controller.async_start()
    calls: list[str] = []

    async def install(call: ServiceCall) -> None:
        calls.append(call.data[ATTR_ENTITY_ID])
        raise TimeoutError("Firmware catalog timeout")

    hass.services.async_register(Platform.UPDATE, "install", install)
    with pytest.raises(HomeAssistantError, match="Firmware catalog timeout"):
        await controller.async_command(COMPONENT_ID, "install")

    assert calls == [primary.entity_id]
    assert controller.components[COMPONENT_ID].sources[0].degraded_reason is None
    assert controller.active_source(COMPONENT_ID).entity_id == primary.entity_id
    await controller.async_stop()


async def test_registry_rename_keeps_stable_source_reference(
    hass: HomeAssistant,
) -> None:
    """Entity ID changes are resolved from the stored registry entry UUID."""
    controller = await start_controller(hass)
    registry = er.async_get(hass)

    registry.async_update_entity(PRIMARY, new_entity_id="switch.renamed_primary")
    hass.states.async_remove(PRIMARY)
    hass.states.async_set("switch.renamed_primary", STATE_OFF)
    await asyncio.sleep(0)
    await hass.async_block_till_done()

    assert controller.components[COMPONENT_ID].sources[0].entity_id == (
        "switch.renamed_primary"
    )
    assert controller.active_source(COMPONENT_ID).entity_id == (
        "switch.renamed_primary"
    )
    await controller.async_stop()
