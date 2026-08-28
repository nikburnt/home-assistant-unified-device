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
    CONF_ADD_COMPONENT,
    CONF_ADD_MANUAL_COMPONENTS,
    CONF_COMPONENT_NAME,
    CONF_COMPONENTS,
    CONF_DEVICE_UID,
    CONF_INCLUDE_COMPONENT,
    CONF_SOURCE_DEVICES,
    CONF_SOURCE_ENTITIES,
    DOMAIN,
)


async def _skip_suggestions(hass: HomeAssistant, result: dict) -> dict:
    """Skip every automatic component suggestion."""
    while result["type"] is FlowResultType.FORM and result["step_id"] == "component":
        defaults = result["data_schema"]({})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_INCLUDE_COMPONENT: False,
                CONF_COMPONENT_NAME: defaults[CONF_COMPONENT_NAME],
                CONF_SOURCE_ENTITIES: defaults[CONF_SOURCE_ENTITIES],
            },
        )
    return result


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


async def test_create_manual_component_preserves_source_order(
    hass: HomeAssistant,
) -> None:
    """A manual component supports arbitrary same-domain source grouping."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    native_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "native-manual")},
        name="Native Device",
    )
    matter_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "matter-manual")},
        name="Matter Device",
    )
    registry = er.async_get(hass)
    native = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "native-manual",
        config_entry=source_entry,
        device_id=native_device.id,
        suggested_object_id="native_relay",
    )
    matter = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "matter-manual",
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
                CONF_NAME: "Manual Device",
                CONF_SOURCE_DEVICES: [native_device.id, matter_device.id],
                CONF_ADD_MANUAL_COMPONENTS: True,
            },
        )
        result = await _skip_suggestions(hass, result)

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "manual_component"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_ADD_COMPONENT: True,
                CONF_COMPONENT_NAME: "Relay",
                CONF_SOURCE_ENTITIES: [native.entity_id, matter.entity_id],
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "manual_component"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADD_COMPONENT: False},
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    component = result["data"][CONF_COMPONENTS][0]
    assert component["domain"] == Platform.SWITCH
    assert component["source_entry_ids"] == [native.id, matter.id]


async def test_manual_component_rejects_mixed_domains(hass: HomeAssistant) -> None:
    """One logical component cannot mix entity domains."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    first_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "first-mixed")},
        name="First Device",
    )
    second_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "second-mixed")},
        name="Second Device",
    )
    registry = er.async_get(hass)
    source_switch = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "mixed-switch",
        config_entry=source_entry,
        device_id=first_device.id,
        suggested_object_id="mixed_switch",
    )
    source_sensor = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "mixed-sensor",
        config_entry=source_entry,
        device_id=second_device.id,
        suggested_object_id="mixed_sensor",
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Mixed Device",
            CONF_SOURCE_DEVICES: [first_device.id, second_device.id],
            CONF_ADD_MANUAL_COMPONENTS: True,
        },
    )
    result = await _skip_suggestions(hass, result)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_ADD_COMPONENT: True,
            CONF_COMPONENT_NAME: "Invalid",
            CONF_SOURCE_ENTITIES: [
                source_switch.entity_id,
                source_sensor.entity_id,
            ],
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "manual_component"
    assert result["errors"] == {CONF_SOURCE_ENTITIES: "single_domain_required"}


async def test_reconfigure_preserves_manually_split_components(
    hass: HomeAssistant,
) -> None:
    """Automatic discovery cannot collapse existing manual channel groups."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    first_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "first-split")},
        name="First Device",
    )
    second_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "second-split")},
        name="Second Device",
    )
    registry = er.async_get(hass)

    def create_switch(device_id: str, unique_id: str):
        entry = registry.async_get_or_create(
            Platform.SWITCH,
            "test",
            unique_id,
            config_entry=source_entry,
            device_id=device_id,
            suggested_object_id=unique_id,
        )
        registry.async_update_entity(entry.entity_id, name="Relay")
        return entry

    first_light = create_switch(first_device.id, "first-light")
    first_heater = create_switch(first_device.id, "first-heater")
    second_light = create_switch(second_device.id, "second-light")
    second_heater = create_switch(second_device.id, "second-heater")
    components = [
        {
            "component_id": "light-component",
            "name": "Light",
            "domain": Platform.SWITCH,
            "source_entry_ids": [first_light.id, second_light.id],
        },
        {
            "component_id": "heater-component",
            "name": "Heater",
            "domain": Platform.SWITCH,
            "source_entry_ids": [first_heater.id, second_heater.id],
        },
    ]
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Split Device",
        data={
            CONF_DEVICE_UID: "split-device",
            CONF_SOURCE_DEVICES: [first_device.id, second_device.id],
            CONF_COMPONENTS: components,
        },
        options={},
        version=1,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Split Device",
            CONF_SOURCE_DEVICES: [first_device.id, second_device.id],
        },
    )

    for expected_name, expected_sources in (
        ("Light", [first_light.entity_id, second_light.entity_id]),
        ("Heater", [first_heater.entity_id, second_heater.entity_id]),
    ):
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "component"
        defaults = result["data_schema"]({})
        assert defaults[CONF_COMPONENT_NAME] == expected_name
        assert defaults[CONF_SOURCE_ENTITIES] == expected_sources
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], defaults
        )

    assert result["type"] is FlowResultType.ABORT
    assert [item["component_id"] for item in entry.data[CONF_COMPONENTS]] == [
        "light-component",
        "heater-component",
    ]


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
