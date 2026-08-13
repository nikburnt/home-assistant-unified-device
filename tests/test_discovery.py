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
