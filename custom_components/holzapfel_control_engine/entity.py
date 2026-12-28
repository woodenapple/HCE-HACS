"""Shared entity identity, state updates and atomic parameter edits."""

from __future__ import annotations

import asyncio

from homeassistant.const import Platform
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .configuration import SCHEMA_VERSION, config_from_options
from .runtime import DOMAIN


PLATFORMS = [Platform.LIGHT, Platform.NUMBER, Platform.SELECT, Platform.SWITCH,
             Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]


class ChannelManager:
    def __init__(self, hass, entry, runtime):
        self.hass = hass
        self.entry = entry
        self.runtime = runtime
        self._options_lock = asyncio.Lock()

    async def async_set_option(self, key, value):
        async with self._options_lock:
            options = {**self.entry.options, "schema_version": SCHEMA_VERSION, key: value}
            if key == "presence_behavior":
                if value not in ("full", "semi", "disabled"):
                    raise HomeAssistantError("Invalid presence behavior")
                options.pop(key)
                options.update(ignore_presence=value == "disabled", semi_auto=value == "semi")
            try:
                config = config_from_options(options)
            except ValueError as exc:
                raise HomeAssistantError(str(exc)) from exc
            self.hass.config_entries.async_update_entry(self.entry, options=options)
            await self.runtime.async_set_config(config)


class ChannelEntity(Entity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, manager: ChannelManager, key: str):
        self.manager = manager
        self.runtime = manager.runtime
        self.key = key
        self._attr_unique_id = f"{manager.entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, manager.entry.entry_id)},
                                            name=manager.entry.title, manufacturer="Holzapfel", model="HCE Light Module")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.runtime.async_add_listener(self._changed))

    @callback
    def _changed(self):
        self.async_write_ha_state()
