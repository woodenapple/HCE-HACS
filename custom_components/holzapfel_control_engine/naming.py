"""Module-scoped, language-independent HCE identity; no Home Assistant dependency."""

from dataclasses import dataclass
import re
import unicodedata


_GERMAN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
                          "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ẞ": "SS"})
_PREFIX = re.compile(r"^hce(?:[\s_–—-]+|$)", re.IGNORECASE)
# Naming vocabulary only. New module types are implemented separately.
_MODULE_TYPES = {
    "light": ("licht", "Licht", "light"),
    "shading": ("beschattung", "Beschattung", "cover"),
    "heating": ("heizung", "Heizung", "climate"),
    "ventilation": ("lueftung", "Lüftung", "fan"),
}
ROOM_LIMIT = 64
INSTANCE_LIMIT = 40


def _slug(value: str) -> str:
    value = unicodedata.normalize("NFC", value).translate(_GERMAN)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", value).strip("_")


@dataclass(frozen=True)
class ChannelIdentity:
    room: str
    module_type: str
    instance: str = ""

    @property
    def title(self):
        return " ".join(part for part in (self.room, _MODULE_TYPES[self.module_type][1], self.instance) if part)

    @property
    def primary_platform(self):
        return _MODULE_TYPES[self.module_type][2]

    def fields(self):
        return {"room": self.room, "instance": self.instance}


class IdentityError(ValueError):
    def __init__(self, field):
        self.field = field
        super().__init__(f"Invalid channel {field}")


def checked_identity(room: str, module_type: str, instance: str = "") -> ChannelIdentity:
    if module_type not in _MODULE_TYPES:
        raise IdentityError("module_type")
    room = _PREFIX.sub("", room.strip(), count=1).strip()
    instance = instance.strip()
    if not _slug(room) or len(_slug(room)) > ROOM_LIMIT or len(room) > 128:
        raise IdentityError("room")
    if instance and (not _slug(instance) or len(_slug(instance)) > INSTANCE_LIMIT or len(instance) > 80):
        raise IdentityError("instance")
    return ChannelIdentity(room, module_type, instance)


def identity_from_entry(data: dict, title: str) -> ChannelIdentity:
    kind = data.get("module_type", "light")
    if "room" in data:
        return checked_identity(data["room"], kind, data.get("instance", ""))
    # Old entries have only a title. Do not guess which words mean the room
    # or the instance. Long/cosmetic-only legacy titles get a bounded fallback.
    room = _PREFIX.sub("", title.strip(), count=1).strip()
    if not _slug(room):
        room = "Kanal"
    elif len(_slug(room)) > ROOM_LIMIT or len(room) > 128:
        room = _slug(room)[:ROOM_LIMIT].rstrip("_")
    return checked_identity(room, kind)


def device_name(identity: ChannelIdentity) -> str:
    return "HCE – " + identity.title


def object_id(identity: ChannelIdentity, suffix: str | None = None) -> str:
    room = _slug(identity.room)[:ROOM_LIMIT].rstrip("_") or "kanal"
    instance = _slug(identity.instance)[:INSTANCE_LIMIT].rstrip("_")
    kind = _MODULE_TYPES[identity.module_type][0]
    base = "_".join(part for part in ("hce", room, kind, instance) if part)
    ending = _slug(suffix)[:min(100, 219 - len(base))].rstrip("_") if suffix else ""
    return f"{base}_{ending}" if ending else base


def entity_object_id(identity: ChannelIdentity, platform: str, key: str, translations: dict[str, str]) -> str:
    suffix = None if platform == identity.primary_platform and key == platform else translations.get(
        f"component.holzapfel_control_engine.entity.{platform}.{key}.name", key)
    return object_id(identity, suffix)
