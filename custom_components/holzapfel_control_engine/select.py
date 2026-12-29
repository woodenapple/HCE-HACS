"""Operating mode and momentary-button gesture parameters."""

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory

from .configuration import GESTURE_KEYS, option_value
from .entity import ChannelEntity
from .model import Command, CommandKind, GestureAction, Mode, Scene


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.runtime_data.runtime.bindings.door:
        return
    async_add_entities([ChannelMode(entry.runtime_data, "mode"),
                        ChannelScene(entry.runtime_data, "scene"),
                        ChannelPresence(entry.runtime_data, "presence_behavior"),
                        *[ChannelGesture(entry.runtime_data, key) for key in GESTURE_KEYS]])


class ChannelMode(ChannelEntity, SelectEntity):
    _hce_platform = "select"
    _attr_options = [mode.value for mode in Mode]

    @property
    def current_option(self):
        return self.runtime.decision.memory.mode.value

    async def async_select_option(self, option):
        mode = Mode(option)
        kind = CommandKind.SELECT_AUTO if mode is Mode.AUTO else CommandKind.SELECT_MANUAL
        await self.runtime.async_command(Command(kind))


class ChannelScene(ChannelEntity, SelectEntity):
    _hce_platform = "select"
    _attr_options = ["Auto", Scene.FILM.value, Scene.ESSEN.value]

    @property
    def current_option(self):
        scene = self.runtime.decision.memory.scene
        return scene.value if scene else "Auto"

    async def async_select_option(self, option):
        kind = {"Auto": CommandKind.SELECT_AUTO, "Film": CommandKind.FILM, "Essen": CommandKind.ESSEN}[option]
        await self.runtime.async_command(Command(kind))


class ChannelPresence(ChannelEntity, SelectEntity):
    _hce_platform = "select"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = ["full", "semi", "disabled"]

    @property
    def current_option(self):
        config = self.runtime.config
        if config.ignore_presence:
            return "disabled"
        return "semi" if config.semi_auto else "full"

    async def async_select_option(self, option):
        await self.manager.async_set_option(self.key, option)


class ChannelGesture(ChannelEntity, SelectEntity):
    _hce_platform = "select"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = [action.value for action in GestureAction]

    @property
    def current_option(self):
        return option_value(self.runtime.config, self.key)

    async def async_select_option(self, option):
        await self.manager.async_set_option(self.key, GestureAction(option).value)
