"""Lifecycle of an independent HCE light module instance."""


async def async_setup_entry(hass, entry):
    from homeassistant.exceptions import ConfigEntryError
    from homeassistant.helpers.translation import async_get_translations

    from .configuration import bindings_from_data, config_from_options, physical_actor, validate_bindings
    from .entity import ChannelManager, PLATFORMS
    from .runtime import ChannelRuntime, DOMAIN

    try:
        if validate_bindings(hass, dict(entry.data), require_states=False):
            raise ValueError("Invalid or recursive channel routing")
        bindings = bindings_from_data(entry.data)
        runtime = ChannelRuntime(hass, entry.entry_id, bindings, config_from_options(entry.options),
                                 owner=physical_actor(hass, bindings.actuator))
        await runtime.async_start()
    except ValueError as exc:
        raise ConfigEntryError(str(exc)) from exc
    try:
        translations = await async_get_translations(hass, hass.config.language, "entity", {DOMAIN})
    except Exception:
        translations = {}
    entry.runtime_data = ChannelManager(hass, entry, runtime, translations)
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        await entry.runtime_data.visibility.async_sync(bindings.actuator, runtime.takeover)
    except BaseException:
        await runtime.async_stop()
        raise
    return True


async def async_unload_entry(hass, entry):
    from .entity import PLATFORMS

    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.runtime.async_stop()
    return True


async def async_remove_entry(hass, entry):
    from homeassistant.helpers.storage import Store
    from .runtime import DOMAIN

    from .visibility import ActorVisibility

    await ActorVisibility(hass, entry.entry_id).async_release()
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()
