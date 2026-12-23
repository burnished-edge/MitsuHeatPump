# MitsuHeatPump — Thermal Glide HVAC Control & Telemetry Auditor

Local-first Home Assistant automation package and telemetry dashboard for a 4-zone **Mitsubishi `MXZ-4C36NA3`** (36,000 BTU ported multi-zone inverter heat pump) in Los Angeles / South Bay, CA (LADWP Residential R-1A), controlled locally over Wi-Fi via ESPHome `CN105` adapters.

## Repository Structure & Home Assistant Path Mapping

| Repo Path | Home Assistant / Target Path | Purpose |
| :--- | :--- | :--- |
| `packages/thermal_glide.yaml` | `/config/packages/thermal_glide.yaml` | Full HA package: helpers, modulation-delta template sensors, `history_stats`, closed-loop glide/batching/pre-heat automations, and telemetry exporters |
| `scripts/` | `/config/scripts/` | Standalone Python scripts (planned destination for extracted telemetry exporter & backfill tooling) |
| `www/glide_auditor.html` | `/config/www/glide_auditor.html` (served at `/local/glide_auditor.html`) | Multi-zone telemetry chart, compressor Gantt timeline, cycle table, and proxy wattage auditor (`v2.2`) |
| `docs/` | *(Repo documentation only)* | Hardware constraints (`CN105` / `MXZ-4C36NA3`), architecture notes, and calibration references |
| `_Archive/` | *(Historical snapshots)* | Original handoff changelog and baseline uploads preserved untouched for reference |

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
