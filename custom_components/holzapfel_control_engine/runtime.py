"""Home Assistant adapter for one event-driven light channel."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from time import time

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.storage import Store

from .controller import evaluate, evaluate_door, reconcile_start
from .model import Command, Config, Decision, InputType, Memory, Sample, normalize_lux, validate_config
from .persistence import PersistedState, decode_state, encode_state
from .switch_input import ButtonInput, SwitchInput


DOMAIN = "holzapfel_control_engine"
_OWNERS = f"{DOMAIN}_actuators"
_MAX_ATTEMPTS = 3


def relay_mode(state) -> bool | None:
    if state is None:
        return None
    if state.domain == "switch":
        return True
    reported = state.attributes.get("supported_color_modes")
    if not isinstance(reported, (list, tuple, set, frozenset)) or not all(isinstance(m, str) for m in reported):
        return None
    modes = set(reported)
    if modes == {"onoff"}:
        return True
    if modes & {"brightness", "color_temp", "hs", "xy", "rgb", "rgbw", "rgbww", "white"}:
        return False
    return None


@dataclass(frozen=True, slots=True)
class ChannelBindings:
    actuator: str
    presence: str | None = None
    lux: str | None = None
    home_mode: str | None = None
    switch_input: str | None = None
    person_count: str | None = None
    external_auto: str | None = None
    button_input: str | None = None
    input_type: InputType = InputType.SWITCH
    relay: bool = False
    automation_lock: str | None = None
    door: str | None = None

    def __post_init__(self) -> None:
        for value, domains in (
            (self.actuator, ("light", "switch")), (self.presence, ("binary_sensor", "input_boolean")),
            (self.door, ("binary_sensor", "input_boolean")),
            (self.lux, ("sensor", "input_number")), (self.home_mode, ("input_select", "select", "sensor")),
            (self.switch_input, ("binary_sensor", "input_boolean")),
            (self.person_count, ("sensor", "input_number")),
            (self.automation_lock, ("binary_sensor", "input_boolean", "switch")),
            (self.external_auto, ("binary_sensor", "input_boolean", "switch")),
            (self.button_input, ("event",)),
        ):
            if value is not None and (not isinstance(value, str) or value.partition(".")[0] not in domains
                                      or not value.partition(".")[2]):
                raise ValueError(f"Invalid channel binding: {value!r}")
        if self.automation_lock == self.actuator:
            raise ValueError("Actuator cannot lock itself")
        if self.door:
            if (not self.actuator or self.input_type != InputType.SWITCH or self.switch_input == self.door
                    or any((self.presence, self.lux, self.home_mode, self.person_count,
                            self.external_auto, self.automation_lock, self.button_input))):
                raise ValueError("Invalid door wiring")
        elif not all((self.actuator, self.presence, self.lux, self.home_mode)):
            raise ValueError("Missing required channel binding")
        if type(self.relay) is not bool or (self.actuator.startswith("switch.") and not self.relay):
            raise ValueError("Invalid actuator type")
        if self.input_type not in tuple(InputType):
            raise ValueError("Invalid input type")
        if self.input_type == InputType.BUTTON and not self.button_input:
            raise ValueError("Button mode requires an event entity")

    @property
    def active_input(self) -> str | None:
        return self.button_input if self.input_type == InputType.BUTTON else self.switch_input


class ChannelRuntime:
    """Keep controller transitions synchronous; serialize asynchronous output and takeover I/O."""

    def __init__(self, hass: HomeAssistant, entry_id: str, bindings: ChannelBindings,
                 config: Config, confirmation_timeout: float = 2.0, *, owner: str | None = None) -> None:
        validate_config(config)
        if not isfinite(confirmation_timeout) or confirmation_timeout <= 0:
            raise ValueError("confirmation_timeout must be positive and finite")
        self.hass = hass
        self.entry_id = entry_id
        self.bindings = bindings
        self._owner = owner or bindings.actuator
        self.config = config
        self.confirmation_timeout = confirmation_timeout
        self.decision = Decision(Memory(), None, None, "not_started")
        self.takeover = False
        self._running = False
        self._startup_pending = True
        self._store = Store(hass, 1, f"{DOMAIN}.{entry_id}")
        self._storage_lock = asyncio.Lock()
        self._takeover_revision = 0
        self._switch = SwitchInput()
        self._button = ButtonInput(time())
        self._listeners: set[Callable[[], None]] = set()
        self._unsub: Callable[[], None] | None = None
        self._timer: Callable[[], None] | None = None
        self._save_timer: Callable[[], None] | None = None
        self._worker: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._generation = 0
        self._output_key: tuple[bool, int | None, bool] | None = None
        self._output_error: str | None = None
        self._storage_error: str | None = None
        self.last_confirmed_at: float | None = None
        self.last_command_at: float | None = None
        self.attempts = 0

    @property
    def error(self) -> str | None:
        return self._storage_error or self._output_error

    @property
    def output_pct(self) -> int | None:
        requested = self.decision.desired_pct
        if self.bindings.relay and requested is not None:
            return 100 if requested > 0 else 0
        return requested

    def _level(self, entity_id: str | None) -> str | None:
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.state if state else None

    def _binary(self, entity_id: str | None) -> bool | None:
        return {"on": True, "off": False}.get(self._level(entity_id))

    @property
    def actual_pct(self) -> int | None:
        state = self.hass.states.get(self.bindings.actuator)
        if state is None:
            return None
        # Never change output type silently when capabilities change after setup.
        detected = relay_mode(state)
        if detected is not None and detected != self.bindings.relay:
            return None
        if self.bindings.relay:
            return {"on": 100, "off": 0}.get(state.state)
        if state.state == "off":
            return 0
        if state.state != "on":
            return None
        brightness = state.attributes.get("brightness")
        if type(brightness) not in (int, float) or not isfinite(brightness) or not 1 <= brightness <= 255:
            return None
        return max(1, round(brightness * 100 / 255))

    def _sample(self) -> Sample:
        count = normalize_lux(self._level(self.bindings.person_count))
        actual = self.actual_pct
        return Sample(presence=self._binary(self.bindings.presence),
                      lux=normalize_lux(self._level(self.bindings.lux)),
                      home_mode=self._level(self.bindings.home_mode),
                      person_count=int(count) if count is not None and count.is_integer() else None,
                      person_count_configured=self.bindings.person_count is not None,
                      automation_lock=self._binary(self.bindings.automation_lock) if self.bindings.automation_lock else False,
                      external_auto=self._binary(self.bindings.external_auto),
                      actual_pct=actual, actuator_available=actual is not None)

    def _snapshot(self) -> dict:
        # Door cycles are transient and must never leak into a reconfigured presence channel.
        memory = Memory() if self.bindings.door else self.decision.memory
        return encode_state(PersistedState(memory, self.takeover))

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def _notify(self) -> None:
        for listener in tuple(self._listeners):
            listener()

    async def async_start(self) -> None:
        if self._running:
            return
        owners = self.hass.data.setdefault(_OWNERS, {})
        if self._owner in owners:
            raise ValueError(f"Actuator already owned: {self.bindings.actuator}")
        owners[self._owner] = self
        try:
            try:
                restored = decode_state(await self._store.async_load(), time())
            except Exception as exc:
                restored = None
                self._storage_error = f"Storage load failed: {exc}"
            self.takeover = restored.takeover if restored else False
            previous = restored.memory if restored and not self.bindings.door else Memory()
            self.decision = Decision(previous, None, None, "starting")
            self._startup_pending = True
            self._switch = SwitchInput()
            self._button = ButtonInput(time())
            if self.bindings.input_type == InputType.SWITCH:
                state = self.hass.states.get(self.bindings.switch_input) if self.bindings.switch_input else None
                if state and not state.attributes.get("restored"):
                    self._switch.observe(state.state)
            else:
                # Seed without ever dispatching a stored event at startup.
                state = self.hass.states.get(self.bindings.button_input)
                if state:
                    self._button.observe(state.state, state.attributes.get("event_type"), restored=True)
            entities = [value for value in (self.bindings.actuator, self.bindings.door, self.bindings.presence,
                        self.bindings.lux, self.bindings.home_mode, self.bindings.active_input,
                        self.bindings.person_count, self.bindings.external_auto, self.bindings.automation_lock) if value]
            self._unsub = async_track_state_change_event(self.hass, set(entities), self._state_changed)
            self._running = True
            self._update()
        except BaseException:
            await self.async_stop()
            owners.pop(self._owner, None)
            raise

    @callback
    def _state_changed(self, event) -> None:
        if not self._running:
            return
        command = None
        if event.data["entity_id"] == self.bindings.active_input:
            state = event.data["new_state"]
            if self.bindings.input_type == InputType.BUTTON:
                if state:
                    command = self._button.observe(state.state, state.attributes.get("event_type"),
                                                   restored=bool(state.attributes.get("restored")))
            else:
                valid = state and not state.attributes.get("restored")
                command = self._switch.observe(state.state if valid else None,
                                               state.last_changed if valid else None,
                                               self.config.double_window)
        self._update(command or Command())

    @callback
    def _deadline(self, _now) -> None:
        self._timer = None
        if self._running:
            self._update()

    @callback
    def _schedule_save(self) -> None:
        # Serialize our own debounced writes with explicit takeover changes.
        # A stale memory snapshot must never overwrite a freshly saved takeover flag.
        if self._save_timer is not None:
            self._save_timer()
        self._save_timer = async_call_later(self.hass, 1, self._save_due)

    @callback
    def _save_due(self, _now) -> None:
        self._save_timer = None
        if self._running:
            self.hass.async_create_task(self._save_memory(), f"{DOMAIN} {self.entry_id} storage")

    async def _save_memory(self) -> None:
        async with self._storage_lock:
            if not self._running:
                return
            try:
                await self._store.async_save(self._snapshot())
            except Exception as exc:
                self._storage_error = f"Storage save failed: {exc}"
            else:
                self._storage_error = None
        self._notify()

    @callback
    def _update(self, command: Command = Command()) -> None:
        sample = self._sample()
        if not self.config.enable or self.config.disable_periphery or not sample.actuator_available:
            self._switch.reset_pair()
        now = time()
        previous = self.decision.memory
        if self.bindings.door:
            contact = self.hass.states.get(self.bindings.door)
            level = self._binary(self.bindings.door) if contact and not contact.attributes.get("restored") else None
            self.decision = evaluate_door(self.config, previous, level, sample, command, now)
            self._startup_pending = not sample.actuator_available or self.decision.desired_pct is None
        elif self._startup_pending:
            self.decision = reconcile_start(self.config, previous, sample, now)
            self._startup_pending = self.decision.desired_pct is None
            if command != Command():
                self.decision = evaluate(self.config, self.decision.memory, sample, command, now)
                if self._startup_pending:
                    self.decision = reconcile_start(self.config, self.decision.memory, sample, now)
                    self._startup_pending = self.decision.desired_pct is None
        else:
            self.decision = evaluate(self.config, previous, sample, command, now)
        if self._timer is not None:
            self._timer()
            self._timer = None
        if self.decision.next_deadline is not None:
            self._timer = async_call_later(self.hass, max(0, self.decision.next_deadline - now), self._deadline)
        if not self.bindings.door and previous != self.decision.memory:
            self._schedule_save()
        self._refresh_output()
        self._notify()

    @callback
    def _refresh_output(self) -> None:
        actual = self.actual_pct
        target = self.output_pct
        key = (self._running and self.takeover and not self._startup_pending, target, actual is not None)
        if key != self._output_key:
            self._output_key = key
            self._generation += 1
            self.attempts = 0
            self._output_error = None
        self._wake.set()
        if key[0] and key[2] and target is not None:
            if self._matches(target, actual):
                self.last_confirmed_at = time()
                self._output_error = None
            elif self._worker is None or self._worker.done():
                # Later drift shares the original budget, even after confirmation.
                if self.attempts >= _MAX_ATTEMPTS:
                    if not self._output_error:
                        self._output_error = f"Actuator mismatch after {self.attempts} attempts ({target} %)."
                    return
                # HA can eagerly finish a service task before async_create_task returns.
                self._worker = self.hass.async_create_task(
                    self._run_output(), f"{DOMAIN} {self.entry_id} output", eager_start=False,
                )

    @staticmethod
    def _matches(target: int, actual: int | None) -> bool:
        return actual is not None and ((target == actual == 0) or (target > 0 and actual > 0 and abs(target - actual) <= 1))

    def _pending(self, generation: int, target: int) -> bool:
        return (generation == self._generation and self._running and self.takeover
                and not self._startup_pending and self.actual_pct is not None
                and self.output_pct == target and not self._matches(target, self.actual_pct))

    async def _run_output(self) -> None:
        try:
            while self._running and self.takeover:
                generation = self._generation
                target = self.output_pct
                if target is None or not self._pending(generation, target):
                    return
                while self.attempts < _MAX_ATTEMPTS:
                    if not self._pending(generation, target):
                        break
                    self.attempts += 1
                    self.last_command_at = time()
                    try:
                        async with asyncio.timeout(self.confirmation_timeout):
                            actor = self.bindings.actuator
                            payload = {"entity_id": actor}
                            if target and not self.bindings.relay:
                                payload["brightness_pct"] = target
                            await self.hass.services.async_call(
                                actor.partition(".")[0], "turn_on" if target else "turn_off", payload,
                                blocking=True,
                            )
                    except Exception as exc:
                        if generation == self._generation:
                            self._output_error = f"Actuator service failed: {exc}"
                    # State feedback or a new generation wakes this wait immediately.
                    try:
                        async with asyncio.timeout(self.confirmation_timeout):
                            while self._pending(generation, target):
                                self._wake.clear()
                                await self._wake.wait()
                    except TimeoutError:
                        pass
                    if not self._pending(generation, target):
                        break
                if self._pending(generation, target):
                    self._output_error = f"No confirmation after {self.attempts} attempts ({target} %)."
                elif generation == self._generation and self._matches(target, self.actual_pct):
                    self._output_error = None
                    self.last_confirmed_at = time()
                self._notify()
                if generation == self._generation:
                    return
        finally:
            self._worker = None
            self._refresh_output()

    async def async_command(self, command: Command) -> None:
        if not self._running:
            raise RuntimeError("Channel not running")
        self._switch.reset_pair()
        self._update(command)

    async def async_set_config(self, config: Config) -> None:
        validate_config(config)
        if self.config.double_window != config.double_window:
            self._switch.reset_pair()
        self.config = config
        if self._running:
            self._update()

    async def async_set_takeover(self, enabled: bool) -> None:
        if type(enabled) is not bool or not self._running:
            raise ValueError("Takeover requires a running channel and a boolean")
        self._takeover_revision += 1
        revision = self._takeover_revision
        if not enabled:
            self.takeover = False
            self._refresh_output()
            self._notify()
        async with self._storage_lock:
            if revision != self._takeover_revision or not self._running:
                return
            if enabled and (self._startup_pending or self.actual_pct is None):
                raise RuntimeError("Startup inputs or actuator feedback missing")
            try:
                await self._store.async_save(encode_state(PersistedState(self.decision.memory, enabled)))
            except Exception as exc:
                if enabled:
                    self.takeover = False
                    self._refresh_output()
                self._storage_error = f"Takeover persistence failed: {exc}"
                self._notify()
                raise RuntimeError(self._storage_error) from exc
            if revision == self._takeover_revision and self._running:
                self.takeover = enabled
                self._storage_error = None
                self._refresh_output()
                self._notify()
        if not enabled and self._worker is not None:
            await self._worker

    async def async_stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._takeover_revision += 1
        self._refresh_output()
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        if self._timer is not None:
            self._timer()
            self._timer = None
        if self._save_timer is not None:
            self._save_timer()
            self._save_timer = None
        if self._worker is not None:
            await self._worker
        try:
            async with self._storage_lock:
                await self._store.async_save(self._snapshot())
        except Exception as exc:
            self._storage_error = f"Storage save failed: {exc}"
        finally:
            owners = self.hass.data.get(_OWNERS, {})
            if owners.get(self._owner) is self:
                owners.pop(self._owner)
            self._listeners.clear()
