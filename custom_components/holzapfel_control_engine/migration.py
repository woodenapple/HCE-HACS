"""Explicit, previewed migration of HCE entity IDs using the HA registry."""

import hashlib
import json

import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.translation import async_get_translations

from .configuration import BINDING_DOMAINS
from .naming import entity_object_id
from .runtime import DOMAIN


def async_register_migration(hass):
    async def migrate(call):
        translations = await async_get_translations(hass, hass.config.language, "entity", {DOMAIN})
        registry = er.async_get(hass)
        entries = hass.config_entries.async_entries(DOMAIN)
        changes, conflicts, identities = {}, [], {}
        reserved = set()
        for entry in sorted(entries, key=lambda item: item.entry_id):
            prefix = entry.entry_id + "_"
            for entity in sorted(er.async_entries_for_config_entry(registry, entry.entry_id),
                                 key=lambda item: item.entity_id):
                if entity.platform != DOMAIN or not entity.unique_id.startswith(prefix):
                    continue
                if entity.entity_id.split(".", 1)[1].startswith("hce_"):
                    continue
                key = entity.unique_id[len(prefix):]
                candidate = entity_object_id(entry.title, entity.domain, key, translations)
                target = f"{entity.domain}.{candidate}"
                changes[entity.entity_id] = target
                identities[entity.entity_id] = entity.unique_id
                if registry.async_get_available_entity_id(entity.domain, candidate,
                        current_entity_id=entity.entity_id, reserved_entity_ids=reserved) != target:
                    conflicts.append(f"{entity.entity_id}: {target} already reserved or occupied")
                reserved.add(target)
        for entry in entries:
            for binding in BINDING_DOMAINS:
                eid = entry.data.get(binding)
                if isinstance(eid, str) and eid in changes:
                    conflicts.append(f"{eid}: referenced by another HCE binding; update wiring separately")
        conflicts.sort()
        payload = {"changes": changes, "conflicts": conflicts, "identities": identities}
        confirmation = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        response = {"changes": changes, "conflicts": conflicts, "confirmation": confirmation, "applied": False}
        if "confirmation" not in call.data:
            return response
        if conflicts or call.data["confirmation"] != confirmation:
            raise HomeAssistantError("Migration conflicts or stale confirmation. Preview again before making changes.")
        renamed = []
        try:
            for old, new in changes.items():
                registry.async_update_entity(old, new_entity_id=new)
                renamed.append((old, new))
        except Exception as exc:
            try:
                for old, new in reversed(renamed):
                    registry.async_update_entity(new, new_entity_id=old)
            except Exception as rollback_exc:
                raise HomeAssistantError("Migration and rollback failed; check the registry against the preview.") from rollback_exc
            raise HomeAssistantError("Migration failed; registry changes rolled back.") from exc
        response["applied"] = True
        return response

    async_register_admin_service(hass, DOMAIN, "migrate_entity_ids", migrate,
                                 schema=vol.Schema({vol.Optional("confirmation"): str}),
                                 supports_response=SupportsResponse.ONLY)
