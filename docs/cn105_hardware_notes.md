# Mitsubishi MXZ-4C36NA3, Indoor Heads & CN105 Hardware Notes

## Complete Equipment Inventory & Capacity Balance

* **Outdoor Condenser:** Mitsubishi `MXZ-4C36NA3` (3-ton / 36,000 BTU ported multi-zone inverter heat pump; no branch box / M-NET bus)
  * **Non-Ducted Cooling Capacity Range:** `11,700 – 36,400 BTU/h` (Rated `35,400 BTU/h`, Rated Input `~3,760 W` at 95°F outdoor)
  * **Heating Capacity:** Up to `~43,000 BTU/h` (Max Input `~3,850 W`)
* **Connected Indoor Heads (`39,000 BTU` total = `108%` connected ratio):**

| Zone | Model | Type | Rated BTU | Capacity Share | Native Fan Speeds | Vane / Louver Behavior |
| :--- | :--- | :--- | ---: | ---: | :--- | :--- |
| **Living Room** | `SLZ-KF12NA` | 4-way ceiling cassette | `12,000` | `30.8%` | `low` (25 dB), `medium` (30 dB), `high` (34 dB), `auto` *(no `quiet` mode)* | Native 4-way horizontal ceiling diffusion in cooling; leave `swing_mode` untouched |
| **Office** | `MSZ-GL09NA` | Wall-mount | `9,000` | `23.1%` | `quiet` (19 dB), `low`, `medium`, `high`, `auto` | Vertical vane `"1"` (horizontal cooling) |
| **Bedroom 2** | `MSZ-GL09NA` | Wall-mount | `9,000` | `23.1%` | `quiet` (19 dB), `low`, `medium`, `high`, `auto` | Vertical vane `"1"` (horizontal cooling) |
| **Master Bedroom** | `MSZ-GL09NA` | Wall-mount | `9,000` | `23.1%` | `quiet` (19 dB), `low`, `medium`, `high`, `auto` | Vertical vane `"1"` (cooling) / `"4"` (downward winter heating) |

## Why the Head Unit Models Directly Shape Control Strategy

1. **The `11,700 BTU/h` Turndown Floor vs. `9,000 BTU` Wall Heads:**
   * A single `MSZ-GL09NA` (`9,000 BTU/h`) is **smaller than the `MXZ-4C36NA3`'s minimum cooling turndown (`11,700 BTU/h`)**. Running any single bedroom/office head alone forces the outdoor compressor to cycle on/off at minimum speed (short-cycling + reduced COP).
   * In contrast, the `SLZ-KF12NA` (`12,000 BTU/h`) can absorb minimum turndown at full load, and **any 2+ heads calling together** (`18,000–21,000+ BTU/h`) put the inverter squarely inside its continuous high-efficiency modulation band.
   * **Actionable Consequence:**
     * Daytime opportunistic batching (`HVAC - 1`) keeps 2–3 zones synced.
     * Pre-cooling Master Bedroom `1°F` deeper (`75°F`, configurable via `input_number.mb_overlap_floor_temp`) during the `8:30 PM – 10:00 PM` multi-zone overlap builds a larger thermal buffer so Master Bedroom doesn't have to short-cycle solo on a 9k head after daytime heads turn off at `10:00 PM`.
2. **`SLZ-KF12NA` Cassette Fan & Vane Handling (`HVAC - 1` & `HVAC - 3B`):**
   * Unlike the three `MSZ-GL09NA` wall units, the `SLZ-KF12NA` cassette has **no `quiet` fan speed** (`low` at 25 dB is its lowest native speed) and uses 4-way ceiling louvers designed for horizontal cooling dispersion.
   * Therefore, `HVAC - 1` sets `fan_mode: auto` on `SLZ-KF12NA` without overriding `swing_mode`, and `HVAC - 3B` drops `SLZ-KF12NA` to `fan_mode: low` during thermo-off idle (while dropping the three `MSZ-GL09NA` wall units to `fan_mode: quiet`).

## Utility Tariff Context (LADWP R-1A — Non-TOU)

* **No Time-of-Use (TOU) Rates:** LADWP Residential `R-1A` is a **flat tiered rate** (Tier 1 / Tier 2 / Tier 3 by kWh volume, no 4–9 PM peak surcharge).
* **Optimization Goal:** Pure **total kWh minimization (maximizing seasonal COP)** rather than peak-hour shifting. Running daytime cooling `3:30 PM – 10:00 PM` takes advantage of dropping South Bay coastal/evening outdoor temperatures (higher condenser COP) and lower solar gain without any TOU penalty.

## Why Compressor Frequency (Hz) Won't Show Over CN105

* **Indoor `CN105` Does Not Receive Outdoor Inverter Hz:** On Mitsubishi multi-zone `MXZ` condensers, each indoor head's `CN105` port communicates only with that indoor unit's control board. Unlike many single-zone (`MUZ`) systems, the outdoor multi-zone condenser does not pass live compressor frequency (Hz) or real-time input power (W) down to the indoor head units.
* **Sensor Stays Stuck at `0.0 Hz` / `unavailable`:** Exposing `compressor_frequency` over `CN105` / ESPHome on multi-zone `MXZ` units consistently reports `0.0 Hz` (or `unavailable`) even while `hvac_action` is actively `cooling` or `heating`.
* **Ported `MXZ-4C36NA3` Has No Branch-Box Bus Tap:** Branch-box multi-zone systems can sometimes expose outdoor compressor frequency and current through an M-NET / multi-zone bus controller. The ported `MXZ-4C36NA3` series (where each head's lineset connects directly to the outdoor condenser) does not support that interface.

## Power Visibility Options

1. **Software Calibrated Proxy Model (`www/glide_auditor.html` `v2.4`):** Combines `hvac_action` across all four heads using exact head BTU weights (`SLZ-KF12NA` `12k` vs `MSZ-GL09NA` `9k`), separate cooling vs. heating curves, outdoor-ambient COP & cold-night crankcase heater adjustments, and exact event-driven sweep-line integration.
2. **True Live Modulation (Hardware):** Clamping a local 240V CT energy monitor (e.g., Shelly Pro EM-50 or an ESPHome-flashed Emporia Vue) directly onto the outdoor condenser's dedicated 240V breaker circuit is the only way to measure exact inverter ramp-up/ramp-down and true wattage on a ported `MXZ-4C36NA3`.

## Outdoor Condenser Thermistor Behavior

* **Entity:** `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` (`1°C` / `1.8°F` step resolution over `CN105`).
* **Late-Morning Solar Spike (`~11:30 AM`):** Direct sun on the unshaded outdoor cabinet creates a `+15.5°F` to `+18°F` artifact compared to nearby METAR stations (`KHHR`). Because daytime cooling is 100% indoor-driven, this does not affect cooling triggers.
* **Evening Thermal Lag:** Cabinet thermal mass + stagnant air when the outdoor fan is idle cause a few degrees of lag in the evening.
* **Overnight Accuracy (`3:45 AM`):** By `3:45 AM` (well after sunset and the `2:00 AM` shutoff), the thermistor equalizes within `0.4–3.0°F` of ambient air, making it suitable for local winter pre-heat gating (with `weather.home` fallback if unavailable).
