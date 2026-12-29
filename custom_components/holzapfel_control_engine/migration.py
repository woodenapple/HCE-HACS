"""Preview and explicitly apply names without recreating channels or changing outputs."""

import hashlib
import json

import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.translation import async_get_translations

from .configuration import BINDING_DOMAINS
from .naming import checked_identity, device_name, entity_object_id, identity_from_entry, object_id
from .runtime import DOMAIN


def async_register_migration(hass):
    async def migrate(call):
        translations = await async_get_translations(hass, hass.config.language, "entity", {DOMAIN})
        registry = er.async_get(hass)
        devices = dr.async_get(hass)
        entries = sorted(hass.config_entries.async_entries(DOMAIN), key=lambda item: item.entry_id)
        overrides = call.data.get("channels", {})
        if set(overrides) - {entry.entry_id for entry in entries}:
            raise HomeAssistantError("Unknown HCE channel in naming overrides. Preview again.")
        changes, conflicts, identities = {}, [], {}
        channels, updates, snapshots, device_updates = {}, {}, {}, {}
        reserved, bases = set(), set()
        for entry in entries:
            entry_id = entry.entry_id
            try:
                current = identity_from_entry(entry.data, entry.title)
                identity = checked_identity(overrides[entry_id]["room"], current.module_type,
                                            overrides[entry_id].get("instance", "")) if entry_id in overrides else current
            except ValueError as exc:
                raise HomeAssistantError(f"Invalid room or instance for channel {entry.title}: {exc}") from exc
            base = object_id(identity)
            if base in bases:
                conflicts.append(f"{entry.title}: duplicate channel identity {base}; specify different instances")
            bases.add(base)
            prefix = entry_id + "_"
            primary = registry.async_get_entity_id(identity.primary_platform, DOMAIN, prefix + identity.primary_platform)
            channels[entry_id] = {"current_title": entry.title, "primary_entity": primary,
                                  "module_type": identity.module_type, **identity.fields(),
                                  "proposed_title": identity.title}
            snapshots[entry_id] = {"title": entry.title, "unique_id": entry.unique_id, "data": dict(entry.data)}
            if any(entry.data.get(k) != v for k, v in identity.fields().items()) or entry.title != identity.title:
                updates[entry_id] = (entry, identity)
            for device in dr.async_entries_for_config_entry(devices, entry_id):
                if (DOMAIN, entry_id) in device.identifiers and device.name != device_name(identity):
                    device_updates[device.id] = (device.name, device_name(identity))
            for entity in sorted(er.async_entries_for_config_entry(registry, entry_id), key=lambda item: item.entity_id):
                if entity.platform != DOMAIN or not entity.unique_id.startswith(prefix):
                    continue
                key = entity.unique_id[len(prefix):]
                candidate = entity_object_id(identity, entity.domain, key, translations)
                target = f"{entity.domain}.{candidate}"
                if target in reserved or (entity.entity_id != target and
                        registry.async_get_available_entity_id(entity.domain, candidate,
                            current_entity_id=entity.entity_id, reserved_entity_ids=reserved) != target):
                    conflicts.append(f"{entity.entity_id}: {target} already reserved or occupied")
                reserved.add(target)
                if entity.entity_id != target:
                    changes[entity.entity_id] = target
                    identities[entity.entity_id] = entity.unique_id
        for entry in entries:
            for binding in BINDING_DOMAINS:
                eid = entry.data.get(binding)
                if isinstance(eid, str) and eid in changes:
                    conflicts.append(f"{eid}: referenced by another HCE binding; update wiring separately")
        conflicts.sort()
        payload = {"changes": changes, "conflicts": conflicts, "identities": identities,
                   "channels": channels, "snapshots": snapshots, "devices": device_updates}
        confirmation = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        response = {"channels": channels, "changes": changes, "channel_updates": sorted(updates),
                    "conflicts": conflicts, "confirmation": confirmation, "applied": False}
        if "confirmation" not in call.data:
            return response
        if conflicts or call.data["confirmation"] != confirmation:
            raise HomeAssistantError("Migration conflicts or stale confirmation. Preview again before making changes.")

        renamed, changed_entries, changed_devices = [], [], []
        try:
            for old, new in changes.items():
                registry.async_update_entity(old, new_entity_id=new)
                renamed.append((old, new))
            for entry_id, (entry, identity) in updates.items():
                changed_entries.append(entry)
                hass.config_entries.async_update_entry(entry, data={**entry.data, **identity.fields()},
                                                       title=identity.title)
            for device_id, (old_name, new_name) in device_updates.items():
                changed_devices.append(device_id)
                devices.async_update_device(device_id, name=new_name)
        except Exception as exc:
            try:
                for device_id in reversed(changed_devices):
                    devices.async_update_device(device_id, name=device_updates[device_id][0])
                for entry in reversed(changed_entries):
                    snapshot = snapshots[entry.entry_id]
                    hass.config_entries.async_update_entry(entry, data=snapshot["data"], title=snapshot["title"])
                for old, new in reversed(renamed):
                    registry.async_update_entity(new, new_entity_id=old)
            except Exception as rollback_exc:
                raise HomeAssistantError("Migration and rollback failed; check the registry against the preview.") from rollback_exc
            raise HomeAssistantError("Migration failed; registry changes rolled back.") from exc
        response["applied"] = True
        return response

    async_register_admin_service(hass, DOMAIN, "migrate_entity_ids", migrate,
        schema=vol.Schema({vol.Optional("confirmation"): str,
            vol.Optional("channels"): {str: {vol.Required("room"): str, vol.Optional("instance"): str}}}),
        supports_response=SupportsResponse.ONLY)
