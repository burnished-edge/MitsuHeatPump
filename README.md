# MitsuHeatPump — Thermal Glide HVAC Control & Telemetry Auditor

Local-first Home Assistant automation package and telemetry dashboard for a 4-zone **Mitsubishi `MXZ-4C36NA3`** (36,000 BTU ported multi-zone inverter heat pump) in Los Angeles / South Bay, CA (LADWP Residential R-1A), controlled locally over Wi-Fi via ESPHome `CN105` adapters.

## Repository Structure & Home Assistant Path Mapping

| Repo Path | Home Assistant / Target Path | Purpose |
| :--- | :--- | :--- |
| `packages/thermal_glide.yaml` | `/config/packages/thermal_glide.yaml` | Full HA package: helpers, modulation-delta template sensors, `history_stats`, closed-loop glide/batching/pre-heat automations, and `shell_command` hooks |
| `scripts/export_hvac_telemetry.py` | `/config/scripts/export_hvac_telemetry.py` | Standalone Python archiver (`export` & `backfill` modes) with NAS mount & monotonic row-count guards, atomic writes, incremental monthly JSONs, UTC epoch DST protection, and outdoor sensor archival |
| `www/glide_auditor.html` | `/config/www/glide_auditor.html` (served at `/local/glide_auditor.html`) | Multi-zone telemetry chart, outdoor temp overlay, merged compressor Gantt timeline, exact sweep-line power/kWh engine, cycle table, and daily LADWP R-1A cost summary (`v2.3`) |
| `docs/` | *(Repo documentation only)* | Hardware constraints (`CN105` / `MXZ-4C36NA3`), architecture notes, and calibration references |
| `_Archive/` | *(Historical snapshots)* | Original handoff changelog and baseline uploads preserved untouched for reference |

## Deploying to Home Assistant

1. Copy the three active files to your Home Assistant config directory:
   * `packages/thermal_glide.yaml` → `/config/packages/thermal_glide.yaml`
   * `scripts/export_hvac_telemetry.py` → `/config/scripts/export_hvac_telemetry.py`
   * `www/glide_auditor.html` → `/config/www/glide_auditor.html`
2. Reload configuration: **Developer Tools → YAML → Reload All YAML Configuration** (or restart Home Assistant if adding `/config/scripts/` for the first time).
3. Run **Developer Tools → Actions → `shell_command.export_raw_hvac_sqlite`** once to transparently migrate `hvac_archive.db` (`ts_utc` + `environment` table) and generate the updated `/config/www/hvac_logs/latest_archive.json`.
4. Hard-refresh `/local/glide_auditor.html` to load `v2.3`.

## Hardware & Entity Map

* **Outdoor Condenser:** Mitsubishi `MXZ-4C36NA3` (ported 4-zone inverter heat pump; no branch box / M-NET bus)
* **Local Interface:** Mahtanar / ESPHome `CN105` Wi-Fi adapters
* **Utility Meter:** Itron Centron (`CL200 240V 3W TYPE C1SR`, LADWP `F9-1785211`)

| Zone / Sensor | Home Assistant Entity ID | Role |
| :--- | :--- | :--- |
| **Living Room** | `climate.living_room` | Daytime glide zone (`76°F` floor / `78°F` demand wake-up / `77.3°F` batch) + 7 PM self-tuning reference |
| **Office** | `climate.office_mitp_heat_pump_2_climate` | Daytime glide zone (`76°F` floor / `78°F` demand / `77.3°F` batch) + quiet-on-idle fan governor |
| **Bedroom 2** | `climate.bedroom_2_mitp_heat_pump_3_climate` | Daytime glide zone (`80°F` floor / `82°F` demand / `81.3°F` batch) + quiet-on-idle fan governor |
| **Master Bedroom** | `climate.bedroom_mitp_heat_pump_1_climate` | Overnight cooling (`8:30 PM – 2:00 AM`, `76°F` floor) + winter closed-loop pre-heat (`3:45 AM – 4:45 AM`, `69°F` ceiling) |
| **Outdoor Thermistor** | `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` | Physical condenser thermistor (`1°C` / `1.8°F` step); gates winter pre-heat (`< 58°F`) |
| **Weather Entity** | `weather.home` | Regional weather reference |

## Storage & Telemetry Paths

* **Rolling Web Archive (90 days):** `/config/www/hvac_logs/latest_archive.json` *(must be a real directory—HA's `/local/` server blocks symlinks outside `/config/www/`)*
* **Synology NAS Mount:** `/media/HomeAssistant/Logs/`
  * `hvac_archive.db` — Permanent SQLite archive
  * `YYYY_MM.json` — Monthly JSON partitions
  * `raw_hvac_YYYY_MM_DD.csv` — Daily 24-hour raw CSV snapshots
  * `daily_glide_summary.csv` — Daily KPI summary log

## Documentation

* [CN105 & MXZ-4C36NA3 Hardware Notes](docs/cn105_hardware_notes.md)
* [Original Handoff Changelog](_Archive/thermal_glide_hvac_system_handoff_changelog.md)
