# MitsuHeatPump — Thermal Glide HVAC Control & Telemetry Auditor

Local-first Home Assistant automation package and 100% offline telemetry dashboard for a 4-zone **Mitsubishi `MXZ-4C36NA3`** (36,000 BTU ported multi-zone inverter heat pump) with **`1× SLZ-KF12NA`** (12k ceiling cassette) + **`3× MSZ-GL09NA`** (9k wall-mounts) in Los Angeles / South Bay, CA (**LADWP Residential R-1A tiered, non-TOU**), controlled locally over Wi-Fi via ESPHome `CN105` adapters.

## Repository Structure & Home Assistant Path Mapping

| Repo Path | Home Assistant / Target Path | Purpose |
| :--- | :--- | :--- |
| `packages/thermal_glide.yaml` | `/config/packages/thermal_glide.yaml` | Full HA package: Season Mode, cooling & winter heating Thermal Glide, Manual Soft-Ramp Engine (`HVAC - 0` / `0B` + clamp script), per-zone `timer.hvac_override_*`, modulation sensors, `history_stats`, `SLZ-KF12NA`/`MSZ-GL09NA` fan governance, and NAS export failure alerts |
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
2. Restart Home Assistant once when adding new `input_select`, `input_datetime`, `input_boolean`, `input_number`, `timer`, or `script` helpers (afterwards, YAML reloads suffice for logic edits).
3. Run **Developer Tools → Actions → `shell_command.export_raw_hvac_sqlite`** once to transparently migrate `hvac_archive.db` (`ts_utc` + `environment` table) and generate the updated `/config/www/hvac_logs/latest_archive.json`.
4. Hard-refresh `/local/glide_auditor.html` to load `v2.4`.

## Hardware & Entity Map

* **Outdoor Condenser:** Mitsubishi `MXZ-4C36NA3` (`11,700–36,400 BTU/h` cooling; `11,400–43,000 BTU/h` heating at `47°F`; `39,000 BTU` connected = `108%`)
* **Utility Tariff:** LADWP Residential `R-1A` (tiered, **no Time-of-Use rates** — optimization targets pure total kWh / seasonal COP)
* **Utility Meter:** Itron Centron (`CL200 240V 3W TYPE C1SR`, LADWP `F9-1785211`)

| Zone / Sensor | Model / Spec | Home Assistant Entity ID | Role |
| :--- | :--- | :--- | :--- |
| **Living Room** | `SLZ-KF12NA` (12k cassette) | `climate.living_room` | Cool glide (`76°F` / `78°F` / `77.3°F`), `low`-on-idle cool fan governor, 7 PM self-tuner; Winter heat (`68°F` evening, `67°F` 3:45 AM batch) |
| **Office** | `MSZ-GL09NA` (9k wall) | `climate.office_mitp_heat_pump_2_climate` | Cool glide (`76°F` / `78°F` / `77.3°F`), `quiet`-on-idle; Winter evening heat (`68°F` ceiling, downward vane `"4"`) |
| **Bedroom 2** | `MSZ-GL09NA` (9k wall) | `climate.bedroom_2_mitp_heat_pump_3_climate` | Cool glide (`80°F` / `82°F` / `81.3°F`, or `76°F` Guest Mode); Winter heat (Guest Mode only: `68°F` evening, `64°F` overnight floor) |
| **Master Bedroom** | `MSZ-GL09NA` (9k wall) | `climate.bedroom_mitp_heat_pump_1_climate` | Cool overlap (`8:30–10 PM` `75°F` → `76°F` until `2 AM`); Winter heat (`8:30–10 PM` `68°F`, `10 PM–3:45 AM` `64°F` floor → `66°F` coast, `3:45–4:45 AM` `69°F`) |
| **Outdoor Thermistor** | Condenser thermistor (`1°C` step) | `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` | Primary winter `3:45 AM` pre-heat outdoor gate (`< 60°F`, with `weather.home` fallback + warning) |
| **Weather Entity** | Regional weather | `weather.home` | Fallback outdoor temp & daytime ambient reference |

## Winter Heating Glide & Manual Soft-Ramp Behavior

* **Winter Heating Glide (`HVAC - 6A / 6B / 6C / 6`, active in `Auto` & `Heat Only`):**
  * **Evening Pre-Charge (`5:00 PM – 10:00 PM`, `winter_heat_start`):** Wakes LR/Office (+ B2 in Guest Mode, + MB `8:30–10:00 PM`) below `66°F` (batches `< 66.7°F`), glides `+2°F` to `68°F`, then coasts to `off` after `3m` idle.
  * **Overnight Sleep Floor Guard (`10:00 PM – 3:45 AM`):** Keeps MB (and B2 if Guest Mode) above `64°F` (`winter_overnight_floor_temp`); warms to `66°F` and coasts to `off`.
  * **Morning Pre-Heat (`3:45 AM – 4:45 AM`):** Wakes MB (to `69°F`) and, by default, Living Room `12k` (`winter_morning_lr_batch: true`, to `67°F`) when MB `< 68°F` and outdoor `< 60°F` (`winter_morning_outdoor_cutoff`); hard off at `4:45 AM`.
  * **Mutual Exclusion:** Never starts heating while any zone is in `cool`, or cooling while any zone is in `heat`. `HVAC - 3B` remains cooling-only (Mitsubishi handles heating cold-draft fan stop natively).
* **Manual Large-Swing Soft-Ramp (`HVAC - 0`, `HVAC - 0B`, `script.hvac_apply_soft_ramp_clamp`):**
  * Any manual `heat` or `cool` adjustment with a directional swing `>= 3.0°F` (UI or IR remote) clamps the immediate setpoint to `curr ± step` (default `2.0°F`) and steps closed-loop (`45s` debounce) until reaching your requested target.
  * **Double-Tap Turbo Bypass:** Repeating the same (or further) target within `60s` cancels the ramp immediately and delivers full-speed heating/cooling.
  * Turning a unit `off`, changing mode, making a small `< 3°F` nudge, or letting the override timer expire cleanly clears the ramp flag.

## Dashboard Control Helpers (Recommended Lovelace Card Entities)

* `input_select.hvac_season_mode` — `Auto` / `Cool Only` / `Heat Only` (default `Auto`)
* `input_boolean.thermal_glide_enabled` — Master automation pause / vacation mode *(telemetry archival still runs at 2:00 AM)*
* `input_boolean.b2_guest_mode` — Lowers Bedroom 2 cooling to `76/78°F` and enables Bedroom 2 winter heating (`68°F` evening / `64°F` overnight floor)
* `input_boolean.mb_overlap_precool_enabled` & `input_number.mb_overlap_floor_temp` — Controls `8:30–10:00 PM` Master Bedroom overlap pre-cool floor (default `75°F`)
* `input_datetime.winter_heat_start`, `input_number.winter_evening_ceiling_temp` (`68°F`), `input_number.winter_overnight_floor_temp` (`64°F`), `input_number.winter_morning_outdoor_cutoff` (`60°F`), `input_boolean.winter_morning_lr_batch` (`on`)
* `input_boolean.hvac_manual_soft_ramp_enabled` (`on`), `input_number.hvac_soft_ramp_step` (`2.0°F`), `sensor.hvac_active_soft_ramp_summary`
* Per-zone ramp visibility helpers: `input_boolean.hvac_ramp_active_*` & `input_number.hvac_ramp_target_*`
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
