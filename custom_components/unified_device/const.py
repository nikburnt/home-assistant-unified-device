"""Constants for Unified Device."""

from enum import StrEnum

from homeassistant.const import Platform

DOMAIN = "unified_device"

CONF_ADD_COMPONENT = "add_component"
CONF_ADD_MANUAL_COMPONENTS = "add_manual_components"
CONF_COMPONENTS = "components"
CONF_COMPONENT_ID = "component_id"
CONF_COMPONENT_NAME = "component_name"
CONF_CONFIRM_TIMEOUT = "confirm_timeout"
CONF_DEVICE_UID = "device_uid"
CONF_INCLUDE_COMPONENT = "include_component"
CONF_SOURCE_DEVICES = "source_devices"
CONF_SOURCE_ENTITIES = "source_entities"
CONF_SOURCE_ENTRY_IDS = "source_entry_ids"

DEFAULT_CONFIRM_TIMEOUT = 5.0
MAX_TRANSITIONS = 20

SUPPORTED_PLATFORMS = (
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
)

ROUTED_PLATFORMS = frozenset(SUPPORTED_PLATFORMS)
CONFLICT_DOMAINS = frozenset(
    {
        Platform.BINARY_SENSOR,
        Platform.NUMBER,
        Platform.SELECT,
        Platform.SWITCH,
    }
)

STATELESS_PLATFORMS = frozenset({Platform.BUTTON, Platform.EVENT})


class RoutingStatus(StrEnum):
    """Summary state for a unified device."""

    PRIMARY = "primary"
    FAILOVER = "failover"
    MIXED = "mixed"
    CONFLICT = "conflict"
    DEGRADED = "degraded"
