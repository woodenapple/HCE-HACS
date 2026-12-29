"""Read-only output, decision and deadline diagnostics."""

from datetime import datetime, timezone

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory

from .entity import ChannelEntity


def _timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc) if value is not None else None


VALUES = {
    "desired_pct": lambda r: r.output_pct,
    "actual_pct": lambda r: r.actual_pct,
    "reason": lambda r: r.decision.reason,
    "error_text": lambda r: r.error or "none",
    "manual_until": lambda r: _timestamp(r.decision.memory.manual_until),
    "force_until": lambda r: _timestamp(r.decision.memory.force_until),
    "last_confirmed": lambda r: _timestamp(r.last_confirmed_at),
    "last_command": lambda r: _timestamp(r.last_command_at),
    "attempts": lambda r: r.attempts,
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ChannelSensor(entry.runtime_data, key) for key in VALUES])


class ChannelSensor(ChannelEntity, SensorEntity):
    _hce_platform = "sensor"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, manager, key):
        super().__init__(manager, key)
        if key in ("desired_pct", "actual_pct"):
            self._attr_native_unit_of_measurement = "%"
        if key in ("manual_until", "force_until", "last_confirmed", "last_command"):
            self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self):
        return VALUES[self.key](self.runtime)
