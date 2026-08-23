"""Tests for the Unified Device config flow."""

from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.const import CONF_NAME, STATE_OFF, Platform
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.unified_device.const import (
    CONF_COMPONENT_NAME,
    CONF_COMPONENTS,
    CONF_DEVICE_UID,
    CONF_INCLUDE_COMPONENT,
    CONF_SOURCE_DEVICES,
    CONF_SOURCE_ENTITIES,
    DOMAIN,
)


async def test_create_entry_preserves_source_order(hass: HomeAssistant) -> None:
    """The reviewed entity order becomes route priority."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    native_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "native")},
        name="Native Device",
    )
    matter_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "matter")},
        name="Matter Device",
    )
    registry = er.async_get(hass)
    native = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "native",
        config_entry=source_entry,
        device_id=native_device.id,
        suggested_object_id="native_relay",
    )
    matter = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "matter",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="matter_relay",
    )

    with patch("custom_components.unified_device.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_NAME: "Test Outlet",
                CONF_SOURCE_DEVICES: [native_device.id, matter_device.id],
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "component"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_INCLUDE_COMPONENT: True,
                CONF_COMPONENT_NAME: "Outlet",
                CONF_SOURCE_ENTITIES: [native.entity_id, matter.entity_id],
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test Outlet"
    component = result["data"][CONF_COMPONENTS][0]
    assert component["source_entry_ids"] == [native.id, matter.id]


async def test_reconfigure_reloads_entry_once(hass: HomeAssistant) -> None:
    """The update listener is the only code path that schedules a reload."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    native_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "native")},
        name="Native Device",
    )
    matter_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "matter")},
        name="Matter Device",
    )
    registry = er.async_get(hass)
    native = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "native",
        config_entry=source_entry,
        device_id=native_device.id,
        suggested_object_id="native_relay",
    )
    matter = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "matter",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="matter_relay",
    )
    hass.states.async_set(native.entity_id, STATE_OFF)
    hass.states.async_set(matter.entity_id, STATE_OFF)
    await hass.async_block_till_done()

    component = {
        "component_id": "relay",
        "name": "Outlet",
        "domain": Platform.SWITCH,
        "source_entry_ids": [native.id, matter.id],
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test Outlet",
        data={
            CONF_DEVICE_UID: "test-outlet",
            CONF_SOURCE_DEVICES: [native_device.id, matter_device.id],
            CONF_COMPONENTS: [component],
        },
        options={},
        version=1,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    reload_entry = AsyncMock(return_value=True)
    with patch.object(hass.config_entries, "async_reload", reload_entry):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": SOURCE_RECONFIGURE,
                "entry_id": entry.entry_id,
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_NAME: "Renamed Outlet",
                CONF_SOURCE_DEVICES: [native_device.id, matter_device.id],
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "component"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_INCLUDE_COMPONENT: True,
                CONF_COMPONENT_NAME: "Outlet",
                CONF_SOURCE_ENTITIES: [native.entity_id, matter.entity_id],
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.title == "Renamed Outlet"
    reload_entry.assert_awaited_once_with(entry.entry_id)
