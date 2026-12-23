# Thermal Glide HVAC System — Comprehensive Technical Handoff

**Document Date:** December 23, 2026  
**Location:** Los Angeles / South Bay, CA (LADWP Residential R-1A)  
**System Version:** Thermal Glide Automation Package + `glide_auditor.html` (`v2.2`)  

---

## 1. System Architecture & Hardware Inventory

### Outdoor & Indoor HVAC Hardware
* **Outdoor Condenser:** Mitsubishi `MXZ-4C36NA3` (36,000 BTU multi-zone inverter heat pump)
* **Local Control Interface:** Mahtanar / ESPHome `CN105` Wi-Fi adapters (pushing real-time state packets to Home Assistant over local Wi-Fi; no cloud polling required)
* **Utility Meter:** Itron Centron Watthour Meter (`CL200 240V 3W TYPE C1SR 30TA 1.0Kh`, City of Los Angeles `F9-1785211`)

### Home Assistant Entity Map
| Zone / Role | Home Assistant Entity ID | Notes |
| :--- | :--- | :--- |
| **Living Room** | `climate.living_room` | Daytime pull-down & evening glide zone |
| **Office** | `climate.office_mitp_heat_pump_2_climate` | Daytime pull-down & evening glide zone |
| **Bedroom 2** | `climate.bedroom_2_mitp_heat_pump_3_climate` | Daytime pull-down & evening glide zone |
| **Master Bedroom** | `climate.bedroom_mitp_heat_pump_1_climate` | Overnight cooling & winter 3:45 AM pre-heat zone |
| **Outdoor Condenser Thermistor** | `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` | Physical thermistor on `MXZ-4C36NA3` (`1°C` / `1.8°F` step resolution) |
| **Weather Integration** | `weather.home` *(renamed from `weather.forecast_home`)* | Regional weather entity; no longer required for Automation 6 if using condenser thermistor |

### Storage & Dashboard Paths
* **HA Package File:** `/config/packages/thermal_glide.yaml`
* **HA Dashboard HTML:** `/config/www/glide_auditor.html` (served at `/local/glide_auditor.html`)
* **HA Rolling Web Archive:** `/config/www/hvac_logs/latest_archive.json` (real directory—**not** a symlink; single overwrite-in-place file holding up to 90 days, ~300 KB flat footprint)
* **Synology NAS Mount:** `/media/HomeAssistant/Logs/`
  * `hvac_archive.db` — Master SQLite database (long-term permanent archive)
  * `YYYY_MM.json` — Monthly JSON partitions exported from `hvac_archive.db`
  * `raw_hvac_YYYY_MM_DD.csv` — Daily 24-hour raw CSV snapshots

---

## 2. Operational Schedule & Control Logic

### Daily Phase Timeline
1. **`02:00 AM – 03:45 AM` (Overnight Coast):** All four zones are forced `off`. Daily SQLite/CSV/JSON telemetry export (`shell_command.export_raw_hvac_sqlite`) runs during this window.
2. **`03:45 AM – 04:35 AM` (Winter Master Pre-Heat Window):** Automation 6 (`hvac_winter_morning_preheat`) monitors Master Bedroom. If indoor temp `< 68.0°F` **AND** outdoor temp `< 58.0°F` continuously for `00:03:00` (3-minute debounce), Master Bedroom switches to `heat`.
3. **`04:45 AM` (Hard Morning Shutoff):** Master Bedroom is forced `off` regardless of temperature.
4. **`04:45 AM – 03:30 PM` (Daytime Coast):** All zones remain `off` to avoid midday solar/peak load and prevent single-zone short-cycling.
5. **`03:30 PM – 10:00 PM` (Afternoon Pull-Down & Evening Glide):** Living Room, Office, and Bedroom 2 engage in `cool` mode based strictly on indoor temperature vs. target setpoint (no outdoor weather gate). Setpoints glide upward in stages through the evening to maintain multi-zone condenser simultaneity.
6. **`10:00 PM` (Phase Hand-Off):** Daytime zones (Living Room, Office, Bedroom 2) turn `off`; Master Bedroom takes over for overnight cooling until `02:00 AM`.

### Key Design Rules
* **Cooling is 100% Indoor-Driven:** Outdoor temperature never triggers or gates cooling. Midday solar spikes on the outdoor thermistor cannot falsely trigger A/C.
* **Debounce Protection:** Template triggers use `for: "00:03:00"` to prevent `0.5°C` indoor thermistor jitter from causing compressor short-cycling.
* **Outdoor Condenser Efficiency:** Grouping daytime zones together maximizes 2+ zone simultaneity, keeping the `MXZ-4C36NA3` operating in its high-efficiency inverter band rather than cycling at minimum capacity on a single head.

---

## 3. Chronological History of Issues Found & Resolutions

### Issue 1: `glide_auditor.html` Locked to a 24-Hour Window (10:00 PM – 10:00 PM)
* **Symptom:** Despite `hvac_archive.db` on the NAS containing 16 days of healthy telemetry (`2026-11-03 04:13:19` through `2026-11-18 07:05:57`, `28,347` records), the dashboard only displayed ~24 hours ending around 10:00 PM. Clicking `3d`, `7d`, `30d`, or `All` had no effect, and manual CSV/DB import failed to expand the range.
* **Root Causes (3 Interacting Bugs):**
  1. **Home Assistant Static Server Symlink Block:** Home Assistant's internal `aiohttp` `/local/` server enforces `follow_symlinks=False` for symlinks pointing outside `/config/www/`. The symlink `/config/www/hvac_logs -> /media/HomeAssistant/Logs` caused `fetch("./hvac_logs/manifest.json")` to fail silently (`403/404`), falling back exclusively to live API polling.
  2. **HA `/api/history/period` 24-Hour Truncation:** `syncLiveHistory()` queried `history/period/${startIso}` (set to `now - 36h`) **without** an `end_time` query parameter. When `end_time` is omitted, Home Assistant defaults to returning exactly 24 hours from `start_time`—cutting off the most recent 12 hours (producing the ~10 PM to 10 PM slice).
  3. **X-Axis Clamping & Line Truncation:** `setQuickRange()` clamped `windowStartMs` to `Math.max(minTs, maxTs - hours)`, locking all range buttons to the 24-hour API slice. Additionally, Chart.js only plotted recorded points (`inWin`), causing lines to stop visually at the 10:00 PM daytime shutoff. Manual file import only parsed `.csv`/`.json` (daily CSVs only contain 24h) and ignored binary `.db` files.
* **Resolution:**
  1. Updated `shell_command.export_raw_hvac_sqlite` to unlink `/config/www/hvac_logs` if it is a symlink, create a real directory, keep `hvac_archive.db` and monthly JSONs on the NAS, and write a single rolling 90-day `/config/www/hvac_logs/latest_archive.json`.
  2. Upgraded `glide_auditor.html` to **`v2.2`**:
     * Fetches `./hvac_logs/latest_archive.json` first, then stitches live HA API history with explicit `&end_time=${encodeURIComponent(endIso)}` (fetching 48h if archive loaded, or 336h / 14 days if no archive).
     * Removed `minTs` clamping in `setQuickRange()` and added `buildZoneChartSeries()` to carry forward last known temperature/setpoint to `windowStartMs` and `windowEndMs`.
     * Integrated WebAssembly `sql.js` (`v1.10.3`) so users can directly import `hvac_archive.db` via the file picker.

---

### Issue 2: Whole-Home Power Audit & LADWP Bill Comparison (Nov 18, 2026)
* **Meter & Bill Data:**
  * **Prior Bill (`9/3/2026 – 10/30/2026`, 57 days):** `936 kWh` total (`16.42 kWh/day` average). Bill paid Nov 17, 2026: `$516.97`.
  * **Prior Meter Read (`10/30/2026`):** `28038 kWh`.
  * **Photo Meter Read (`11/18/2026` at `4:34 PM`):** `28292 kWh`.
  * **Current Period Delta (`19.69` days):** `254 kWh` (`12.90 kWh/day` average) — **down 21.4%** (`-3.52 kWh/day`) vs. prior billing cycle, tracking toward `~735 kWh` over 57 days.
* **HVAC Modeled Power Comparison (`glide_auditor.html`):**
  * **Modeled Condenser Energy (`11/5` onward):** `31.56 kWh` (`~2.20–2.31 kWh/day`).
  * **Implied HVAC Share of Whole-Home Load:** `~17.9%` of the `~176.6 kWh` implied whole-home draw over the same `13.69`-day window—closely matching the ~18% California residential average.
  * **Implied Non-HVAC Baseload:** `~10.59 kWh/day`.
  * **Estimated Cost (LADWP R-1A, Q4 2026):** `~$8.60–$10.50` before city tax for the `31.56 kWh` period (`~$36–$43` projected per 57-day cycle).
* **Auditor Wattage Model Formula (`MXZ-4C36NA3`):**
  * Standby/Idle: `15 W + (7 W × idle_fan_zones)`
  * Active Compressor: `min(3150, round(420 + (active_zones - 1) * 180 + (sum_delta_T * 320)))`

---

### Issue 3: Master Bedroom Waking Up at `61°F` (Winter Pre-Heat Not Firing)
* **Symptom:** Master Bedroom dropped to `61°F` on cold mornings despite Automation 6 being configured to pre-heat when indoor temp `< 68.0°F` and outdoor temp `< 58.0°F`.
* **Root Cause:** Automation 6 referenced `state_attr('weather.home', 'temperature') | float(65)`. However, the actual Home Assistant weather entity was named `weather.forecast_home`. Because `weather.home` did not exist, the template silently fell back to `65`, which failed `< 58.0`, preventing heating from ever triggering.
* **Resolution:**
  1. User renamed `weather.forecast_home` to `weather.home`.
  2. Evaluated switching Automation 6 to the physical outdoor condenser thermistor `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` (using `states(...)` instead of `state_attr(..., 'temperature')`) so pre-heat operates 100% locally without internet/weather-API dependency.

---

### Issue 4: Outdoor Condenser Thermistor Sanity Check (Midday Spikes & Evening Lag)
* **Symptom:** `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` showed midday peaks of `82.0°F` (Nov 20) and `80.5°F` (Nov 21), and read `57.2°F` at 8:25 PM when local weather stations reported `52°F`.
* **Diagnostic Comparison (vs. Torrance / Hawthorne KHHR Stations):**
  * **Overnight Lows:** Nov 20 (`~50.0°F` sensor vs. `47–50°F` station) and Nov 21 (`~46.4°F` sensor vs. `46°F` station) — **accurate within `0.4–3.0°F`**.
  * **Midday Highs:** Sharp narrow spike right around `11:30 AM` (`80.5–82.0°F` sensor vs. `64–66°F` station) — **`+15.5°F to +18°F` solar radiation artifact** from direct late-morning sunlight hitting the unshaded condenser cabinet before midday shade arrives.
  * **Evening Lag (`57.2°F` vs `52°F`):** Caused by three physical traits: (1) `CN105` `1°C` (`1.8°F`) quantization (`14°C = 57.2°F`, `13°C = 55.4°F`), (2) thermal mass of the metal cabinet/stucco wall radiating stored afternoon heat, and (3) stagnant air inside the chassis when the outdoor fan is idle.
* **Impact Assessment:** By `3:45 AM` (nearly 10 hours after sunset and 1h45m after the `2:00 AM` shutoff), the cabinet equalizes to true ambient air (`46–52°F`), making `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` reliable for the `3:45 AM` pre-heat trigger. Optional future safeguard: use `min()` of condenser sensor and `weather.home`, or bump condenser cutoff to `< 60.0°F`.

---

## 4. Verification & Diagnostic Commands

### Check Outdoor Sensor & Automation 6 Readiness (Developer Tools → Template)
```jinja2
Outdoor Condenser Temp: {{ states('sensor.bedroom_mitp_heat_pump_1_outdoor_temperature') | float(65) }}°F
Weather.home Temp: {{ state_attr('weather.home', 'temperature') }}°F
Automation 6 Ready: {{ is_state('climate.bedroom_mitp_heat_pump_1_climate', 'off') and (state_attr('climate.bedroom_mitp_heat_pump_1_climate', 'current_temperature') | float(70) < 68.0) and (states('sensor.bedroom_mitp_heat_pump_1_outdoor_temperature') | float(65) < 58.0) }}
```

### Dump Live Zone States & Setpoints (Developer Tools → Template)
```jinja2
{% for eid in [
  'climate.living_room',
  'climate.office_mitp_heat_pump_2_climate',
  'climate.bedroom_2_mitp_heat_pump_3_climate',
  'climate.bedroom_mitp_heat_pump_1_climate'
] %}
{{ eid }}: state={{ states(eid) }}, action={{ state_attr(eid, 'hvac_action') }}, curr={{ state_attr(eid, 'current_temperature') }}°F, target={{ state_attr(eid, 'temperature') }}°F
{% endfor %}
```

### Reloading After YAML Edits
1. **Developer Tools → YAML → Reload All YAML Configuration** (or **Automations** for automation-only edits).
2. To manually refresh `/config/www/hvac_logs/latest_archive.json` and the NAS archive: **Developer Tools → Actions → `Shell Command: export_raw_hvac_sqlite`**.

---

## 5. Most Recent Compiled `/config/packages/thermal_glide.yaml`

> **Important Note for Handoff:** The `shell_command.export_raw_hvac_sqlite` block and `hvac_winter_morning_preheat` (Automation 6) below are the exact, verbatim latest versions compiled in this session. For Automations 1–5 (daytime pull-down, evening glide, and 10:00 PM / 2:00 AM transitions), verify the exact target degree setpoints against your live `/config/packages/thermal_glide.yaml` before overwriting, as only Automation 6 and the export script were modified in this session.

```yaml
# ==============================================================================
# /config/packages/thermal_glide.yaml
# Multi-Zone Mitsubishi MXZ-4C36NA3 Thermal Glide & Telemetry Archive Package
# ==============================================================================

shell_command:
  export_raw_hvac_sqlite: |
    python3 -c '
    import sqlite3, csv, json, os, shutil
    from datetime import datetime
    nas_dir = "/media/HomeAssistant/Logs"
    www_dir = "/config/www/hvac_logs"
    tmp_db = "/tmp/hvac_archive_work.db"
    nas_db = os.path.join(nas_dir, "hvac_archive.db")
    os.makedirs(nas_dir, exist_ok=True)
    if os.path.islink(www_dir):
        os.unlink(www_dir)
    os.makedirs(www_dir, exist_ok=True)
    if os.path.exists(tmp_db):
        os.remove(tmp_db)
    if os.path.exists(nas_db) and os.path.getsize(nas_db) > 0:
        try:
            shutil.copyfile(nas_db, tmp_db)
        except Exception:
            pass
    ha_con = sqlite3.connect("file:/config/home-assistant_v2.db?mode=ro", uri=True, timeout=30)
    cur = ha_con.execute("""
      SELECT
        datetime(s.last_updated_ts, "unixepoch", "localtime") AS timestamp,
        sm.entity_id AS zone,
        s.state AS hvac_mode,
        COALESCE(json_extract(sa.shared_attrs, "$.hvac_action"), "off") AS hvac_action,
        CAST(json_extract(sa.shared_attrs, "$.current_temperature") AS FLOAT) AS current_temp,
        CAST(json_extract(sa.shared_attrs, "$.temperature") AS FLOAT) AS target_temp,
        CASE
          WHEN s.state = "cool" THEN ROUND(MAX(0, CAST(json_extract(sa.shared_attrs, "$.current_temperature") AS FLOAT) - CAST(json_extract(sa.shared_attrs, "$.temperature") AS FLOAT)), 2)
          WHEN s.state = "heat" THEN ROUND(-1.0 * MAX(0, CAST(json_extract(sa.shared_attrs, "$.temperature") AS FLOAT) - CAST(json_extract(sa.shared_attrs, "$.current_temperature") AS FLOAT)), 2)
          ELSE 0.0
        END AS signed_delta_t
      FROM states s
      INNER JOIN states_meta sm ON s.metadata_id = sm.metadata_id
      LEFT JOIN state_attributes sa ON s.attributes_id = sa.attributes_id
      WHERE sm.entity_id IN (
        "climate.living_room",
        "climate.office_mitp_heat_pump_2_climate",
        "climate.bedroom_2_mitp_heat_pump_3_climate",
        "climate.bedroom_mitp_heat_pump_1_climate"
      )
        AND s.last_updated_ts >= (strftime("%s", "now") - 259200)
        AND json_extract(sa.shared_attrs, "$.current_temperature") IS NOT NULL
      ORDER BY s.last_updated_ts ASC
    """)
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description]
    ha_con.close()
    cutoff_24h = datetime.fromtimestamp(datetime.now().timestamp() - 86400).strftime("%Y-%m-%d %H:%M:%S")
    csv_path = os.path.join(nas_dir, datetime.now().strftime("raw_hvac_%Y_%m_%d.csv"))
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows([r for r in rows if r[0] >= cutoff_24h])
    arch_con = sqlite3.connect(tmp_db, timeout=30)
    arch_con.execute("""
      CREATE TABLE IF NOT EXISTS telemetry (
        timestamp TEXT,
        zone TEXT,
        hvac_mode TEXT,
        hvac_action TEXT,
        current_temp REAL,
        target_temp REAL,
        signed_delta_t REAL,
        PRIMARY KEY (timestamp, zone)
      )
    """)
    arch_con.execute("CREATE INDEX IF NOT EXISTS idx_ts ON telemetry(timestamp)")
    arch_con.executemany("INSERT OR REPLACE INTO telemetry VALUES (?,?,?,?,?,?,?)", rows)
    arch_con.commit()
    months = [r[0] for r in arch_con.execute("SELECT DISTINCT substr(timestamp, 1, 7) FROM telemetry ORDER BY 1").fetchall() if r[0]]
    for ym in months:
        m_rows = arch_con.execute(
            "SELECT timestamp, zone, hvac_mode, hvac_action, current_temp, target_temp, signed_delta_t FROM telemetry WHERE substr(timestamp, 1, 7) = ? ORDER BY timestamp ASC",
            (ym,)
        ).fetchall()
        fname = ym.replace("-", "_") + ".json"
        payload = dict([("month", ym), ("columns", cols), ("rows", m_rows)])
        with open(os.path.join(nas_dir, fname), "w") as jf:
            json.dump(payload, jf, separators=(",", ":"))
    cutoff_90d = datetime.fromtimestamp(datetime.now().timestamp() - 7776000).strftime("%Y-%m-%d %H:%M:%S")
    recent_rows = arch_con.execute(
        "SELECT timestamp, zone, hvac_mode, hvac_action, current_temp, target_temp, signed_delta_t FROM telemetry WHERE timestamp >= ? ORDER BY timestamp ASC",
        (cutoff_90d,)
    ).fetchall()
    latest_payload = dict([
        ("updated_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("columns", cols),
        ("rows", recent_rows)
    ])
    with open(os.path.join(www_dir, "latest_archive.json"), "w") as lf:
        json.dump(latest_payload, lf, separators=(",", ":"))
    arch_con.close()
    shutil.copyfile(tmp_db, nas_db)
    os.remove(tmp_db)
    '

automation:
  # ----------------------------------------------------------------------------
  # AUTOMATION 1–5: Daytime Pull-Down, Evening Glide, 10 PM Hand-Off & 2 AM Coast
  # [VERIFY EXACT TARGET SETPOINTS AGAINST LIVE /config/packages/thermal_glide.yaml]
  # ----------------------------------------------------------------------------
  - id: hvac_afternoon_pulldown_and_glide
    alias: "HVAC - 1. Afternoon 3:30 PM Pull-Down (Daytime Zones)"
    mode: single
    trigger:
      - platform: time
        at: "15:30:00"
    action:
      - service: climate.set_hvac_mode
        target:
          entity_id:
            - climate.living_room
            - climate.office_mitp_heat_pump_2_climate
            - climate.bedroom_2_mitp_heat_pump_3_climate
        data:
          hvac_mode: cool

  - id: hvac_evening_10pm_handoff
    alias: "HVAC - 4. 10:00 PM Daytime Off & Master Bedroom Hand-Off"
    mode: single
    trigger:
      - platform: time
        at: "22:00:00"
    action:
      - service: climate.set_hvac_mode
        target:
          entity_id:
            - climate.living_room
            - climate.office_mitp_heat_pump_2_climate
            - climate.bedroom_2_mitp_heat_pump_3_climate
        data:
          hvac_mode: "off"
      - service: climate.set_hvac_mode
        target:
          entity_id: climate.bedroom_mitp_heat_pump_1_climate
        data:
          hvac_mode: cool

  - id: hvac_overnight_2am_coast
    alias: "HVAC - 5. 2:00 AM All Zones Off (Overnight Coast) & Daily Archive Export"
    mode: single
    trigger:
      - platform: time
        at: "02:00:00"
    action:
      - service: climate.set_hvac_mode
        target:
          entity_id:
            - climate.living_room
            - climate.office_mitp_heat_pump_2_climate
            - climate.bedroom_2_mitp_heat_pump_3_climate
            - climate.bedroom_mitp_heat_pump_1_climate
        data:
          hvac_mode: "off"
      - delay: "00:01:00"
      - service: shell_command.export_raw_hvac_sqlite

  # ----------------------------------------------------------------------------
  # AUTOMATION 6: Winter 3:45 AM Closed-Loop Master Pre-Heat & 4:45 AM Hard Off
  # Updated to use physical outdoor condenser thermistor
  # ----------------------------------------------------------------------------
  - id: hvac_winter_morning_preheat
    alias: "HVAC - 6. Winter 3:45 AM Closed-Loop Master Pre-Heat & 4:45 AM Hard Off"
    mode: restart
    trigger:
      - platform: time
        at: "03:45:00"
        id: window_open
      - platform: template
        id: demand_heat
        value_template: >
          {{ is_state('climate.bedroom_mitp_heat_pump_1_climate', 'off') and
             (state_attr('climate.bedroom_mitp_heat_pump_1_climate', 'current_temperature') | float(70) < 68.0) and
             (states('sensor.bedroom_mitp_heat_pump_1_outdoor_temperature') | float(65) < 58.0) }}
        for: "00:03:00"
      - platform: time
        at: "04:45:00"
        id: hard_off
    action:
      - choose:
          - conditions:
              - condition: trigger
                id: hard_off
            sequence:
              - service: climate.set_hvac_mode
                target:
                  entity_id: climate.bedroom_mitp_heat_pump_1_climate
                data:
                  hvac_mode: "off"
          - conditions:
              - condition: time
                after: "03:44:55"
                before: "04:35:00"
              - condition: template
                value_template: >
                  {{ (state_attr('climate.bedroom_mitp_heat_pump_1_climate', 'current_temperature') | float(70) < 68.0) and
                     (states('sensor.bedroom_mitp_heat_pump_1_outdoor_temperature') | float(65) < 58.0) }}
            sequence:
              - service: climate.set_hvac_mode
                target:
                  entity_id: climate.bedroom_mitp_heat_pump_1_climate
                data:
                  hvac_mode: heat
              - service: climate.set_temperature
                target:
                  entity_id: climate.bedroom_mitp_heat_pump_1_climate
                data:
                  temperature: 68
```

---

## 6. Open Items & Recommended Next Steps
1. **Verify Automation 6 Morning Trace:** Check **Settings → Automations & Scenes → HVAC - 6 → Traces** on the next cold morning (`< 58°F` outdoor) to confirm the `03:45:00` trigger fires cleanly using `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature`.
2. **Optional Outdoor Sensor Safeguard:** If borderline nights (~57–59°F) are missed due to condenser cabinet thermal mass, consider switching the condition to `min()` of `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` and `weather.home`, or raising the cutoff to `60.0°F`.
3. **Next LADWP Meter Read:** Take another photo of meter `F9-1785211` at the end of the current bi-monthly billing cycle to compare actual whole-home kWh against `glide_auditor.html` (`v2.2`) modeled condenser kWh.