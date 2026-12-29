"""Manage only the original actuator's registry visibility, never its output."""

import asyncio
import logging

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .runtime import DOMAIN


_LOGGER = logging.getLogger(__name__)


class ActorVisibility:
    def __init__(self, hass, entry_id):
        self._registry = er.async_get(hass)
        self._store = Store(hass, 1, f"{DOMAIN}.{entry_id}.visibility")
        self._lock = asyncio.Lock()
        self._record = None
        self._loaded = False

    async def _load(self):
        if self._loaded:
            return
        record = await self._store.async_load()
        if record is not None and (not isinstance(record, dict)
                or not isinstance(record.get("registry_id"), str) or type(record.get("owned")) is not bool):
            raise ValueError("Invalid actuator visibility record")
        self._record = record
        self._loaded = True

    async def _save(self, record):
        await self._store.async_save(record)
        self._record = record

    async def _restore(self):
        if self._record is None:
            return
        entity = self._registry.async_get(self._record["registry_id"])
        if self._record["owned"] and entity and entity.hidden_by is er.RegistryEntryHider.INTEGRATION:
            self._registry.async_update_entity(entity.entity_id, hidden_by=None)
        await self._store.async_remove()
        self._record = None

    async def async_sync(self, actuator: str, takeover: bool):
        async with self._lock:
            try:
                await self._load()
                if not takeover:
                    await self._restore()
                    return
                entity = self._registry.async_get(actuator)
                if self._record is not None:
                    if entity is None or entity.id == self._record["registry_id"]:
                        # A manual visibility change while taken over wins, even on reload.
                        return
                    await self._restore()
                if entity is None:
                    return
                owned = entity.hidden_by is None
                await self._save({"registry_id": entity.id, "owned": False})
                # The registry may have changed while we awaited storage.
                current = self._registry.async_get(entity.id)
                if owned and current is not None and current.hidden_by is None:
                    self._registry.async_update_entity(current.entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION)
                    try:
                        await self._save({"registry_id": current.id, "owned": True})
                    except Exception:
                        # If the claim cannot be persisted, undo only our own change.
                        current = self._registry.async_get(entity.id)
                        if current and current.hidden_by is er.RegistryEntryHider.INTEGRATION:
                            self._registry.async_update_entity(current.entity_id, hidden_by=None)
                        raise
            except Exception:
                _LOGGER.exception("Could not reconcile actuator visibility; output control unchanged")

    async def async_release(self):
        await self.async_sync("", False)
