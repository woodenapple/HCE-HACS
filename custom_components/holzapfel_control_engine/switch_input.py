"""Normalize maintained switch edges and momentary HA event entities."""

from __future__ import annotations

from datetime import datetime, timedelta

from .model import Command, CommandKind


class SwitchInput:
    """Use exactly one input-state stream, not simultaneous click events.

    Instantiate and seed from the current input state on each runtime start.
    Feed state changes in order, even while the channel is disabled. Neither
    the first observed level nor return from an invalid state is an edge.
    The controller resolves the resulting command against actual light feedback.
    """

    def __init__(self) -> None:
        self._level: str | None = None
        self._first: datetime | None = None

    def reset_pair(self) -> None:
        self._first = None

    def observe(self, state: str | None, stamp: datetime | None = None,
                window: float = 0) -> Command | None:
        previous = self._level
        self._level = state if state in ("on", "off") else None
        if self._level is None or previous is None:
            self.reset_pair()
            return None
        if previous == self._level:
            return None
        first = self._first
        self._first = stamp if window else None
        if first and stamp and timedelta(0) < stamp - first <= timedelta(seconds=window):
            self.reset_pair()
            return Command(CommandKind.SWITCH_DOUBLE)
        return Command(CommandKind.SWITCH_EDGE)


class ButtonInput:
    """Consume only new event timestamps, never a restored or repeated event.

    HA event entities expose the time of the last event as their state and
    the gesture in the event_type attribute. Use a high-water mark even while
    the controller is disabled, so old gestures cannot be replayed later.
    """

    _GESTURES = {
        "single_push": CommandKind.GESTURE_SINGLE, "single": CommandKind.GESTURE_SINGLE,
        "double_push": CommandKind.GESTURE_DOUBLE, "double": CommandKind.GESTURE_DOUBLE,
        "long_push": CommandKind.GESTURE_LONG, "long": CommandKind.GESTURE_LONG,
    }

    def __init__(self, started_at: float) -> None:
        self._last = started_at

    def observe(self, state: str | None, event_type: str | None, *, restored: bool = False) -> Command | None:
        if not isinstance(state, str):
            return None
        try:
            dt = datetime.fromisoformat(state)
            if dt.tzinfo is None:
                return None
            stamp = dt.timestamp()
        except (ValueError, OverflowError, OSError):
            return None
        if stamp <= self._last:
            return None
        self._last = stamp
        kind = self._GESTURES.get(event_type) if isinstance(event_type, str) else None
        return Command(kind) if kind is not None and not restored else None
