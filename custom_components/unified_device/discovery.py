"""Source discovery and component suggestions for Unified Device."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import ROUTED_PLATFORMS

_GENERIC_TOKENS = {
    "device",
    "entity",
    "matter",
    "sensor",
    "shelly",
    "sonoff",
    "switch",
    "wifi",
}

_GENERIC_SENSOR_KEYS = {"enum", "signal_strength"}
_BUTTON_POSITION = re.compile(r"\b(?:button|channel)[ _-]*(\d+)\b")


@dataclass(frozen=True, slots=True)
class SuggestedComponent:
    """One proposed logical component."""

    name: str
    domain: Platform
    entity_ids: tuple[str, ...]


def enabled_entries_for_devices(
    hass: HomeAssistant, device_ids: Iterable[str]
) -> dict[str, list[er.RegistryEntry]]:
    """Return supported enabled registry entries grouped by source device."""
    registry = er.async_get(hass)
    return {
        device_id: [
            entry
            for entry in er.async_entries_for_device(
                registry, device_id, include_disabled_entities=False
            )
            if entry.domain in ROUTED_PLATFORMS
        ]
        for device_id in device_ids
    }


def suggest_components(
    hass: HomeAssistant, device_ids: list[str]
) -> list[SuggestedComponent]:
    """Suggest same-domain logical components in source-device priority order."""
    entries_by_device = enabled_entries_for_devices(hass, device_ids)
    devices = dr.async_get(hass)
    device_tokens = {
        device_id: _tokens(
            (device.name_by_user or device.name)
            if (device := devices.async_get(device_id))
            else ""
        )
        for device_id in device_ids
    }

    grouped: dict[tuple[Platform, str], list[tuple[int, er.RegistryEntry]]] = (
        defaultdict(list)
    )
    domain_counts: dict[tuple[str, Platform], int] = Counter()
    metadata_counts: dict[tuple[str, Platform, str], int] = Counter()
    for device_id, entries in entries_by_device.items():
        for entry in entries:
            domain = Platform(entry.domain)
            domain_counts[(device_id, domain)] += 1
            metadata_counts[(device_id, domain, _metadata_key(entry))] += 1

    for priority, device_id in enumerate(device_ids):
        for entry in entries_by_device[device_id]:
            domain = Platform(entry.domain)
            key = _semantic_key(
                entry,
                device_tokens[device_id],
                domain_counts[(device_id, domain)],
                metadata_counts[(device_id, domain, _metadata_key(entry))],
            )
            grouped[(domain, key)].append((priority, entry))

    suggestions: list[SuggestedComponent] = []
    for (domain, key), candidates in grouped.items():
        candidates.sort(key=lambda item: item[0])
        source_entry = candidates[0][1]
        name = _display_name(
            source_entry,
            key,
            device_tokens.get(source_entry.device_id or "", set()),
        )
        suggestions.append(
            SuggestedComponent(
                name=name,
                domain=domain,
                entity_ids=tuple(entry.entity_id for _, entry in candidates),
            )
        )

    suggestions.sort(
        key=lambda item: (
            min(
                device_ids.index(_device_id_for_entity(entries_by_device, entity_id))
                for entity_id in item.entity_ids
            ),
            item.domain,
            item.name,
        )
    )
    return suggestions


def _device_id_for_entity(
    entries_by_device: dict[str, list[er.RegistryEntry]], entity_id: str
) -> str:
    """Return source device ID for an entity in the discovery set."""
    return next(
        device_id
        for device_id, entries in entries_by_device.items()
        if any(entry.entity_id == entity_id for entry in entries)
    )


def _semantic_key(
    entry: er.RegistryEntry,
    device_tokens: set[str],
    domain_count: int,
    metadata_count: int,
) -> str:
    """Build a conservative purpose key from registry metadata."""
    domain = Platform(entry.domain)
    device_class = entry.device_class or entry.original_device_class
    if domain == Platform.SENSOR and device_class and metadata_count == 1:
        return str(device_class)
    if domain == Platform.SENSOR and device_class:
        detail = _sensor_detail_key(entry, device_tokens)
        return f"{device_class}:{detail}"
    if domain == Platform.BINARY_SENSOR and (entry.translation_key or device_class):
        return entry.translation_key or str(device_class)
    if domain == Platform.UPDATE and device_class:
        return str(device_class)
    if domain == Platform.EVENT:
        purpose = _purpose_tokens(entry, device_tokens)
        if purpose and purpose != ["button"]:
            return "_".join(purpose)
        for value in (entry.name, entry.entity_id, entry.original_name):
            if value and (match := _BUTTON_POSITION.search(value.lower())):
                return f"button_{match.group(1)}"
    if domain == Platform.SWITCH and domain_count == 1 and not entry.name:
        return domain
    if domain in {Platform.SWITCH, Platform.BUTTON, Platform.SELECT, Platform.NUMBER}:
        purpose = _purpose_tokens(entry, device_tokens)
        if purpose:
            return "_".join(purpose)
        if domain_count == 1:
            return domain
    if entry.translation_key:
        return entry.translation_key
    purpose = _purpose_tokens(entry, device_tokens)
    return "_".join(purpose) or entry.id


def _purpose_tokens(entry: er.RegistryEntry, device_tokens: set[str]) -> list[str]:
    """Extract stable local-purpose tokens from an entity registry entry."""
    explicit_tokens = [
        token
        for token in _ordered_tokens(entry.name or "")
        if token not in _GENERIC_TOKENS and not _looks_like_hardware_token(token)
    ]
    explicit_purpose = [
        token for token in explicit_tokens if token not in device_tokens
    ]
    if explicit_purpose:
        return explicit_purpose
    if len(explicit_tokens) == 1:
        return explicit_tokens

    object_id = entry.entity_id.split(".", 1)[1]
    tokens = _ordered_tokens(object_id)
    ignored = device_tokens | _GENERIC_TOKENS
    purpose = [
        token
        for token in tokens
        if token not in ignored and not _looks_like_hardware_token(token)
    ]
    if purpose:
        return purpose
    return [
        token
        for token in _ordered_tokens(entry.original_name or "")
        if token not in ignored and not _looks_like_hardware_token(token)
    ]


def _metadata_key(entry: er.RegistryEntry) -> str:
    """Return coarse metadata used to detect ambiguous same-device entities."""
    return str(
        entry.device_class or entry.original_device_class or entry.translation_key
    )


def _sensor_detail_key(entry: er.RegistryEntry, device_tokens: set[str]) -> str:
    """Disambiguate multiple sensors with the same device class."""
    aliases = {
        "energy_exported": "energy_exported",
        "energy_returned": "energy_exported",
    }
    if entry.translation_key:
        return aliases.get(entry.translation_key, entry.translation_key)
    if entry.original_name:
        return "_".join(sorted(_tokens(entry.original_name)))
    purpose = _purpose_tokens(entry, device_tokens)
    return "_".join(purpose) or entry.id


def _display_name(entry: er.RegistryEntry, key: str, device_tokens: set[str]) -> str:
    """Return a local Title Case component name."""
    generic_names = {"", "switch", "sensor", "event", "button", "select", "number"}
    display_key = key.rsplit(":", 1)[-1]
    if entry.domain == Platform.SENSOR and display_key in _GENERIC_SENSOR_KEYS:
        purpose = _purpose_tokens(entry, device_tokens)
        if purpose:
            if purpose == ["rssi"]:
                return "RSSI"
            return " ".join(purpose).title()
    if display_key not in generic_names and not re.fullmatch(
        r"[0-9a-f]{32}", display_key
    ):
        return display_key.replace("_", " ").title()
    name = entry.original_name or entry.translation_key or entry.domain
    name = re.sub(r"\s*\(\d+\)\s*$", "", name)
    return name.title()


def _tokens(value: str) -> set[str]:
    """Normalize text into lowercase alphanumeric tokens."""
    return set(_ordered_tokens(value))


def _ordered_tokens(value: str) -> list[str]:
    """Normalize text while preserving semantic word order."""
    return re.findall(r"[a-z0-9]+", value.lower().replace("wi-fi", "wifi"))


def _looks_like_hardware_token(token: str) -> bool:
    """Return whether a token resembles a channel number or hardware ID."""
    return token.isdigit() or (
        len(token) >= 6 and any(character.isdigit() for character in token)
    )
