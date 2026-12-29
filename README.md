<p align="center">
  <img src="custom_components/holzapfel_control_engine/brand/icon.png" width="128" alt="HCE logo">
</p>

# Holzapfel Control Engine (HCE)

HCE is a local, event-driven building automation integration for Home Assistant, inspired by PLC function blocks. Each configured module is an independent Home Assistant device with inputs, outputs, parameters, operating modes and diagnostics.

**Available module: Light control.** Future module types are not yet available. HCE works with Home Assistant entities and does not require a separate cloud service or controller.

## Features

- Presence-based full or semi-automatic light control, with lux threshold, hysteresis and configurable home-mode brightness profiles.
- Alternative door-contact operation, with independent door and manual-operation timers.
- Wall switches or event-based buttons, with configurable gestures, auto/manual operation and return to automatic operation.
- Dimmable lights, on/off lights and switch-controlled lighting; virtual light for dashboard operation.
- Configurable scenes (Film/Essen), automation lock, external demand and diagnostic signals.
- Explicit actuator takeover, measured feedback, limited retries and restart reconciliation. New channels start without permission to write to the physical actuator.

## Installation (HACS)

Minimum Home Assistant Core version: **2026.12.3**. Older versions are not currently verified. HACS must already be installed ([HACS documentation](https://www.hacs.xyz/)).

Install HCE as a custom repository (no default-catalog listing is required):

1. In Home Assistant, open **HACS → ⋮ → Custom repositories**.
2. Enter `https://github.com/woodenapple/HCE-HACS` and select **Integration**.
3. Add the repository and download the latest stable HCE release.
4. Back up your HA configuration and check it before restarting Home Assistant in an appropriate maintenance window.
5. In **Settings → Devices & services → Add integration**, search for **Holzapfel Control Engine (HCE)** and select **Light module**.

Install only stable releases. Do not mix HACS and manual file updates on the same HA instance.

## Configure a light channel

Every physical light actuator needs its own module. Choose a stable room label, an optional distinct instance label for multiple channels in that room, and the desired control type. Example configuration (fictional entities; replace them with your own):

| Input | Presence control | Door control |
| --- | --- | --- |
| Actuator | `light.example_light` | `switch.example_relay` |
| Presence | `binary_sensor.example_presence` | — |
| Illuminance | `sensor.example_lux` | — |
| Home mode | `input_select.example_home_mode` | — |
| Door contact | — | `binary_sensor.example_door` |
| Optional wall switch | `binary_sensor.example_switch` | `binary_sensor.example_switch` |

For presence control, create a home-mode input with the desired supported profile names: Normal, Ambient, Nacht, Reinigen, Party, Scharf, Urlaub. Configure the relevant brightness values, lux threshold and timers on the HCE device. For presence-based button input, select a supported HA event entity instead of a wall switch; supported gestures include short, double and long pushes. Door control can operate without presence, lux or home-mode inputs.

### Commissioning and diagnostics

1. Keep **Actuator takeover** disabled initially. Enable control calculation and compare target brightness, actual brightness and decision reason under normal use. This is diagnostic mode; HCE does not command the physical light.
2. Configure automatic/manual behaviour and timers, then test all relevant inputs. Unknown or unavailable feedback is not treated as zero.
3. Before enabling takeover, ensure no other controller, automation or direct hardware input is competing for the actuator. Establish a safe fallback if HA becomes unavailable. HCE does not change hardware input configuration automatically.
4. Enable takeover only when the intended behaviour and feedback have been verified. Reconfiguring bindings closes takeover and requires renewed commissioning.

The virtual HCE light is the normal dashboard control. The device entities also expose parameter values, operating mode, calculated output, actual feedback and diagnostics. HCE is not designed as a certified safety controller and must not be used for safety-critical loads.

## Entity names and actuator visibility

New channels use `hce_<room>_<module_type>[_<instance>][_<function>]`, for example `light.hce_buero_licht`, `switch.hce_buero_licht_aktoruebernahme`, and `light.hce_wohnzimmer_licht_links` in German. Every module type has a stable token; only light control is available now. Distinct instances avoid collisions when multiple channels share a room. Existing entity IDs (including 0.9.2 IDs) are preserved during a regular update. Room labels are independent of HA area assignments. HCE device names start with `HCE –`.

To explicitly migrate existing HCE entity IDs, back up Home Assistant and inspect all dashboard, automation and script references. In Developer Tools → Actions, run as administrator:

~~~yaml
action: holzapfel_control_engine.migrate_entity_ids
data: {}
~~~

Review the returned channels, changes and conflicts. Legacy channel titles are used as single room labels by default; they are not split automatically. If appropriate, preview again with a custom room and instance mapping keyed by the channel ID returned by the first preview:

~~~yaml
action: holzapfel_control_engine.migrate_entity_ids
data:
  channels:
    CHANNEL_ID_FROM_PREVIEW:
      room: Wohnzimmer
      instance: Links
~~~

Only when ready, run the action with the returned confirmation value and repeat exactly the same `channels` mapping if used:

~~~yaml
action: holzapfel_control_engine.migrate_entity_ids
data:
  confirmation: "COPY_THE_PREVIEW_VALUE_HERE"
~~~

Entity unique IDs, entry IDs, parameters and actuator takeover are retained. The channel name fields and device name are updated without recreating the channel. Update and verify references to the previous entity IDs; HCE does not rewrite user dashboards or automations. History may appear under the old entity ID. If the preview reports conflicts, resolve them and preview again.

With actuator takeover enabled, HCE hides its original physical actuator in the HA entity registry, without disabling it or changing hardware configuration. It remains available for feedback and commands. Existing manually configured dashboard cards can still reference it. Turning takeover off, reconfiguring or removing the module restores visibility only if HCE was responsible for hiding it. A manually hidden or manually unhidden entity is respected. Before downgrading to 0.9.1 or earlier, release takeover to restore visibility, review the fallback controller and preserve the backup.

## Updates and rollback

- Before downloading an update, read the release notes, check the minimum HA version and make a backup of the current HA configuration and integration.
- HACS updates the files under `custom_components/holzapfel_control_engine`. Compatible releases retain existing configuration entries, unique IDs and persisted channel state. Never remove the integration or recreate existing entries merely to update its files.
- When moving a previously manually installed HCE to HACS, verify the existing domain and installed version, stop the old deployment method, then verify the download and configuration before restarting. If HACS cannot adopt the installation, stop and investigate before deleting anything.
- After restart, check that every channel is loaded and its configuration, takeover state and feedback are intact. Do not automatically re-enable an unexpectedly disabled channel.
- For rollback, prevent unwanted actuator writes, isolate competing control paths and use HACS to select/redownload the previous compatible release. Check HA configuration before restarting. If a release introduced new configuration or state that the previous version cannot read, follow its release-specific rollback instructions or restore the verified backup; never edit HA storage files directly.
- Previous pilot installations under `nst12_lightcontrol` are separate integrations, not automatically migrated. Disable their actuator takeover and remove conflicting control paths before configuring the same physical actuator in HCE.

## Deutsch

Die Holzapfel Control Engine ist eine ereignisgesteuerte Gebäudeautomatisierungsbibliothek nach SPS-Funktionsbaustein-Prinzip. Jeder Lichtkanal ist eine eigene HA-Integrationseinrichtung mit Gerät, Ein-/Ausgängen, Parametern, Diagnose und Persistenz. Derzeit ist ausschließlich das Lichtmodul verfügbar.

**Installation:** HACS → Drei-Punkte-Menü → Benutzerdefinierte Repositories → `https://github.com/woodenapple/HCE-HACS` als **Integration** hinzufügen. Stabiles Release herunterladen, Sicherung und Konfigurationsprüfung durchführen und HA im Wartungsfenster neu starten. Anschließend unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** nach HCE suchen.

**Einrichtung:** Lichtmodul wählen, Raum und bei mehreren Kanälen eine eindeutige Instanzbezeichnung vergeben und einen Lichtaktor (`light` oder `switch`) verbinden. Für Präsenzsteuerung Präsenz, Lux und Hausmodus zuordnen; alternativ Türkontaktsteuerung mit separaten Zeitparametern nutzen. Schalter bzw. Taster bei Bedarf zuordnen. Am HCE-Gerät Profile, Betriebsart, Zeiten und Diagnose prüfen.

**Aktorübernahme aus lassen**, bis Sollwert, Istwert und Verhalten geprüft, konkurrierende Steuerungen ausgeschlossen und der Rückfallweg festgelegt sind. Die Steuerfreigabe erlaubt die Berechnung, die getrennte Aktorübernahme erlaubt die tatsächliche Ausgabe. Bei Rekonfiguration wird letztere wieder gesperrt.

**Updates:** HACS ist nach der Umstellung die einzige reguläre Dateiverwaltung. Bestehende Geräte nicht löschen oder neu einrichten. Vor dem Neustart Sicherung, Konfiguration und installierte Version prüfen; danach alle Einträge, Identitäten, Freigaben und Soll-/Istwerte vergleichen. Bei Fehlern nicht unkontrolliert Aktorübernahmen erteilen. Rückfall nur auf kompatible Version mit geprüfter Sicherung. Keine automatische Migration der früheren Pilotdomain.

## Support and license

Use the [GitHub issue tracker](https://github.com/woodenapple/HCE-HACS/issues) for reproducible problems. Include the HCE and HA versions, affected module behaviour and anonymised diagnostics. Do not post passwords, access tokens, private network details or full configuration backups. For security reports, see [SECURITY.md](SECURITY.md).

Released under the [MIT License](LICENSE).
