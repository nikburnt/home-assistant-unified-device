"""Runtime models for Unified Device."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.const import Platform

from .const import CONF_COMPONENT_ID, CONF_SOURCE_ENTRY_IDS


@dataclass(frozen=True, slots=True)
class ComponentConfig:
    """Stored logical component configuration."""

    component_id: str
    name: str
    domain: Platform
    source_entry_ids: tuple[str, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ComponentConfig:
        """Create a component configuration from config entry data."""
        return cls(
            component_id=data[CONF_COMPONENT_ID],
            name=data["name"],
            domain=Platform(data["domain"]),
            source_entry_ids=tuple(data[CONF_SOURCE_ENTRY_IDS]),
        )

    def as_dict(self) -> dict[str, Any]:
        """Serialize the component for config entry storage."""
        return {
            CONF_COMPONENT_ID: self.component_id,
            "name": self.name,
            "domain": self.domain,
            CONF_SOURCE_ENTRY_IDS: list(self.source_entry_ids),
        }


@dataclass(slots=True)
class SourceRuntime:
    """Resolved source entity and health information."""

    registry_entry_id: str
    entity_id: str | None = None
    degraded_reason: str | None = None
    degraded_at: datetime | None = None
    last_error: str | None = None


@dataclass(slots=True)
class ComponentRuntime:
    """Mutable runtime state for one logical component."""

    config: ComponentConfig
    sources: list[SourceRuntime]
    active_index: int | None = None
    conflict_indexes: set[int] = field(default_factory=set)
    lock: Any = None


@dataclass(frozen=True, slots=True)
class Transition:
    """One routing transition retained for diagnostics."""

    timestamp: str
    component_id: str
    event: str
    reason: str | None
    previous_source: str | None
    active_source: str | None

    def as_dict(self) -> dict[str, str | None]:
        """Return a diagnostics-safe dictionary."""
        return {
            "timestamp": self.timestamp,
            "component_id": self.component_id,
            "event": self.event,
            "reason": self.reason,
            "previous_source": self.previous_source,
            "active_source": self.active_source,
        }
