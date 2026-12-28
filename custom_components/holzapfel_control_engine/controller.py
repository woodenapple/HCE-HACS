"""Deterministic, event-driven lighting logic. No Home Assistant imports."""

from __future__ import annotations

from dataclasses import replace
from math import isfinite

from .model import (
    Command, CommandKind, Config, Decision, GestureAction, Memory, Mode, Sample, Scene,
    normalize_lux, validate_config,
)


def _active(until: float | None, now: float) -> bool:
    return until is not None and now < until


def _effective_presence(config: Config, sample: Sample) -> bool | None:
    if config.ignore_presence:
        return False
    presence = sample.presence if type(sample.presence) is bool else None
    if not sample.person_count_configured:
        return presence
    count = sample.person_count
    count_valid = type(count) is int and count >= 0
    if presence is True or (count_valid and count > 0):
        return True
    if presence is False and count_valid and count == 0:
        return False
    return None


def _actual_pct(sample: Sample) -> int | None:
    value = sample.actual_pct
    if sample.actuator_available and type(value) is int and 0 <= value <= 100:
        return value
    return None


def _observed(config: Config, previous: Memory, sample: Sample) -> tuple[Memory, bool]:
    lux = normalize_lux(sample.lux)
    dark = previous.dark
    if lux is not None:
        threshold = config.lux_threshold + (config.lux_hysteresis if dark is True else 0)
        dark = lux <= threshold
    home_mode = previous.last_valid_home_mode
    if isinstance(sample.home_mode, str) and sample.home_mode in config.mode_brightness:
        home_mode = sample.home_mode
    return (
        replace(previous, occupied=_effective_presence(config, sample), dark=dark,
                last_valid_home_mode=home_mode, was_enabled=config.enable),
        lux is not None,
    )


def _request_on_entry(config: Config, state: Memory, lux_valid: bool, now: float,
                      bypass_lux: bool) -> Memory:
    if config.semi_auto:
        return replace(state, presence_request=False, lux_until=None, reentry_until=None)
    requested = bypass_lux or (lux_valid and state.dark is True)
    deadline = now + config.lux_window if not requested and config.lux_window > 0 else None
    return replace(state, presence_request=requested, reentry_until=None, lux_until=deadline)


def _presence_transition(config: Config, previous: Memory, state: Memory,
                         sample: Sample, now: float, lux_valid: bool) -> Memory:
    """Evaluate one occupied phase; retain a latched request despite changing lux."""
    if not config.enable or not previous.was_enabled:
        return replace(state, presence_request=False, blocked=False,
                       lux_until=None, reentry_until=None, force_until=None)
    if config.semi_auto and not config.ignore_presence:
        return replace(state, presence_request=False,
                       lux_until=None, reentry_until=None, blocked=False if state.occupied is False else state.blocked)
    if config.ignore_presence:
        return replace(state, presence_request=False, blocked=False,
                       lux_until=None, reentry_until=None)

    state = replace(state,
                    lux_until=state.lux_until if _active(state.lux_until, now) else None,
                    reentry_until=state.reentry_until if _active(state.reentry_until, now) else None)
    if state.occupied is False:
        actual = _actual_pct(sample)
        reentry = state.reentry_until
        if (previous.occupied is True and previous.presence_request
                and actual is not None and actual > 0 and state.mode is Mode.AUTO
                and not state.blocked and config.reentry_window > 0):
            reentry = now + config.reentry_window
        return replace(state, presence_request=False, blocked=False,
                       lux_until=None, reentry_until=reentry)

    if state.mode is Mode.MANUAL or state.blocked:
        return replace(state, lux_until=None, reentry_until=None)
    if state.occupied is not True:
        return state
    if previous.occupied is False:
        return _request_on_entry(config, state, lux_valid, now, state.reentry_until is not None)
    if state.lux_until is not None and lux_valid and state.dark is True:
        return replace(state, presence_request=True, lux_until=None)
    return state


def _target(config: Config, state: Memory, sample: Sample,
            lux_valid: bool) -> tuple[int | None, str]:
    if not config.enable:
        return 0, "disabled"
    if state.scene is not None:
        pct = config.film_pct if state.scene is Scene.FILM else config.essen_pct
        return int(pct), "scene"
    if state.mode is Mode.MANUAL:
        return state.manual_pct, "manual"
    if state.blocked:
        return 0, "auto_blocked"
    if state.last_valid_home_mode is None:
        return None, "home_mode_unknown"
    if state.force_until is not None:
        return int(config.mode_brightness[state.last_valid_home_mode]), "auto_force"
    if state.switch_request:
        return int(config.mode_brightness[state.last_valid_home_mode]), "switch_request"
    if state.presence_request:
        return int(config.mode_brightness[state.last_valid_home_mode]), "presence_request"
    if sample.external_auto is True and lux_valid and state.dark is True:
        return int(config.mode_brightness[state.last_valid_home_mode]), "external_auto"
    if state.occupied is None:
        return None, "occupancy_unknown"
    if state.occupied and not config.semi_auto and not lux_valid:
        return None, "lux_unknown"
    return 0, "no_request"


def _manual_on(config: Config) -> int:
    return int(config.manual_on_pct) or 100


def _enter_manual(config: Config, state: Memory, pct: int, now: float) -> Memory:
    return replace(state, scene=None, switch_request=False, mode=Mode.MANUAL, manual_pct=pct,
                   manual_until=now + config.manual_timeout if config.manual_timeout else None,
                   force_until=None, lux_until=None, reentry_until=None)


def _enter_auto(state: Memory) -> Memory:
    return replace(state, scene=None, switch_request=False, mode=Mode.AUTO, manual_pct=0, manual_until=None,
                   force_until=None, blocked=False)


def _select_manual(config: Config, state: Memory, sample: Sample,
                   lux_valid: bool, now: float) -> Memory:
    target, _ = _target(config, state, sample, lux_valid)
    actual = _actual_pct(sample)
    if target is not None and target > 0:
        return _enter_manual(config, state, target, now)
    if actual is not None and actual > 0:
        return _enter_manual(config, state, actual, now)
    if target == 0 or actual == 0:
        return _enter_manual(config, state, 0, now)
    return state  # Neither the target nor the actuator provides a usable state.


def _validate_command(command: Command) -> CommandKind:
    try:
        kind = CommandKind(command.kind)
    except (ValueError, TypeError) as exc:
        raise ValueError("command: unknown kind") from exc
    if command.pct is not None and (kind is not CommandKind.MANUAL_SET
            or type(command.pct) is not int or not 0 <= command.pct <= 100):
        raise ValueError("command.pct: expected 0..100 for MANUAL_SET")
    return kind


def _apply_command(config: Config, state: Memory, sample: Sample, command: Command,
                   kind: CommandKind, lux_valid: bool, now: float) -> Memory:
    if not config.enable or config.disable_periphery or kind is CommandKind.NONE:
        return state
    if kind in (CommandKind.FILM, CommandKind.ESSEN):
        return replace(_enter_auto(state), scene=Scene.FILM if kind is CommandKind.FILM else Scene.ESSEN,
                       presence_request=False, lux_until=None, reentry_until=None)
    gesture_name = {CommandKind.GESTURE_SINGLE: "single", CommandKind.GESTURE_DOUBLE: "double",
                    CommandKind.GESTURE_LONG: "long"}.get(kind)
    if kind in (CommandKind.SWITCH_EDGE, CommandKind.SWITCH_DOUBLE):
        actual = _actual_pct(sample)
        if actual is None:
            return state
        # A single edge exits manual mode with Auto OFF, even before feedback.
        turn_off = actual > 0 or state.switch_request or (state.mode is Mode.MANUAL and state.manual_pct > 0)
        double = kind is CommandKind.SWITCH_DOUBLE
        if config.ignore_presence and (double or not turn_off):
            # Capture the profile once. A missing or zero profile must not force full light.
            pct = 100 if double else config.mode_brightness.get(state.last_valid_home_mode)
            if not pct:
                return state
            return replace(_enter_manual(config, state, int(pct), now), manual_until=None)
        if double:
            return _enter_manual(config, state, 100, now)
        state = _enter_auto(state)
        if not turn_off and config.semi_auto and not config.ignore_presence and state.occupied is True:
            return replace(state, switch_request=True)
        kind = CommandKind.AUTO_OFF if turn_off else CommandKind.AUTO_ON
    if gesture_name is not None:
        action = GestureAction(config.gestures[gesture_name])
        if action is GestureAction.OFF:
            return state
        if action is GestureAction.TOGGLE_MANUAL:
            actual = _actual_pct(sample)
            return state if actual is None else _enter_manual(config, state, 0 if actual > 0 else _manual_on(config), now)
        if action is GestureAction.FULL_LIGHT:
            return _enter_manual(config, state, 100, now)
        kind = CommandKind.SELECT_AUTO if state.mode is Mode.MANUAL else CommandKind.SELECT_MANUAL

    if kind is CommandKind.SELECT_AUTO:
        auto = _enter_auto(state)
        if state.mode is Mode.MANUAL or state.scene is not None:
            if state.occupied is not True:
                return replace(auto, presence_request=False)
            # The lamp itself may explain a high lux reading. Use confirmed feedback.
            actual = _actual_pct(sample)
            return _request_on_entry(config, auto, lux_valid, now, actual is not None and actual > 0)
        return auto
    if kind is CommandKind.SELECT_MANUAL:
        return _select_manual(config, state, sample, lux_valid, now)
    if kind is CommandKind.MANUAL_SET:
        return _enter_manual(config, state, _manual_on(config) if command.pct is None else command.pct, now)
    if kind is CommandKind.AUTO_ON:
        if state.mode is Mode.MANUAL:
            return _enter_manual(config, state, state.manual_pct or _manual_on(config), now)
        return replace(state, scene=None, switch_request=False, blocked=False, force_until=now + config.auto_force_max)
    if kind is CommandKind.AUTO_OFF:
        if state.mode is Mode.MANUAL:
            return _enter_manual(config, state, 0, now)
        return replace(state, scene=None, switch_request=False, force_until=None, presence_request=False, blocked=state.occupied is not False,
                       lux_until=None, reentry_until=None)
    return state


def _decision(config: Config, state: Memory, sample: Sample, lux_valid: bool, now: float) -> Decision:
    if config.enable and state.automation_lock is not False:
        reason = "automation_locked" if state.automation_lock else "lock_unknown"
        return Decision(state, state.held_pct, None, reason)
    target, reason = _target(config, state, sample, lux_valid)
    deadlines = (state.lux_until, state.reentry_until,
                 state.manual_until if state.mode is Mode.MANUAL else None,
                 state.force_until if state.mode is Mode.AUTO else None) if config.enable else ()
    return Decision(state, target, min((d for d in deadlines if _active(d, now)), default=None), reason)


def evaluate(config: Config, previous: Memory, sample: Sample, command: Command,
             now: float) -> Decision:
    """Evaluate a sample at an explicitly supplied time, without changing its inputs."""
    validate_config(config)
    if isinstance(now, bool) or not isinstance(now, (float, int)) or not isfinite(now):
        raise ValueError("now: expected a finite timestamp")
    kind = _validate_command(command)
    state, lux_valid = _observed(config, previous, sample)
    # A missing lock signal must not release a scene or cause an automatic write.
    lock = sample.automation_lock if type(sample.automation_lock) is bool else None
    if config.enable and (lock is not False or
                          (previous.automation_lock is not False and state.occupied is None)):
        held = previous.held_pct if previous.held_pct is not None else _actual_pct(sample)
        updated = _apply_command(config, state, sample, command, kind, lux_valid, now)
        if updated is not state:
            held, _ = _target(config, updated, sample, lux_valid)
        state = replace(updated, automation_lock=lock if lock is not False else None, held_pct=held)
        return _decision(config, state, sample, lux_valid, now)

    if previous.automation_lock is not False:
        # Evaluate an arrival missed during playback without losing an existing request.
        if state.occupied is True and not state.presence_request:
            previous = replace(previous, occupied=False)
        state = replace(state, automation_lock=False, held_pct=None)
    if not _active(state.force_until, now):
        state = replace(state, force_until=None)
    if (not config.enable or not config.semi_auto or config.ignore_presence
            or state.occupied is False):
        state = replace(state, switch_request=False)
    if state.scene is None:
        state = _presence_transition(config, previous, state, sample, now, lux_valid)
    elif not config.enable:
        state = _enter_auto(state)
    state = _apply_command(config, state, sample, command, kind, lux_valid, now)
    if config.enable and state.occupied is False:
        active_presence = not config.ignore_presence
        if active_presence and state.scene is not None:
            state = _enter_auto(state)
        if active_presence and (config.semi_auto or config.end_manual_on_absence):
            state = replace(state, force_until=None)
        expired = state.manual_until is not None and now >= state.manual_until
        if state.mode is Mode.MANUAL and (expired or (active_presence and config.end_manual_on_absence)):
            state = _enter_auto(state)
    return _decision(config, state, sample, lux_valid, now)


def reconcile_start(config: Config, previous: Memory, sample: Sample, now: float) -> Decision:
    """Restore persistent intent, not transient sensor evidence or short windows.

    A restart cannot prove uninterrupted presence. A fresh, valid dark measurement
    may authorize a new request; a historic lux latch never does. The runtime has
    to wait for valid startup inputs and actuator feedback before taking over.
    """
    forgotten = replace(previous, automation_lock=False, held_pct=None, switch_request=False, occupied=None, dark=None, presence_request=False,
                        lux_until=None, reentry_until=None)
    result = evaluate(config, forgotten, sample, Command(), now)
    state = result.memory
    valid_lux = normalize_lux(sample.lux) is not None
    if (config.enable and state.automation_lock is False and state.scene is None
            and not config.semi_auto and previous.was_enabled and state.mode is Mode.AUTO
            and state.occupied is True and not state.blocked and valid_lux
            and state.dark is True):
        state = replace(state, presence_request=True)
    result = _decision(config, state, sample, valid_lux, now)
    if _actual_pct(sample) is None:
        return replace(result, desired_pct=None, reason="startup_actuator_unknown")
    if config.enable and state.mode is Mode.AUTO:
        if state.occupied is None:
            return replace(result, desired_pct=None, reason="startup_occupancy_unknown")
        if not isinstance(sample.home_mode, str) or sample.home_mode not in config.mode_brightness:
            return replace(result, desired_pct=None, reason="startup_home_mode_unknown")
    return result


def evaluate_door(config: Config, previous: Memory, opened: bool | None, sample: Sample,
                  command: Command, now: float) -> Decision:
    """Only a confirmed opening starts a cycle. One deadline owns the output."""
    validate_config(config)
    kind = _validate_command(command)
    if type(opened) is not bool:
        opened = None
    idle = Memory(occupied=opened, was_enabled=config.enable)
    if not config.enable:
        return Decision(idle, 0, None, "disabled")

    manual = previous.mode is Mode.MANUAL
    until = previous.manual_until if manual else previous.force_until
    pct = previous.manual_pct if manual else 100
    closing = opened is False and previous.occupied is not False
    if closing:
        return Decision(idle, 0, None, "door_closed")
    if opened is True and previous.occupied is False and not (manual and _active(until, now)):
        manual, pct, until = False, 100, now + config.door_timeout

    if not config.disable_periphery:
        if kind in (CommandKind.SWITCH_EDGE, CommandKind.SWITCH_DOUBLE):
            actual = _actual_pct(sample)
            if actual is not None:
                kind = CommandKind.AUTO_OFF if _active(until, now) or actual else CommandKind.MANUAL_SET
        if kind is CommandKind.AUTO_OFF or (kind is CommandKind.MANUAL_SET and command.pct == 0):
            return Decision(replace(idle, blocked=True), 0, None, "door_off")
        if kind is CommandKind.MANUAL_SET:
            manual, pct, until = True, command.pct or _manual_on(config), now + config.door_manual_timeout
        elif kind is CommandKind.AUTO_ON:
            manual, pct, until = False, 100, now + config.door_timeout

    if _active(until, now):
        if manual:
            state = replace(idle, mode=Mode.MANUAL, manual_pct=pct, manual_until=until)
        else:
            state = replace(idle, force_until=until)
        return Decision(state, pct, until, "door_manual" if manual else "door_auto")
    if opened is None and until is None and not previous.blocked:
        return Decision(idle, None, None, "door_unknown")
    return Decision(replace(idle, blocked=opened is not False), 0, None, "door_idle")
