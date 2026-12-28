"""Versioned, JSON-compatible state. Storage I/O is left to the HA adapter."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from math import isfinite
from typing import Mapping

from .model import HOME_MODES, Memory, Mode, Scene


SCHEMA_VERSION = 1
_TRANSIENT = {"switch_request", "automation_lock", "held_pct"}
_MEMORY_KEYS = frozenset(field.name for field in fields(Memory)) - _TRANSIENT
_DEADLINE_LIMITS = {
    "manual_until": 86400,
    "force_until": 86400,
    "lux_until": 10,
    "reentry_until": 60,
}


@dataclass(frozen=True, slots=True)
class PersistedState:
    memory: Memory
    takeover: bool


def encode_state(state: PersistedState) -> dict[str, object]:
    memory = asdict(state.memory)
    for key in _TRANSIENT:
        del memory[key]
    # Playback can outlast presence. The suspended request is not startup evidence.
    if state.memory.automation_lock is not False and state.memory.occupied is False:
        memory["presence_request"] = False
    if state.memory.scene is None:
        del memory["scene"]  # Keep the exact legacy format on channels without a scene.
    else:
        memory["scene"] = state.memory.scene.value
    memory["mode"] = state.memory.mode.value
    return {"version": SCHEMA_VERSION, "memory": memory, "takeover": state.takeover}


def _finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def decode_state(raw: object, now: float) -> PersistedState | None:
    """Reject corrupt/future schemas; never assume takeover after invalid storage.

    An impossible future deadline (e.g. after a large backwards clock jump)
    is also invalid. Expired deadlines are valid and evaluated by the controller.
    """
    if not _finite_number(now) or now < 0 or not isinstance(raw, Mapping):
        return None
    if set(raw) != {"version", "memory", "takeover"}:
        return None
    if type(raw["version"]) is not int or raw["version"] != SCHEMA_VERSION:
        return None
    if type(raw["takeover"]) is not bool:
        return None
    memory = raw["memory"]
    # 0.7.0 briefly wrote the transient field as part of schema 1.
    if isinstance(memory, Mapping) and "switch_request" in memory:
        if type(memory["switch_request"]) is not bool:
            return None
        memory = dict(memory)
        del memory["switch_request"]
    if isinstance(memory, Mapping) and "scene" not in memory:
        memory = dict(memory, scene=None)
    if not isinstance(memory, Mapping) or set(memory) != _MEMORY_KEYS:
        return None
    try:
        mode = Mode(memory["mode"])
        scene = Scene(memory["scene"]) if memory["scene"] is not None else None
        if scene and mode != Mode.AUTO:
            return None
    except (ValueError, TypeError):
        return None
    pct = memory["manual_pct"]
    if type(pct) is not int or not 0 <= pct <= 100:
        return None
    for field in ("occupied", "dark"):
        if memory[field] is not None and type(memory[field]) is not bool:
            return None
    for field in ("presence_request", "blocked", "was_enabled"):
        if type(memory[field]) is not bool:
            return None
    home_mode = memory["last_valid_home_mode"]
    if home_mode is not None and (not isinstance(home_mode, str) or home_mode not in HOME_MODES):
        return None
    for field, max_duration in _DEADLINE_LIMITS.items():
        deadline = memory[field]
        if deadline is not None and (not _finite_number(deadline) or not 0 <= deadline <= now + max_duration):
            return None
    # These contradictions cannot be produced by evaluated controller state.
    if mode is Mode.AUTO and (pct != 0 or memory["manual_until"] is not None):
        return None
    if mode is Mode.MANUAL and any(memory[field] is not None for field in ("force_until", "lux_until", "reentry_until")):
        return None
    if memory["presence_request"] and (memory["occupied"] is False or memory["blocked"]):
        return None
    values = dict(memory)
    values["mode"] = mode
    values["scene"] = scene
    return PersistedState(Memory(**values), raw["takeover"])
