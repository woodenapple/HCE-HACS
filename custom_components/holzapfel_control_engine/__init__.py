"""Holzapfel Control Engine: dispatch one config entry per module instance."""

from enum import StrEnum


class ModuleType(StrEnum):
    LIGHT = "light"


def module_type(data) -> ModuleType:
    return ModuleType(data.get("module_type", ModuleType.LIGHT.value))


def _module(entry):
    kind = module_type(entry.data)
    if kind is ModuleType.LIGHT:
        from . import light_module
        return light_module
    raise ValueError(f"Unsupported HCE module: {kind}")


async def async_setup(hass, config):
    from .migration import async_register_migration
    async_register_migration(hass)
    return True


async def async_setup_entry(hass, entry):
    from homeassistant.exceptions import ConfigEntryError

    try:
        module = _module(entry)
    except ValueError as exc:
        raise ConfigEntryError(str(exc)) from exc
    return await module.async_setup_entry(hass, entry)


async def async_unload_entry(hass, entry):
    return await _module(entry).async_unload_entry(hass, entry)


async def async_remove_entry(hass, entry):
    try:
        module = _module(entry)
    except ValueError:
        # An unsupported module cannot have a running instance in this version.
        return
    await module.async_remove_entry(hass, entry)
