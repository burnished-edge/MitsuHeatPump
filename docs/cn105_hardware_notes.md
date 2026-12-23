# Mitsubishi MXZ-4C36NA3 & CN105 Hardware Notes

## Why Compressor Frequency (Hz) Won't Show Over CN105

* **Indoor `CN105` Does Not Receive Outdoor Inverter Hz:** On Mitsubishi multi-zone `MXZ` condensers, each indoor head's `CN105` port communicates only with that indoor unit's control board. Unlike many single-zone (`MUZ`) systems, the outdoor multi-zone condenser does not pass live compressor frequency (Hz) or real-time input power (W) down to the indoor head units.
* **Sensor Stays Stuck at `0.0 Hz` / `unavailable`:** Exposing `compressor_frequency` over `CN105` / ESPHome on multi-zone `MXZ` units consistently reports `0.0 Hz` (or `unavailable`) even while `hvac_action` is actively `cooling` or `heating`.
* **Ported `MXZ-4C36NA3` Has No Branch-Box Bus Tap:** Branch-box multi-zone systems can sometimes expose outdoor compressor frequency and current through an M-NET / multi-zone bus controller. The ported `MXZ-4C36NA3` series (where each head's lineset connects directly to the outdoor condenser) does not support that interface.

## Power Visibility Options

1. **Software Proxy Load Model (`www/glide_auditor.html`):** Combines `hvac_action` across all four indoor heads (tracking solo vs. 2+ zone overlap) and estimates condenser power from active zone count plus summed `ΔT`:
   * Standby/Idle: `15 W + (7 W × idle_fan_zones)`
   * Active Compressor: `min(3150, round(420 + (active_zones - 1) * 180 + (sum_delta_T * 320)))`
2. **True Live Modulation (Hardware):** The only reliable way to measure exact inverter ramp-up/ramp-down and true wattage in Home Assistant on a ported `MXZ-4C36NA3` is clamping a local 240V CT energy monitor (e.g., Shelly EM / Pro EM-50 or an ESPHome-flashed Emporia Vue) directly onto the outdoor condenser's dedicated 240V breaker circuit.

## Outdoor Condenser Thermistor Behavior

* **Entity:** `sensor.bedroom_mitp_heat_pump_1_outdoor_temperature` (`1°C` / `1.8°F` step resolution over `CN105`).
* **Late-Morning Solar Spike (`~11:30 AM`):** Direct sun on the unshaded outdoor cabinet creates a `+15.5°F` to `+18°F` artifact compared to nearby METAR stations (`KHHR`). Because daytime cooling is 100% indoor-driven, this does not affect cooling triggers.
* **Evening Thermal Lag:** Cabinet thermal mass + stagnant air when the outdoor fan is idle cause a few degrees of lag in the evening.
* **Overnight Accuracy (`3:45 AM`):** By `3:45 AM` (well after sunset and the `2:00 AM` shutoff), the thermistor equalizes within `0.4–3.0°F` of ambient air, making it suitable for local winter pre-heat gating.
