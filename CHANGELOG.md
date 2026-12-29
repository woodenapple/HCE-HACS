# Changelog

## 0.9.3

- Separate room and optional instance labels, with a fixed module type in every HCE entity ID: `light.hce_wohnzimmer_licht_links`, `button.hce_wohnzimmer_licht_links_auto_aus`. Future module naming is reserved; only the light module is implemented.
- Detect duplicate channel identities after normalization. Existing entries keep entity IDs until explicit migration, including pre-existing `hce_` IDs from 0.9.2.
- Migration preview accepts optional per-channel room/instance overrides and preserves configuration, unique IDs, parameters and actuator takeover. Review dashboard and automation references before confirming.

## 0.9.2

- New HCE entities receive an `hce_` prefix, including correct German umlaut transliteration (Büro → `buero`, Küche → `kueche`). Device names start with `HCE –`.
- Existing entity IDs remain stable until an administrator explicitly previews and confirms the migration action. Review all dashboard, script and automation references first.
- The original actuator is hidden in the entity registry while takeover is active, not disabled. HCE restores visibility on release or removal only when it owns the change. Explicitly configured dashboard cards may still show the original actuator.
- Before rolling back, release takeover to restore actuator visibility; do not rely on an older version to interpret the new visibility record.

## 0.9.1

- First planned HACS-compatible release with integration metadata, public documentation, brand assets and release validation.
- No changes to the light controller, runtime behaviour, entity identity or persistence compared with 0.9.0.
- Minimum verified Home Assistant Core version: 2026.12.3. See the installation and rollback instructions before adopting an existing manually installed HCE instance.

Included light module capabilities: presence or door control, full/semi-automatic operation, wall switches and button gestures, dimmable or relay actuators, profile brightness, scenes, automation lock, diagnostic mode, actuator feedback and persistent configuration.
