"""Stable HCE identity suggestions, independent of Home Assistant."""

import re
import unicodedata


_GERMAN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss",
                          "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ẞ": "SS"})
_PREFIX = re.compile(r"^hce(?:[\s_–—-]+|$)", re.IGNORECASE)


def _slug(value: str) -> str:
    value = unicodedata.normalize("NFC", value).translate(_GERMAN)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", value).strip("_")


def device_name(title: str) -> str:
    return "HCE – " + (_PREFIX.sub("", title.strip(), count=1).strip() or "Kanal")


def object_id(title: str, suffix: str | None = None) -> str:
    channel = _slug(_PREFIX.sub("", title.strip(), count=1)) or "kanal"
    ending = _slug(suffix)[:100].rstrip("_") if suffix else ""
    tail = "_" + ending if ending else ""
    return "hce_" + channel[:216 - len(tail)].rstrip("_") + tail


def entity_object_id(title: str, platform: str, key: str, translations: dict[str, str]) -> str:
    suffix = None if platform == "light" and key == "light" else translations.get(
        f"component.holzapfel_control_engine.entity.{platform}.{key}.name", key)
    return object_id(title, suffix)
