"""Runtime routing controller for Unified Device."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_STATE_CHANGED,
    EVENT_STATE_REPORTED,
    Platform,
)
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import (
    CONF_COMPONENTS,
    CONF_CONFIRM_TIMEOUT,
    CONFLICT_DOMAINS,
    DEFAULT_CONFIRM_TIMEOUT,
    MAX_TRANSITIONS,
    STATELESS_PLATFORMS,
    RoutingStatus,
)
from .models import ComponentConfig, ComponentRuntime, SourceRuntime, Transition

_LOGGER = logging.getLogger(__name__)

StateMatcher = Callable[[State], bool]
SourcePredicate = Callable[[SourceRuntime, State], bool]
Listener = Callable[[], None]

_COMMUNICATION_CAUSES = frozenset(
    {
        ("aioshelly.exceptions", "DeviceConnectionError"),
        ("matter_server.common.errors", "NodeNotExists"),
        ("matter_server.common.errors", "NodeNotReady"),
        ("matter_server.common.errors", "NodeNotResolving"),
        ("matter_server.common.errors", "SDKStackError"),
    }
)


class UnifiedDeviceController:
    """Route states and actions among ordered source entities."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the controller."""
        self.hass = hass
        self.entry = entry
        self.components: dict[str, ComponentRuntime] = {}
        self._listeners: set[Listener] = set()
        self._unsubscribers: list[Callable[[], None]] = []
        self._entity_ids: set[str] = set()
        self._source_locations: dict[str, list[tuple[str, int]]] = {}
        self._report_events: dict[str, asyncio.Event] = {}
        self._transitions: deque[Transition] = deque(maxlen=MAX_TRANSITIONS)
        self._last_routing_change: datetime | None = None
        self._logged_conditions: set[tuple[str, str, str]] = set()
        self._confirm_timeout = float(
            entry.options.get(CONF_CONFIRM_TIMEOUT, DEFAULT_CONFIRM_TIMEOUT)
        )
        self._verbose_logging_enabled = False

    async def async_start(self) -> None:
        """Resolve sources and subscribe to HA events."""
        for item in self.entry.data[CONF_COMPONENTS]:
            config = ComponentConfig.from_dict(item)
            sources = [
                SourceRuntime(source_id) for source_id in config.source_entry_ids
            ]
            runtime = ComponentRuntime(
                config=config,
                sources=sources,
                lock=asyncio.Lock(),
            )
            self.components[config.component_id] = runtime
            for index, source in enumerate(sources):
                self._source_locations.setdefault(source.registry_entry_id, []).append(
                    (config.component_id, index)
                )
                self._report_events.setdefault(
                    source.registry_entry_id, asyncio.Event()
                )

        self._refresh_registry(initial=True)
        self._unsubscribers.extend(
            (
                self.hass.bus.async_listen(
                    EVENT_STATE_CHANGED,
                    self._async_state_event,
                    event_filter=self._state_event_filter,
                ),
                self.hass.bus.async_listen(
                    EVENT_STATE_REPORTED,
                    self._async_state_event,
                    event_filter=self._state_event_filter,
                ),
                self.hass.bus.async_listen(
                    er.EVENT_ENTITY_REGISTRY_UPDATED,
                    self._async_registry_event,
                    event_filter=self._registry_event_filter,
                ),
            )
        )
        self._log_verbose(
            "Unified Device %s started with %d components and %d resolved sources",
            self.entry.title,
            len(self.components),
            len(self._entity_ids),
        )

    async def async_stop(self) -> None:
        """Remove listeners."""
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()
        self._listeners.clear()

    @callback
    def async_add_listener(self, listener: Listener) -> Callable[[], None]:
        """Subscribe an entity to controller updates."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @property
    def verbose_logging_enabled(self) -> bool:
        """Return whether detailed logs are promoted for this device."""
        return self._verbose_logging_enabled

    @callback
    def async_set_verbose_logging(self, enabled: bool) -> None:
        """Enable or disable detailed logs for this device."""
        if self._verbose_logging_enabled == enabled:
            return
        self._verbose_logging_enabled = enabled
        _LOGGER.info(
            "Verbose logging %s for Unified Device %s",
            "enabled" if enabled else "disabled",
            self.entry.title,
        )
        self._notify_listeners()

    def _log_verbose(self, message: str, *args: Any) -> None:
        """Log details at INFO only when this device opts in."""
        log = _LOGGER.info if self._verbose_logging_enabled else _LOGGER.debug
        log(message, *args)

    @callback
    def _notify_listeners(self) -> None:
        """Notify public and diagnostic entities."""
        for listener in tuple(self._listeners):
            listener()

    @callback
    def _state_event_filter(self, event_data: dict[str, Any]) -> bool:
        """Limit state events to resolved source entity IDs."""
        return event_data.get("entity_id") in self._entity_ids

    @callback
    def _registry_event_filter(self, event_data: dict[str, Any]) -> bool:
        """Limit registry events to configured source registry entries."""
        return bool(
            event_data.get("id") in self._source_locations
            or event_data.get("entity_id") in self._entity_ids
            or event_data.get("old_entity_id") in self._entity_ids
        )

    @callback
    def _async_state_event(self, event: Event) -> None:
        """Handle changed and repeated source reports."""
        state = event.data.get("new_state")
        entity_id = event.data.get("entity_id")
        if state is None or entity_id is None:
            return
        self._log_verbose(
            "Unified Device %s source %s reported %s via %s",
            self.entry.title,
            entity_id,
            state.state,
            event.event_type,
        )
        registry_entry = er.async_get(self.hass).async_get(entity_id)
        if registry_entry is None:
            return
        source_id = registry_entry.id
        report_event = self._report_events.get(source_id)
        if report_event is not None:
            report_event.set()
        for component_id, index in self._source_locations.get(source_id, ()):
            self._handle_source_report(self.components[component_id], index, state)
        self._notify_listeners()

    @callback
    def _async_registry_event(self, _event: Event) -> None:
        """Re-resolve source entity IDs after rename, disable, or removal."""
        self._refresh_registry(initial=False)
        self._notify_listeners()

    @callback
    def _refresh_registry(self, *, initial: bool) -> None:
        """Resolve stable entity-registry IDs to current entity IDs."""
        registry = er.async_get(self.hass)
        entity_ids: set[str] = set()
        for component in self.components.values():
            for index, source in enumerate(component.sources):
                entry = registry.async_get(source.registry_entry_id)
                previous_entity_id = source.entity_id
                source.entity_id = (
                    entry.entity_id
                    if entry is not None
                    and not entry.disabled_by
                    and entry.domain == component.config.domain
                    else None
                )
                if source.entity_id is not None:
                    entity_ids.add(source.entity_id)
                if source.entity_id is None:
                    reason = "source_missing" if entry is None else "source_disabled"
                    if initial:
                        source.degraded_reason = reason
                        source.degraded_at = dt_util.utcnow()
                    else:
                        self._degrade(component, index, reason)
                elif not initial and not self._source_is_valid(
                    component, source, self._state(source)
                ):
                    self._degrade(component, index, "invalid_state")
                elif previous_entity_id != source.entity_id and not initial:
                    _LOGGER.info(
                        "Unified Device %s resolved source %s as %s",
                        self.entry.title,
                        source.registry_entry_id,
                        source.entity_id,
                    )

            if initial:
                self._initialize_component(component)
            elif component.active_index is None:
                self._select_best_source(component, reason="registry_refresh")
        self._entity_ids = entity_ids

    def _initialize_component(self, component: ComponentRuntime) -> None:
        """Select the first valid source without recording startup transitions."""
        for index, source in enumerate(component.sources):
            state = self._state(source)
            if self._source_is_valid(component, source, state):
                source.degraded_reason = None
                source.degraded_at = None
                component.active_index = index
                return
            if source.entity_id is not None:
                source.degraded_reason = "invalid_state"
                source.degraded_at = dt_util.utcnow()
        component.active_index = None

    def _handle_source_report(
        self, component: ComponentRuntime, index: int, state: State
    ) -> None:
        """Update route health and authority from a fresh source report."""
        source = component.sources[index]
        if state.state == "unavailable" or (
            state.state == "unknown"
            and component.config.domain not in STATELESS_PLATFORMS
        ):
            self._degrade(component, index, f"state_{state.state}")
            return

        recovered = source.degraded_reason is not None
        if recovered:
            previous_reason = source.degraded_reason
            source.degraded_reason = None
            source.degraded_at = None
            source.last_error = None
            self._record_transition(
                component,
                "source_recovered",
                previous_reason,
                component.active_index,
                component.active_index,
            )
            _LOGGER.info(
                "Unified Device %s source %s recovered for %s",
                self.entry.title,
                source.entity_id,
                component.config.name,
            )

        active_index = component.active_index
        if active_index is None:
            self._set_active(component, index, reason="source_recovered")
            return
        if index == active_index:
            self._restore_agreeing_higher_priority(component, state)
            return
        if index > active_index:
            return

        active_state = self._state(component.sources[active_index])
        if (
            component.config.domain in CONFLICT_DOMAINS
            and active_state is not None
            and state.state != active_state.state
        ):
            if index not in component.conflict_indexes:
                component.conflict_indexes.add(index)
                self._record_transition(
                    component,
                    "source_conflict",
                    f"{state.state}!={active_state.state}",
                    active_index,
                    active_index,
                )
                self._log_conflict(component, index, state, active_state)
            return

        component.conflict_indexes.discard(index)
        self._clear_logged_condition(component, index, "conflict")
        self._set_active(component, index, reason="priority_restored")

    async def async_command(
        self,
        component_id: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        *,
        expected_state: StateMatcher | None = None,
        source_predicate: SourcePredicate | None = None,
    ) -> None:
        """Send one action to the first capable healthy source."""
        component = self.components[component_id]
        self._log_verbose(
            "Unified Device %s waiting to route %s for %s",
            self.entry.title,
            service,
            component.config.name,
        )
        async with component.lock:
            self._log_verbose(
                "Unified Device %s routing %s for %s",
                self.entry.title,
                service,
                component.config.name,
            )
            operation_error: HomeAssistantError | None = None
            for index, source in enumerate(component.sources):
                state = self._state(source)
                if source.degraded_reason is not None or not self._source_is_valid(
                    component, source, state
                ):
                    continue
                if source_predicate is not None and not source_predicate(source, state):
                    continue

                call_data = dict(service_data or {})
                call_data[ATTR_ENTITY_ID] = source.entity_id
                report_event = self._report_events[source.registry_entry_id]
                report_event.clear()
                try:
                    self._log_verbose(
                        "Unified Device %s calling %s.%s through %s for %s",
                        self.entry.title,
                        component.config.domain,
                        service,
                        source.entity_id,
                        component.config.name,
                    )
                    await self.hass.services.async_call(
                        component.config.domain,
                        service,
                        call_data,
                        blocking=True,
                    )
                    self._log_verbose(
                        "Unified Device %s call through %s returned for %s",
                        self.entry.title,
                        source.entity_id,
                        component.config.name,
                    )
                except (TimeoutError, ConnectionError, HomeAssistantError) as err:
                    if _is_communication_error(
                        err,
                        allow_generic=component.config.domain != Platform.UPDATE,
                    ):
                        self._degrade(
                            component,
                            index,
                            "communication_error",
                            error=str(err),
                        )
                        continue
                    operation_error = (
                        err
                        if isinstance(err, HomeAssistantError)
                        else HomeAssistantError(str(err))
                    )
                    source.last_error = str(err)
                    _LOGGER.warning(
                        "Unified Device %s operation %s failed through %s for %s "
                        "without changing source health: %s",
                        self.entry.title,
                        service,
                        source.entity_id,
                        component.config.name,
                        err,
                    )
                    self._notify_listeners()
                    break

                if expected_state is not None:
                    try:
                        await self._async_wait_for_state(
                            source, report_event, expected_state
                        )
                    except TimeoutError:
                        self._degrade(
                            component,
                            index,
                            "confirmation_timeout",
                            error=f"No matching state after {self._confirm_timeout:g}s",
                        )
                        continue
                    self._activate_after_confirmed_command(component, index)
                    self._log_verbose(
                        "Unified Device %s confirmed %s through %s for %s",
                        self.entry.title,
                        service,
                        source.entity_id,
                        component.config.name,
                    )
                elif component.active_index is None:
                    self._set_active(component, index, reason="action_succeeded")

                self._notify_listeners()
                return

            if operation_error is not None:
                raise operation_error
            raise HomeAssistantError(
                f"No available source can perform {service} for {component.config.name}"
            )

    async def _async_wait_for_state(
        self,
        source: SourceRuntime,
        report_event: asyncio.Event,
        expected_state: StateMatcher,
    ) -> None:
        """Wait until a source reports the observable command result."""
        deadline = self.hass.loop.time() + self._confirm_timeout
        while True:
            state = self._state(source)
            if state is not None and expected_state(state):
                return
            remaining = deadline - self.hass.loop.time()
            if remaining <= 0:
                raise TimeoutError
            await asyncio.wait_for(report_event.wait(), timeout=remaining)
            report_event.clear()

    def _activate_after_confirmed_command(
        self, component: ComponentRuntime, index: int
    ) -> None:
        """Restore a confirmed source as state authority."""
        component.conflict_indexes.clear()
        self._clear_component_logged_conditions(component, "conflict")
        self._set_active(component, index, reason="command_confirmed")

    def _restore_agreeing_higher_priority(
        self, component: ComponentRuntime, active_state: State
    ) -> None:
        """Restore the best healthy source after the active route reaches agreement."""
        active_index = component.active_index
        if active_index is None or active_index == 0:
            return
        for index in range(active_index):
            source = component.sources[index]
            state = self._state(source)
            if source.degraded_reason is not None or not self._source_is_valid(
                component, source, state
            ):
                continue
            assert state is not None
            if (
                component.config.domain in CONFLICT_DOMAINS
                and state.state != active_state.state
            ):
                continue
            component.conflict_indexes.discard(index)
            self._clear_logged_condition(component, index, "conflict")
            self._set_active(component, index, reason="priority_restored")
            return

    def _degrade(
        self,
        component: ComponentRuntime,
        index: int,
        reason: str,
        *,
        error: str | None = None,
        log: bool = True,
    ) -> None:
        """Mark one source unusable and move authority if necessary."""
        source = component.sources[index]
        previous_reason = source.degraded_reason
        source.degraded_reason = reason
        if previous_reason != reason:
            source.degraded_at = dt_util.utcnow()
        source.last_error = error
        component.conflict_indexes.discard(index)
        if previous_reason != reason:
            self._record_transition(
                component,
                "source_degraded",
                reason,
                component.active_index,
                component.active_index,
            )
            if log:
                _LOGGER.warning(
                    "Unified Device %s source %s degraded for %s: %s%s",
                    self.entry.title,
                    source.entity_id or source.registry_entry_id,
                    component.config.name,
                    reason,
                    f" ({error})" if error else "",
                )
        if component.active_index == index or component.active_index is None:
            self._select_best_source(component, reason=reason)

    def _select_best_source(self, component: ComponentRuntime, *, reason: str) -> None:
        """Select the first currently usable source."""
        for index, source in enumerate(component.sources):
            if source.degraded_reason is None and self._source_is_valid(
                component, source, self._state(source)
            ):
                self._set_active(component, index, reason=reason)
                return
        self._set_active(component, None, reason=reason)

    def _set_active(
        self,
        component: ComponentRuntime,
        index: int | None,
        *,
        reason: str,
    ) -> None:
        """Change active state authority and record the transition."""
        previous = component.active_index
        if previous == index:
            return
        component.active_index = index
        if index is not None:
            for conflict_index in tuple(component.conflict_indexes):
                if conflict_index >= index:
                    component.conflict_indexes.discard(conflict_index)
                    self._clear_logged_condition(component, conflict_index, "conflict")
        self._record_transition(
            component,
            "route_changed",
            reason,
            previous,
            index,
        )
        previous_entity = self._entity_id_at(component, previous)
        active_entity = self._entity_id_at(component, index)
        if active_entity is None:
            _LOGGER.warning(
                "Unified Device %s has no available route for %s after %s",
                self.entry.title,
                component.config.name,
                reason,
            )
        else:
            _LOGGER.info(
                "Unified Device %s routed %s from %s to %s after %s",
                self.entry.title,
                component.config.name,
                previous_entity,
                active_entity,
                reason,
            )

    def _record_transition(
        self,
        component: ComponentRuntime,
        event: str,
        reason: str | None,
        previous_index: int | None,
        active_index: int | None,
    ) -> None:
        """Append a bounded diagnostics transition."""
        now = dt_util.utcnow()
        self._last_routing_change = now
        self._transitions.append(
            Transition(
                timestamp=now.isoformat(),
                component_id=component.config.component_id,
                event=event,
                reason=reason,
                previous_source=self._entity_id_at(component, previous_index),
                active_source=self._entity_id_at(component, active_index),
            )
        )

    def _log_conflict(
        self,
        component: ComponentRuntime,
        index: int,
        recovered_state: State,
        active_state: State,
    ) -> None:
        """Log one warning per unchanged conflict."""
        source = component.sources[index]
        key = (component.config.component_id, source.registry_entry_id, "conflict")
        if key in self._logged_conditions:
            return
        self._logged_conditions.add(key)
        active_source = component.sources[component.active_index]  # type: ignore[index]
        _LOGGER.warning(
            "Unified Device %s source conflict for %s: recovered %s reports %s, "
            "active %s reports %s; keeping %s until agreement or a confirmed command",
            self.entry.title,
            component.config.name,
            source.entity_id,
            recovered_state.state,
            active_source.entity_id,
            active_state.state,
            active_source.entity_id,
        )

    def _clear_logged_condition(
        self, component: ComponentRuntime, index: int, condition: str
    ) -> None:
        """Allow a resolved condition to be logged if it recurs."""
        self._logged_conditions.discard(
            (
                component.config.component_id,
                component.sources[index].registry_entry_id,
                condition,
            )
        )

    def _clear_component_logged_conditions(
        self, component: ComponentRuntime, condition: str
    ) -> None:
        """Clear one logged condition for every source in a component."""
        for index in range(len(component.sources)):
            self._clear_logged_condition(component, index, condition)

    def active_state(self, component_id: str) -> State | None:
        """Return the current authoritative source state."""
        component = self.components[component_id]
        if component.active_index is None:
            return None
        return self._state(component.sources[component.active_index])

    def active_source(self, component_id: str) -> SourceRuntime | None:
        """Return the active source runtime."""
        component = self.components[component_id]
        if component.active_index is None:
            return None
        return component.sources[component.active_index]

    def source_states(
        self, component_id: str
    ) -> list[tuple[SourceRuntime, State | None]]:
        """Return ordered sources and their current states."""
        component = self.components[component_id]
        return [(source, self._state(source)) for source in component.sources]

    @property
    def routing_status(self) -> RoutingStatus:
        """Return the unified device routing summary."""
        components = list(self.components.values())
        if any(component.active_index is None for component in components):
            return RoutingStatus.DEGRADED
        if any(component.conflict_indexes for component in components):
            return RoutingStatus.CONFLICT
        duplicated = [
            component for component in components if len(component.sources) > 1
        ]
        if not duplicated or all(
            component.active_index == 0 for component in duplicated
        ):
            return RoutingStatus.PRIMARY
        if all(
            component.active_index and component.active_index > 0
            for component in duplicated
        ):
            return RoutingStatus.FAILOVER
        return RoutingStatus.MIXED

    @property
    def has_routing_problem(self) -> bool:
        """Return whether routing is not fully primary and healthy."""
        return self.routing_status is not RoutingStatus.PRIMARY

    @property
    def last_routing_change(self) -> datetime | None:
        """Return time of the latest routing transition."""
        return self._last_routing_change

    def component_attributes(self, component_id: str) -> dict[str, Any]:
        """Return compact entity attributes describing the current route."""
        component = self.components[component_id]
        return {
            "active_source": self._entity_id_at(component, component.active_index),
            "source_priority": [source.entity_id for source in component.sources],
            "degraded_sources": {
                source.entity_id or source.registry_entry_id: source.degraded_reason
                for source in component.sources
                if source.degraded_reason
            },
            "conflicting_sources": [
                component.sources[index].entity_id
                for index in sorted(component.conflict_indexes)
            ],
        }

    def diagnostics(self) -> dict[str, Any]:
        """Return credentials-free runtime diagnostics."""
        return {
            "routing_status": self.routing_status,
            "verbose_logging_enabled": self._verbose_logging_enabled,
            "last_routing_change": (
                self._last_routing_change.isoformat()
                if self._last_routing_change
                else None
            ),
            "confirmation_timeout": self._confirm_timeout,
            "components": {
                component.config.component_id: {
                    "name": component.config.name,
                    "domain": component.config.domain,
                    "active_source": self._entity_id_at(
                        component, component.active_index
                    ),
                    "conflicting_sources": [
                        component.sources[index].entity_id
                        for index in sorted(component.conflict_indexes)
                    ],
                    "sources": [
                        {
                            "registry_entry_id": source.registry_entry_id,
                            "entity_id": source.entity_id,
                            "state": state.state if state else None,
                            "last_reported": (
                                state.last_reported.isoformat() if state else None
                            ),
                            "degraded_reason": source.degraded_reason,
                            "degraded_at": (
                                source.degraded_at.isoformat()
                                if source.degraded_at
                                else None
                            ),
                            "last_error": source.last_error,
                        }
                        for source, state in self.source_states(
                            component.config.component_id
                        )
                    ],
                }
                for component in self.components.values()
            },
            "transitions": [transition.as_dict() for transition in self._transitions],
        }

    def _state(self, source: SourceRuntime) -> State | None:
        """Return current HA state for a resolved source."""
        return self.hass.states.get(source.entity_id) if source.entity_id else None

    @staticmethod
    def _source_is_valid(
        component: ComponentRuntime, source: SourceRuntime, state: State | None
    ) -> bool:
        """Return whether a source can currently participate in its route."""
        if source.entity_id is None or state is None or state.state == "unavailable":
            return False
        return (
            state.state != "unknown" or component.config.domain in STATELESS_PLATFORMS
        )

    @staticmethod
    def _entity_id_at(component: ComponentRuntime, index: int | None) -> str | None:
        """Return an entity ID at an optional source index."""
        if index is None:
            return None
        return component.sources[index].entity_id


def _is_communication_error(
    error: BaseException, *, allow_generic: bool = True
) -> bool:
    """Return whether an exception chain identifies a source communication failure."""
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if allow_generic and isinstance(current, (TimeoutError, ConnectionError)):
            return True
        error_type = type(current)
        if (error_type.__module__, error_type.__name__) in _COMMUNICATION_CAUSES:
            return True
        current = current.__cause__ or current.__context__
    return False
