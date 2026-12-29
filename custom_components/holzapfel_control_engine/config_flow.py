"""Create one channel per physical light actuator; reconfiguration closes the output gate."""

from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector

from .configuration import BINDING_DOMAINS, actor_unique_id, validate_bindings
from .model import InputType
from .naming import IdentityError, checked_identity, identity_from_entry, object_id
from . import ModuleType, module_type
from .runtime import DOMAIN, relay_mode


def _schema(defaults: dict):
    fields = {
        vol.Required("room", default=defaults.get("room", "")): selector.TextSelector(),
        vol.Optional("instance", default=defaults.get("instance", "")): selector.TextSelector(),
        vol.Required("automation_type", default=defaults.get("automation_type", "presence")):
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=["presence", "door"], translation_key="automation_type",
                mode=selector.SelectSelectorMode.DROPDOWN)),
        vol.Required("input_type", default=defaults.get("input_type", InputType.SWITCH.value)):
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=[kind.value for kind in InputType], translation_key="input_type",
                mode=selector.SelectSelectorMode.DROPDOWN)),
    }
    for key, domains in BINDING_DOMAINS.items():
        marker = vol.Required if key == "actuator" else vol.Optional
        args = {"description": {"suggested_value": defaults[key]}} if defaults.get(key) else {}
        fields[marker(key, **args)] = selector.EntitySelector(selector.EntitySelectorConfig(domain=domains))
    return vol.Schema(fields)


class HCEConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=[kind.value for kind in ModuleType])

    async def async_step_light(self, user_input=None):
        return await self._form("light", user_input)

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        try:
            kind = module_type(entry.data)
        except ValueError:
            return self.async_abort(reason="unsupported_module")
        if kind is ModuleType.LIGHT:
            return await self._form("reconfigure", user_input, entry)
        return self.async_abort(reason="unsupported_module")

    async def _form(self, step, user_input, entry=None):
        errors = {}
        defaults = dict(entry.data) if entry else {}
        if entry:
            defaults.update(identity_from_entry(entry.data, entry.title).fields())
        if user_input is not None:
            defaults = user_input
            data = {key: user_input[key] for key in BINDING_DOMAINS if user_input.get(key)}
            data["input_type"] = user_input.get("input_type", InputType.SWITCH.value)
            if user_input.get("automation_type", "presence") != "presence":
                data["automation_type"] = user_input["automation_type"]
            data["module_type"] = ModuleType.LIGHT.value
            errors = validate_bindings(self.hass, data)
            try:
                identity = checked_identity(user_input.get("room", ""), ModuleType.LIGHT.value,
                                            user_input.get("instance", ""))
            except IdentityError as exc:
                errors[exc.field] = "invalid_" + exc.field
            else:
                data.update(identity.fields())
            if not errors:
                data["relay"] = relay_mode(self.hass.states.get(data["actuator"]))
                uid = actor_unique_id(self.hass, data["actuator"])
                if any(other.entry_id != (entry.entry_id if entry else None)
                       and (other.unique_id == uid or other.data.get("actuator") == data["actuator"])
                       for other in self._async_current_entries()):
                    return self.async_abort(reason="already_configured")
                if any(other.entry_id != (entry.entry_id if entry else None)
                       and object_id(identity_from_entry(other.data, other.title)) == object_id(identity)
                       for other in self._async_current_entries()):
                    return self.async_show_form(step_id=step, data_schema=_schema(defaults),
                                                errors={"base": "duplicate_identity"})
                await self.async_set_unique_id(uid)
                if entry is None:
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=identity.title, data=data)
                # Do not silently retain output permission across a wiring change.
                runtime_data = getattr(entry, "runtime_data", None)
                if runtime_data is None:
                    errors["base"] = "channel_not_loaded"
                else:
                    try:
                        await runtime_data.async_set_takeover(False)
                    except (RuntimeError, ValueError):
                        errors["base"] = "takeover_storage_failed"
                    else:
                        return self.async_update_reload_and_abort(entry, data=data, title=identity.title, unique_id=uid)
        return self.async_show_form(step_id=step, data_schema=_schema(defaults), errors=errors)
