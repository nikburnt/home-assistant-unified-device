"""Tests for source entity discovery."""

from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryDisabler
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.unified_device.discovery import suggest_components


async def test_shelly_and_matter_entities_are_grouped_by_purpose(
    hass: HomeAssistant,
) -> None:
    """Hardware IDs do not prevent native and Matter suggestions from matching."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    native_device = device_registry.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "native")},
        name="Bed Window Outlet (Shelly)",
    )
    matter_device = device_registry.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "matter")},
        name="Bed Window Outlet (Matter)",
    )
    registry = er.async_get(hass)
    native_switch = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "native-switch",
        config_entry=source_entry,
        device_id=native_device.id,
        suggested_object_id="shelly1pmg4_a085e3ca7498",
    )
    matter_switch = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "matter-switch",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="bedroom_bed_window_outlet",
        original_device_class="outlet",
    )
    native_current = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "native-current",
        config_entry=source_entry,
        device_id=native_device.id,
        suggested_object_id="shelly1pmg4_a085e3ca7498_current",
        original_device_class="current",
        unit_of_measurement="A",
    )
    matter_current = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "matter-current",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="bedroom_bed_window_outlet_effective_current",
        original_device_class="current",
        unit_of_measurement="A",
        entity_category=EntityCategory.DIAGNOSTIC,
    )
    native_energy = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "native-energy",
        config_entry=source_entry,
        device_id=native_device.id,
        suggested_object_id="shelly1pmg4_a085e3ca7498_energy",
        original_name="Energy",
        original_device_class="energy",
    )
    matter_energy = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "matter-energy",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="bedroom_bed_window_outlet_energy",
        original_name="Energy",
        original_device_class="energy",
    )
    native_returned = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "native-returned",
        config_entry=source_entry,
        device_id=native_device.id,
        suggested_object_id="shelly1pmg4_a085e3ca7498_energy_returned",
        translation_key="energy_returned",
        original_device_class="energy",
    )
    matter_exported = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "matter-exported",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="bedroom_bed_window_outlet_energy_exported",
        translation_key="energy_exported",
        original_device_class="energy",
    )
    disabled_energy = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "native-energy-consumed",
        config_entry=source_entry,
        device_id=native_device.id,
        suggested_object_id="shelly1pmg4_a085e3ca7498_energy_consumed",
        original_device_class="energy",
        disabled_by=RegistryEntryDisabler.USER,
    )

    suggestions = suggest_components(hass, [native_device.id, matter_device.id])

    groups = {frozenset(item.entity_ids) for item in suggestions}
    assert frozenset((native_current.entity_id, matter_current.entity_id)) in groups
    assert frozenset((native_energy.entity_id, matter_energy.entity_id)) in groups
    assert frozenset((native_returned.entity_id, matter_exported.entity_id)) in groups
    assert frozenset((native_switch.entity_id, matter_switch.entity_id)) in groups
    assert all(disabled_energy.entity_id not in item.entity_ids for item in suggestions)
    names = {frozenset(item.entity_ids): item.name for item in suggestions}
    assert names[frozenset((native_energy.entity_id, matter_energy.entity_id))] == (
        "Energy"
    )
    assert names[frozenset((native_returned.entity_id, matter_exported.entity_id))] == (
        "Energy Exported"
    )


async def test_sonoff_and_matter_switch_purposes_keep_word_order(
    hass: HomeAssistant,
) -> None:
    """SONOFF suffixes are ignored while local purpose order stays stable."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    sonoff_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "sonoff")},
        name="Bedroom Entrance SONOFF",
    )
    matter_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "matter")},
        name="Bedroom Entrance Matter",
    )
    registry = er.async_get(hass)

    def create_switch(device_id: str, unique_id: str, object_id: str):
        return registry.async_get_or_create(
            Platform.SWITCH,
            "test",
            unique_id,
            config_entry=source_entry,
            device_id=device_id,
            suggested_object_id=object_id,
        )

    native_behavior = create_switch(
        sonoff_device.id,
        "native-behavior",
        "bedroom_entrance_sonoff_power_behavior",
    )
    matter_behavior = create_switch(
        matter_device.id,
        "matter-behavior",
        "bedroom_entrance_power_behavior",
    )
    native_main = create_switch(
        sonoff_device.id, "native-main", "bedroom_entrance_sonoff_main"
    )
    matter_main = create_switch(
        matter_device.id, "matter-main", "bedroom_entrance_main"
    )
    native_led = create_switch(
        sonoff_device.id, "native-led", "bedroom_entrance_sonoff_led"
    )

    suggestions = suggest_components(hass, [sonoff_device.id, matter_device.id])
    by_sources = {frozenset(item.entity_ids): item for item in suggestions}

    behavior = by_sources[
        frozenset((native_behavior.entity_id, matter_behavior.entity_id))
    ]
    assert behavior.name == "Power Behavior"
    assert behavior.entity_ids == (
        native_behavior.entity_id,
        matter_behavior.entity_id,
    )
    assert frozenset((native_main.entity_id, matter_main.entity_id)) in by_sources
    assert frozenset((native_led.entity_id,)) in by_sources


async def test_event_button_positions_are_suggested_separately(
    hass: HomeAssistant,
) -> None:
    """Default Button 1 and Button 2 events cannot collapse into one component."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "sonoff")},
        name="Kitchen Entrance Switch (SONOFF)",
    )
    registry = er.async_get(hass)
    button_1 = registry.async_get_or_create(
        Platform.EVENT,
        "test",
        "button-1",
        config_entry=source_entry,
        device_id=device.id,
        suggested_object_id="sonoff_1000000000_button_1",
        original_name="Kitchen Entrance Button 1",
    )
    button_2 = registry.async_get_or_create(
        Platform.EVENT,
        "test",
        "button-2",
        config_entry=source_entry,
        device_id=device.id,
        suggested_object_id="sonoff_1000000000_button_2",
        original_name="Kitchen Entrance Button 2",
    )

    suggestions = suggest_components(hass, [device.id])
    by_sources = {item.entity_ids: item for item in suggestions}

    assert by_sources[(button_1.entity_id,)].name == "Button 1"
    assert by_sources[(button_2.entity_id,)].name == "Button 2"


async def test_explicit_channel_name_can_overlap_device_name(
    hass: HomeAssistant,
) -> None:
    """A Main channel still matches when Main is also part of the device name."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    sonoff_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "corridor-sonoff")},
        name="Corridor Main Switch (SONOFF)",
    )
    matter_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "corridor-matter")},
        name="Corridor Main Switch (Matter)",
    )
    registry = er.async_get(hass)
    sonoff_main = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "corridor-sonoff-main",
        config_entry=source_entry,
        device_id=sonoff_device.id,
        suggested_object_id="corridor_main_switch_sonoff_main",
        original_name="Corridor Main Switch",
    )
    matter_main = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "corridor-matter-main",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="corridor_main_switch_matter_main",
        original_name="Switch (1)",
        translation_key="switch",
    )
    sonoff_ambient = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "corridor-sonoff-ambient",
        config_entry=source_entry,
        device_id=sonoff_device.id,
        suggested_object_id="corridor_main_switch_sonoff_ambient",
        original_name="Corridor Main Switch",
    )
    matter_ambient = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "corridor-matter-ambient",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="corridor_main_switch_matter_ambient",
        original_name="Switch (2)",
        translation_key="switch",
    )
    registry.async_update_entity(sonoff_main.entity_id, name="Main")
    registry.async_update_entity(matter_main.entity_id, name="Main")
    registry.async_update_entity(sonoff_ambient.entity_id, name="Ambient")
    registry.async_update_entity(matter_ambient.entity_id, name="Ambient")

    suggestions = suggest_components(hass, [sonoff_device.id, matter_device.id])

    matching = next(
        item
        for item in suggestions
        if set(item.entity_ids) == {sonoff_main.entity_id, matter_main.entity_id}
    )
    assert matching.name == "Main"
    assert matching.entity_ids == (sonoff_main.entity_id, matter_main.entity_id)


async def test_single_matter_switch_uses_explicit_channel_name(
    hass: HomeAssistant,
) -> None:
    """An explicitly named single Matter relay matches a multi-relay source."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    sonoff_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "bathroom-sonoff")},
        name="Master Bathroom Switch (SONOFF)",
    )
    matter_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "bathroom-matter")},
        name="Master Bathroom Switch (Matter)",
    )
    registry = er.async_get(hass)
    sonoff_main = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "bathroom-sonoff-main",
        config_entry=source_entry,
        device_id=sonoff_device.id,
        suggested_object_id="master_bathroom_sonoff_main",
    )
    registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "bathroom-sonoff-led",
        config_entry=source_entry,
        device_id=sonoff_device.id,
        suggested_object_id="master_bathroom_sonoff_led",
    )
    matter_main = registry.async_get_or_create(
        Platform.SWITCH,
        "test",
        "bathroom-matter-main",
        config_entry=source_entry,
        device_id=matter_device.id,
        suggested_object_id="master_bathroom_matter_main",
        translation_key="switch",
    )
    registry.async_update_entity(sonoff_main.entity_id, name="Main")
    registry.async_update_entity(matter_main.entity_id, name="Main")

    suggestions = suggest_components(hass, [sonoff_device.id, matter_device.id])
    matching = [
        item for item in suggestions if matter_main.entity_id in item.entity_ids
    ]

    assert len(matching) == 1
    assert matching[0].name == "Main"
    assert matching[0].entity_ids == (
        sonoff_main.entity_id,
        matter_main.entity_id,
    )


async def test_generic_sensor_classes_use_local_purpose_names(
    hass: HomeAssistant,
) -> None:
    """Generic device classes do not replace Connection and RSSI names."""
    source_entry = MockConfigEntry(domain="test", title="Sources")
    source_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    sonoff_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "corridor-sonoff")},
        name="Corridor Main Switch (SONOFF)",
    )
    matter_device = devices.async_get_or_create(
        config_entry_id=source_entry.entry_id,
        identifiers={("test", "corridor-matter")},
        name="Corridor Main Switch (Matter)",
    )
    registry = er.async_get(hass)
    connection = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "corridor-sonoff-connection",
        config_entry=source_entry,
        device_id=sonoff_device.id,
        suggested_object_id="corridor_main_switch_sonoff_connection",
        original_name="Corridor Main Switch Connection",
        original_device_class="enum",
    )
    rssi = registry.async_get_or_create(
        Platform.SENSOR,
        "test",
        "corridor-sonoff-rssi",
        config_entry=source_entry,
        device_id=sonoff_device.id,
        suggested_object_id="corridor_main_switch_sonoff_rssi",
        original_name="Corridor Main Switch RSSI",
        original_device_class="signal_strength",
    )
    registry.async_update_entity(
        connection.entity_id,
        name="Corridor Main Switch (SONOFF) Connection",
    )
    registry.async_update_entity(
        rssi.entity_id,
        name="Corridor Main Switch (SONOFF) RSSI",
    )

    suggestions = suggest_components(hass, [sonoff_device.id, matter_device.id])
    names = {item.entity_ids: item.name for item in suggestions}

    assert names[(connection.entity_id,)] == "Connection"
    assert names[(rssi.entity_id,)] == "RSSI"
