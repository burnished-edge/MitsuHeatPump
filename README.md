# MitsuHeatPump — Thermal Glide HVAC Control & Telemetry Auditor

Local-first Home Assistant automation package and 100% offline telemetry dashboard for a 4-zone **Mitsubishi `MXZ-4C36NA3`** (36,000 BTU ported multi-zone inverter heat pump) with **`1× SLZ-KF12NA`** (12k ceiling cassette) + **`3× MSZ-GL09NA`** (9k wall-mounts) in Los Angeles / South Bay, CA (**LADWP Residential R-1A tiered, non-TOU**), controlled locally over Wi-Fi via ESPHome `CN105` adapters.

## Repository Structure & Home Assistant Path Mapping

| Repo Path | Home Assistant / Target Path | Purpose |
| :--- | :--- | :--- |
| `packages/thermal_glide.yaml` | `/config/packages/thermal_glide.yaml` | Full HA package: helpers (`thermal_glide_enabled`, `b2_guest_mode`, `mb_overlap_precool_enabled`, per-zone `timer.hvac_override_*`), modulation sensors, `history_stats`, auto-override + closed-loop glide/batching/pre-heat automations, `SLZ-KF12NA`/`MSZ-GL09NA` fan governance, and NAS export failure alerts |
| `scripts/export_hvac_telemetry.py` | `/config/scripts/export_hvac_telemetry.py` | Standalone Python archiver (`export` & `backfill`) with NAS mount & monotonic row-count guards, atomic writes, incremental monthly JSONs, UTC epoch DST protection, outdoor sensor archival, and `daily_glide_summary.csv` bundling |
| `www/glide_auditor.html` | `/config/www/glide_auditor.html` (`/local/glide_auditor.html`) | Multi-zone telemetry chart, outdoor temp overlay, merged compressor Gantt, exact sweep-line BTU/COP power & solo-9k turndown auditor, LADWP R-1A cost summary, and self-tuner audit table (`v2.4`) |
| `www/vendor/` | `/config/www/vendor/` | Self-hosted `Chart.js`, `chartjs-adapter-date-fns`, and `sql.js` (+ `.wasm`) for 100% offline operation |
| `tests/` | *(Local & CI verification)* | Automated YAML/Jinja, Python archiver, and Node.js dashboard test suite (`bash tests/run_all.sh`) |
| `docs/` | *(Repo documentation)* | Hardware specs (`MXZ-4C36NA3`, `SLZ-KF12NA`, `MSZ-GL09NA`), `CN105` constraints, and LADWP R-1A notes |
| `_Archive/` | *(Historical snapshots)* | Original handoff changelog and baseline uploads preserved untouched |

## Deploying to Home Assistant

1. Copy the active files into your Home Assistant `/config/` directory:
   * `packages/thermal_glide.yaml` → `/config/packages/thermal_glide.yaml`
   * `scripts/export_hvac_telemetry.py` → `/config/scripts/export_hvac_telemetry.py`
   * `www/glide_auditor.html` → `/config/www/glide_auditor.html`
   * `www/vendor/` → `/config/www/vendor/` *(4 files for 100% offline dashboard rendering)*
2. Reload configuration: **Developer Tools → YAML → Reload All YAML Configuration** (or restart Home Assistant when adding new `timer` / `input_boolean` helpers for the first time).
3. Run **Developer Tools → Actions → `shell_command.export_raw_hvac_sqlite`** once to transparently migrate `hvac_archive.db` (`ts_utc` + `environment` table) and generate the updated `/config/www/hvac_logs/latest_archive.json`.
4. Hard-refresh `/local/glide_auditor.html` to load `v2.4`.

## Hardware & Entity Map

* **Outdoor Condenser:** Mitsubishi `MXZ-4C36NA3` (`11,700–36,400 BTU/h` non-ducted cooling; `39,000 BTU` connected = `108%`)
* **Utility Tariff:** LADWP Residential `R-1A` (tiered, **no Time-of-Use rates** — optimization targets pure total kWh / seasonal COP)
* **Utility Meter:** Itron Centron (`CL200 240V 3W TYPE C1SR`, LADWP `F9-1785211`)

| Zone / Sensor | Model / Spec | Home Assistant Entity ID | Role |
| :--- | :--- | :--- | :--- |
| **Living Room** | `SLZ-KF12NA` (12k cassette) | `climate.living_room` | Daytime glide (`76°F` floor / `78°F` wake / `77.3°F` batch), `low`-on-idle fan governor, 7 PM self-tuner reference |
| **Office** | `MSZ-GL09NA` (9k wall) | `climate.office_mitp_heat_pump_2_climate` | Daytime glide (`76°F` / `78°F` / `77.3°F`), `quiet`-on-idle fan governor |
| **Bedroom 2** | `MSZ-GL09NA` (9k wall) | `climate.bedroom_2_mitp_heat_pump_3_climate` | Daytime glide (`80°F` / `82°F` / `81.3°F`, or `76°F` / `78°F` / `77.3°F` in Guest Mode), `quiet`-on-idle |
| **Master Bedroom** | `MSZ-GL09NA` (9k wall) | `climate.bedroom_mitp_heat_pump_1_climate` | `8:30–10:00 PM` multi-zone overlap pre-cool (default `75°F` floor) → `10:00 PM – 2:00 AM` (`76°F`), winter pre-heat (`3:45–4:45 AM`, `69°F`) |
| **Outdoor Thermistor** | Condenser thermistor (`1°C` step) | `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` | Primary winter pre-heat outdoor gate (`< 58°F`, with `weather.home` fallback + warning) |
| **Weather Entity** | Regional weather | `weather.home` | Fallback outdoor temp & daytime ambient reference |

## Dashboard Control Helpers (Recommended Lovelace Card Entities)

* `input_boolean.thermal_glide_enabled` — Master automation pause / vacation mode *(telemetry archival still runs at 2:00 AM)*
* `input_boolean.b2_guest_mode` — Lowers Bedroom 2 floor/wake-up from `80/82°F` to `76/78°F`
* `input_boolean.mb_overlap_precool_enabled` & `input_number.mb_overlap_floor_temp` — Controls `8:30–10:00 PM` Master Bedroom overlap pre-cool floor (default `75°F`)
* `input_number.hvac_manual_override_hours` — Auto-override duration when any head is manually adjusted via HA UI or IR remote (default `2.0h`)
* Per-zone auto-override timers (`restore: true`, cancel manually anytime to resume glide early):
  * `timer.hvac_override_living_room`
  * `timer.hvac_override_office`
  * `timer.hvac_override_bedroom_2`
  * `timer.hvac_override_master_bedroom`

## Running Tests Locally

```bash
bash tests/run_all.sh
```

## Documentation

* [MXZ-4C36NA3, Indoor Heads & CN105 Hardware Notes](docs/cn105_hardware_notes.md)
* [Original Handoff Changelog](_Archive/thermal_glide_hvac_system_handoff_changelog.md)
