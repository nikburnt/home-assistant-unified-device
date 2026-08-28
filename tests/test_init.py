"""Integration setup tests for Unified Device."""

from datetime import timedelta

from homeassistant.components.event import (
    ATTR_EVENT_TYPE,
    ATTR_EVENT_TYPES,
    ATTR_MULTI_PRESS_COUNT,
    EventDeviceClass,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    EntityCategory,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.unified_device.const import (
    CONF_COMPONENTS,
    CONF_DEVICE_UID,
    CONF_SOURCE_DEVICES,
    DOMAIN,
)
from custom_components.unified_device.models import ComponentConfig


async def test_setup_exposes_public_switch_and_diagnostics(
    hass: HomeAssistant,
) -> None:
    """A config entry creates one logical device without mutating its sources."""
    source_config = MockConfigEntry(domain="test", title="Sources")
    source_config.add_to_hass(hass)
    registry = er.async_get(hass)
    primary = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "primary",
        config_entry=source_config,
        suggested_object_id="primary",
    )
    fallback = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "fallback",
        config_entry=source_config,
        suggested_object_id="fallback",
    )
    hass.states.async_set(primary.entity_id, STATE_OFF)
    hass.states.async_set(fallback.entity_id, STATE_ON)
    await hass.async_block_till_done()

    component = ComponentConfig(
        component_id="relay",
        name="Relay",
        domain=Platform.SWITCH,
        source_entry_ids=(primary.id, fallback.id),
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test Device",
        data={
            CONF_DEVICE_UID: "test-device",
            CONF_SOURCE_DEVICES: ["native", "matter"],
            CONF_COMPONENTS: [component.as_dict()],
        },
        options={},
        version=1,
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    public_entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    by_unique_id = {item.unique_id: item.entity_id for item in public_entries}
    relay_id = by_unique_id["test-device_relay"]
    problem_id = by_unique_id["test-device_routing_problem"]
    status_id = by_unique_id["test-device_routing_status"]
    verbose_id = by_unique_id["test-device_verbose_logging"]
    assert hass.states.get(relay_id).state == STATE_OFF
    assert hass.states.get(problem_id).state == STATE_OFF
    assert hass.states.get(status_id).state == "primary"
    assert hass.states.get(verbose_id).state == STATE_OFF
    verbose_entry = registry.async_get(verbose_id)
    relay_entry = registry.async_get(relay_id)
    assert verbose_entry is not None
    assert relay_entry is not None
    assert verbose_entry.entity_category is EntityCategory.CONFIG
    assert verbose_entry.device_id == relay_entry.device_id

    await hass.services.async_call(
        Platform.SWITCH,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: verbose_id},
        blocking=True,
    )
    assert entry.runtime_data.verbose_logging_enabled
    assert hass.states.get(verbose_id).state == STATE_ON

    hass.states.async_set(primary.entity_id, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert hass.states.get(relay_id).state == STATE_ON
    assert hass.states.get(problem_id).state == STATE_ON
    assert hass.states.get(status_id).state == "failover"

    assert registry.async_get(primary.id).entity_id == "switch.primary"
    assert registry.async_get(fallback.id).entity_id == "switch.fallback"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.verbose_logging_enabled
    assert hass.states.get(verbose_id).state == STATE_ON
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_setup_survives_when_all_source_entities_were_removed(
    hass: HomeAssistant,
) -> None:
    """A deleted source set leaves the logical entity unavailable, not unloaded."""
    component = ComponentConfig(
        component_id="missing-relay",
        name="Relay",
        domain=Platform.SWITCH,
        source_entry_ids=("missing-primary", "missing-fallback"),
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Missing Sources",
        data={
            CONF_DEVICE_UID: "missing-device",
            CONF_SOURCE_DEVICES: ["native", "matter"],
            CONF_COMPONENTS: [component.as_dict()],
        },
        options={},
        version=1,
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    registry = er.async_get(hass)
    public_entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    relay = next(
        item
        for item in public_entries
        if item.unique_id == "missing-device_missing-relay"
    )
    assert hass.states.get(relay.entity_id).state == STATE_UNAVAILABLE


async def test_event_forwards_new_reports_without_replaying_old_state(
    hass: HomeAssistant,
) -> None:
    """Only fresh events from the active source reach the logical event."""
    source_config = MockConfigEntry(domain="test", title="Sources")
    source_config.add_to_hass(hass)
    registry = er.async_get(hass)
    event_types = ["press_end", "multi_press_end"]
    source = registry.async_get_or_create(
        Platform.EVENT,
        "test",
        "button-1",
        config_entry=source_config,
        suggested_object_id="source_button_1",
        original_device_class=EventDeviceClass.BUTTON,
        capabilities={ATTR_EVENT_TYPES: event_types},
    )
    old_event = dt_util.utcnow() - timedelta(minutes=5)
    hass.states.async_set(
        source.entity_id,
        old_event.isoformat(timespec="milliseconds"),
        {ATTR_EVENT_TYPE: "press_end", ATTR_EVENT_TYPES: event_types},
    )
    await hass.async_block_till_done()

    component = ComponentConfig(
        component_id="button-1",
        name="Button 1",
        domain=Platform.EVENT,
        source_entry_ids=(source.id,),
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test Button",
        data={
            CONF_DEVICE_UID: "event-device",
            CONF_SOURCE_DEVICES: ["sonoff", "matter"],
            CONF_COMPONENTS: [component.as_dict()],
        },
        options={},
        version=1,
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    public_entry = next(
        item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id == "event-device_button-1"
    )
    assert public_entry.original_device_class == EventDeviceClass.BUTTON
    assert public_entry.capabilities == {ATTR_EVENT_TYPES: event_types}
    assert hass.states.get(public_entry.entity_id).state == "unknown"

    first_event = dt_util.utcnow()
    hass.states.async_set(
        source.entity_id,
        first_event.isoformat(timespec="milliseconds"),
        {ATTR_EVENT_TYPE: "press_end", ATTR_EVENT_TYPES: event_types},
    )
    await hass.async_block_till_done()
    public_state = hass.states.get(public_entry.entity_id)
    assert public_state.attributes[ATTR_EVENT_TYPE] == "press_end"
    first_public_state = public_state.state

    second_event = first_event + timedelta(milliseconds=1)
    hass.states.async_set(
        source.entity_id,
        second_event.isoformat(timespec="milliseconds"),
        {
            ATTR_EVENT_TYPE: "multi_press_end",
            ATTR_EVENT_TYPES: event_types,
            ATTR_MULTI_PRESS_COUNT: 2,
        },
    )
    await hass.async_block_till_done()
    public_state = hass.states.get(public_entry.entity_id)
    assert public_state.state != first_public_state
    assert public_state.attributes[ATTR_EVENT_TYPE] == "multi_press_end"
    assert public_state.attributes[ATTR_MULTI_PRESS_COUNT] == 2

    second_public_state = public_state.state
    hass.states.async_set(source.entity_id, STATE_UNAVAILABLE)
    hass.states.async_set(
        source.entity_id,
        second_event.isoformat(timespec="milliseconds"),
        {
            ATTR_EVENT_TYPE: "multi_press_end",
            ATTR_EVENT_TYPES: event_types,
            ATTR_MULTI_PRESS_COUNT: 2,
        },
    )
    await hass.async_block_till_done()
    assert hass.states.get(public_entry.entity_id).state == second_public_state


async def test_enum_sensor_combines_options_from_all_sources(
    hass: HomeAssistant,
) -> None:
    """Enum sensor metadata exposes the union of source capabilities."""
    source_config = MockConfigEntry(domain="test", title="Sources")
    source_config.add_to_hass(hass)
    registry = er.async_get(hass)
    primary = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "primary-mode",
        config_entry=source_config,
        suggested_object_id="primary_mode",
        original_device_class="enum",
        capabilities={"options": ["idle", "running"]},
    )
    fallback = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "fallback-mode",
        config_entry=source_config,
        suggested_object_id="fallback_mode",
        original_device_class="enum",
        capabilities={"options": ["idle", "error"]},
    )
    hass.states.async_set(primary.entity_id, "idle", {"options": ["idle", "running"]})
    hass.states.async_set(fallback.entity_id, "idle", {"options": ["idle", "error"]})
    await hass.async_block_till_done()

    component = ComponentConfig(
        component_id="mode",
        name="Mode",
        domain=Platform.SENSOR,
        source_entry_ids=(primary.id, fallback.id),
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test Sensor",
        data={
            CONF_DEVICE_UID: "sensor-device",
            CONF_SOURCE_DEVICES: ["native", "matter"],
            CONF_COMPONENTS: [component.as_dict()],
        },
        options={},
        version=1,
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    public_entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    sensor = next(
        item for item in public_entries if item.unique_id == "sensor-device_mode"
    )
    state = hass.states.get(sensor.entity_id)
    assert state.state == "idle"
    assert state.attributes["options"] == ["idle", "running", "error"]


async def test_uptime_sensor_restores_native_datetime(
    hass: HomeAssistant,
) -> None:
    """Timestamp-like source states are converted back from HA state strings."""
    source_config = MockConfigEntry(domain="test", title="Sources")
    source_config.add_to_hass(hass)
    registry = er.async_get(hass)
    source = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "uptime",
        config_entry=source_config,
        suggested_object_id="source_uptime",
        original_device_class="uptime",
    )
    source_state = "2026-08-15T07:17:09+00:00"
    hass.states.async_set(source.entity_id, source_state)
    await hass.async_block_till_done()

    component = ComponentConfig(
        component_id="uptime",
        name="Uptime",
        domain=Platform.SENSOR,
        source_entry_ids=(source.id,),
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test Uptime",
        data={
            CONF_DEVICE_UID: "uptime-device",
            CONF_SOURCE_DEVICES: ["matter", "fallback"],
            CONF_COMPONENTS: [component.as_dict()],
        },
        options={},
        version=1,
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    public_entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    sensor = next(
        item for item in public_entries if item.unique_id == "uptime-device_uptime"
    )
    assert hass.states.get(sensor.entity_id).state == source_state
