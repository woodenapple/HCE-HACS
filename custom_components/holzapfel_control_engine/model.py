"""Public value types for the deterministic light controller."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from math import isclose, isfinite
from typing import Mapping


class Mode(StrEnum):
    AUTO = "Auto"
    MANUAL = "Hand"


class InputType(StrEnum):
    SWITCH = "switch"
    BUTTON = "button"


class GestureAction(StrEnum):
    OFF = "Aus"
    TOGGLE_MANUAL = "Hand-Invertieren"
    FULL_LIGHT = "Volllicht"
    TOGGLE_MODE = "Betriebsart wechseln"


class Scene(StrEnum):
    FILM = "Film"
    ESSEN = "Essen"


class CommandKind(StrEnum):
    FILM = "film"
    ESSEN = "essen"
    NONE = "none"
    SELECT_AUTO = "select_auto"
    SELECT_MANUAL = "select_manual"
    MANUAL_SET = "manual_set"
    AUTO_ON = "auto_on"
    AUTO_OFF = "auto_off"
    SWITCH_EDGE = "switch_edge"
    SWITCH_DOUBLE = "switch_double"
    GESTURE_SINGLE = "gesture_single"
    GESTURE_DOUBLE = "gesture_double"
    GESTURE_LONG = "gesture_long"


HOME_MODES = ("Normal", "Ambient", "Nacht", "Reinigen", "Party", "Scharf", "Urlaub")
GESTURES = ("single", "double", "long")


@dataclass(frozen=True, slots=True)
class Config:
    lux_threshold: int = 300
    lux_hysteresis: int = 50
    lux_window: float = 2.0
    double_window: float = 1.0
    reentry_window: int = 10
    door_timeout: int = 60
    door_manual_timeout: int = 900
    manual_timeout: int = 1800
    auto_force_max: int = 300
    manual_on_pct: int = 100
    mode_brightness: Mapping[str, int] = field(default_factory=lambda: {
        "Normal": 100, "Ambient": 30, "Nacht": 10, "Reinigen": 100,
        "Party": 60, "Scharf": 0, "Urlaub": 0,
    })
    enable: bool = True
    ignore_presence: bool = False
    semi_auto: bool = False
    end_manual_on_absence: bool = False
    disable_periphery: bool = False
    film_pct: int = 0
    essen_pct: int = 0
    gestures: Mapping[str, GestureAction] = field(default_factory=lambda: {
        "single": GestureAction.TOGGLE_MANUAL,
        "double": GestureAction.FULL_LIGHT,
        "long": GestureAction.TOGGLE_MODE,
    })


@dataclass(frozen=True, slots=True)
class Sample:
    presence: bool | None = None
    person_count: int | None = None
    person_count_configured: bool = False
    lux: float | None = None
    home_mode: str | None = None
    external_auto: bool | None = False
    actual_pct: int | None = None
    actuator_available: bool = False
    automation_lock: bool | None = False


@dataclass(frozen=True, slots=True)
class Command:
    kind: CommandKind = CommandKind.NONE
    pct: int | None = None


@dataclass(frozen=True, slots=True)
class Memory:
    mode: Mode = Mode.AUTO
    manual_pct: int = 0
    manual_until: float | None = None
    force_until: float | None = None
    occupied: bool | None = None
    dark: bool | None = None
    presence_request: bool = False
    switch_request: bool = False
    blocked: bool = False
    lux_until: float | None = None
    reentry_until: float | None = None
    last_valid_home_mode: str | None = None
    was_enabled: bool = True
    scene: Scene | None = None
    automation_lock: bool | None = False
    held_pct: int | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    memory: Memory
    desired_pct: int | None
    next_deadline: float | None
    reason: str


def normalize_lux(value: object) -> float | None:
    """Return a finite nonnegative measurement or None; zero is a measurement."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if isfinite(number) and number >= 0 else None


def _validate_number(name: str, value: object, minimum: float, maximum: float,
                     step: float = 1) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}: expected a number")
    try:
        units = float(value) / step
    except OverflowError as exc:
        raise ValueError(f"{name}: out of range") from exc
    if (not isfinite(units) or not minimum <= value <= maximum
            or not isclose(units, round(units), rel_tol=0, abs_tol=1e-8)):
        raise ValueError(f"{name}: expected {minimum}..{maximum}, step {step}")


def validate_config(config: Config) -> None:
    """Reject incomplete, non-finite, or out-of-range channel parameters."""
    for name, lo, hi, step in (
        ("lux_threshold", 0, 10000, 1), ("lux_hysteresis", 0, 2000, 1),
        ("lux_window", 0, 10, 0.1), ("reentry_window", 0, 60, 1),
        ("door_timeout", 1, 86400, 1), ("door_manual_timeout", 1, 86400, 1),
        ("manual_timeout", 0, 86400, 1), ("auto_force_max", 1, 86400, 1),
        ("film_pct", 0, 100, 1), ("essen_pct", 0, 100, 1),
        ("manual_on_pct", 0, 100, 1), ("double_window", 0, 3, 0.1),
    ):
        _validate_number(name, getattr(config, name), lo, hi, step)
    for name in ("enable", "ignore_presence", "semi_auto", "end_manual_on_absence", "disable_periphery"):
        if type(getattr(config, name)) is not bool:
            raise ValueError(f"{name}: expected boolean")
    if not isinstance(config.mode_brightness, Mapping) or set(config.mode_brightness) != set(HOME_MODES):
        raise ValueError("mode_brightness: expected all seven home modes")
    for mode, value in config.mode_brightness.items():
        _validate_number(f"mode_brightness.{mode}", value, 0, 100)
    if not isinstance(config.gestures, Mapping) or set(config.gestures) != set(GESTURES):
        raise ValueError("gestures: expected single, double and long")
    for name, value in config.gestures.items():
        if not isinstance(value, str) or value not in tuple(GestureAction):
            raise ValueError(f"gestures.{name}: unknown gesture action")
