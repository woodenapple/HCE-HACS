"""Versioned per-channel parameters and validated entity routing."""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any

from homeassistant.helpers import entity_registry as er

from .model import Config, GestureAction, InputType, validate_config
from .runtime import DOMAIN, ChannelBindings, relay_mode


SCHEMA_VERSION = 1
BINDING_DOMAINS = {
    "actuator": ["light", "switch"],
    "door": ["binary_sensor", "input_boolean"],
    "presence": ["binary_sensor", "input_boolean"],
    "lux": ["sensor", "input_number"],
    "home_mode": ["input_select", "select", "sensor"],
    "switch_input": ["binary_sensor", "input_boolean"],
    "button_input": ["event"],
    "person_count": ["sensor", "input_number"],
    "automation_lock": ["binary_sensor", "input_boolean", "switch"],
    "external_auto": ["binary_sensor", "input_boolean", "switch"],
}
REQUIRED_BINDINGS = ("actuator", "presence", "lux", "home_mode")
PROFILES = {f"brightness_{mode.lower()}": mode for mode in Config().mode_brightness}
GESTURE_KEYS = {f"gesture_{name}": name for name in Config().gestures}
BOOLEAN_KEYS = ("enable", "ignore_presence", "disable_periphery", "end_manual_on_absence")


@dataclass(frozen=True)
class NumberSpec:
    minimum: float
    maximum: float
    step: float = 1
    unit: str | None = None


NUMBERS = {
    "door_timeout": NumberSpec(1, 86400, 1, "s"),
    "door_manual_timeout": NumberSpec(1, 86400, 1, "s"),
    "lux_threshold": NumberSpec(0, 10000, 1, "lx"),
    "lux_hysteresis": NumberSpec(0, 2000, 1, "lx"),
    "double_window": NumberSpec(0, 3, 0.1, "s"),
    "lux_window": NumberSpec(0, 10, 0.1, "s"),
    "reentry_window": NumberSpec(0, 60, 1, "s"),
    "manual_timeout": NumberSpec(0, 86400, 1, "s"),
    "auto_force_max": NumberSpec(1, 86400, 1, "s"),
    "film_pct": NumberSpec(0, 100, 1, "%"),
    "essen_pct": NumberSpec(0, 100, 1, "%"),
    "manual_on_pct": NumberSpec(0, 100, 1, "%"),
    **{key: NumberSpec(0, 100, 1, "%") for key in PROFILES},
}


def bindings_from_data(data: dict[str, Any]) -> ChannelBindings:
    return ChannelBindings(**{field.name: data.get(field.name) for field in fields(ChannelBindings)
                              if field.name != "input_type" and field.name in data},
                           input_type=InputType(data.get("input_type", InputType.SWITCH)))


def config_from_options(options) -> Config:
    if options.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
        raise ValueError("Unsupported parameter schema")
    config = Config()
    scalar = {key: options.get(key, getattr(config, key)) for key in (*BOOLEAN_KEYS, "semi_auto", *NUMBERS) if key not in PROFILES}
    config = replace(config, **scalar,
        mode_brightness={mode: options.get(key, config.mode_brightness[mode]) for key, mode in PROFILES.items()},
        gestures={name: GestureAction(options.get(key, config.gestures[name])) for key, name in GESTURE_KEYS.items()})
    validate_config(config)
    return config


def option_value(config: Config, key: str):
    if key in PROFILES:
        return config.mode_brightness[PROFILES[key]]
    if key in GESTURE_KEYS:
        return config.gestures[GESTURE_KEYS[key]].value
    return getattr(config, key)


def physical_actor(hass, eid: str) -> str | None:
    """Resolve switch-as-light wrappers to the same owner as the underlying relay."""
    registry = er.async_get(hass)
    entity = registry.async_get(eid)
    if not entity or entity.platform != "switch_as_x":
        return eid
    wrapper = hass.config_entries.async_get_entry(entity.config_entry_id)
    source = wrapper.options.get("entity_id") if wrapper else None
    if isinstance(source, str):
        resolved = er.async_resolve_entity_id(registry, source)
        if resolved and resolved.startswith("switch."):
            return resolved
    return None


def validate_bindings(hass, data: dict, *, require_states: bool = True) -> dict[str, str]:
    errors = {}
    input_type = data.get("input_type", InputType.SWITCH)
    if input_type not in tuple(InputType):
        errors["input_type"] = "invalid_input_type"
    if input_type == InputType.BUTTON and not data.get("button_input"):
        errors["button_input"] = "button_input_required"
    required = REQUIRED_BINDINGS
    if data.get("automation_type", "presence") == "door":
        required = ("actuator", "door")
        if input_type != InputType.SWITCH or (data.get("door") and data["door"] == data.get("switch_input")):
            errors["base"] = "door_wiring"
        if any(data.get(k) for k in BINDING_DOMAINS if k not in (*required, "switch_input")):
            errors["base"] = "door_wiring"
    elif data.get("automation_type", "presence") != "presence" or data.get("door"):
        errors["base"] = "door_wiring"
    registry = er.async_get(hass)
    for key, domains in BINDING_DOMAINS.items():
        eid = data.get(key)
        if not eid and key not in required:
            continue
        if not isinstance(eid, str) or eid.partition(".")[0] not in domains or not eid.partition(".")[2]:
            errors[key] = "invalid_entity"
            continue
        entity_entry = registry.async_get(eid)
        if entity_entry and entity_entry.platform in {DOMAIN, "nst12_lightcontrol"}:
            errors[key] = "virtual_actuator" if key == "actuator" else "invalid_entity"
            continue
        state = hass.states.get(eid)
        inactive = (key == "switch_input" and input_type == InputType.BUTTON
                    or key == "button_input" and input_type == InputType.SWITCH)
        if require_states and state is None and not inactive:
            errors[key] = "invalid_entity"
        elif key == "actuator":
            source = physical_actor(hass, eid)
            underlying = registry.async_get(source) if source else None
            if not source or source in (data.get("external_auto"), data.get("automation_lock")) or any(
                entry.data.get("actuator") == source
                for entry in hass.config_entries.async_entries("nst12_lightcontrol")
            ):
                errors[key] = "invalid_entity"
            elif underlying and underlying.platform in {DOMAIN, "nst12_lightcontrol"}:
                errors[key] = "virtual_actuator"
            elif require_states and relay_mode(state) is None:
                errors[key] = "unknown_actuator"
    return errors


def actor_unique_id(hass, actuator: str) -> str:
    actuator = physical_actor(hass, actuator)
    if not actuator:
        raise ValueError("Missing physical actuator")
    entity = er.async_get(hass).async_get(actuator)
    return f"registry:{entity.id}" if entity else f"entity:{actuator}"
