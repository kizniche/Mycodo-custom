# Antifoam Controller (reCamera Optical Sentinel)

Intelligent dynamic antifoam dosing controller for Mycodo, integrating with the **Seeed Studio reCamera** bioreactor foam sentinel.

---

## 🎯 Features

1. **reCamera Vision Trigger**: Subscribes to dynamic `duration_sec` measurements published via MQTT when optical coverage or foam level surpasses threshold.
2. **Safety Clamping Guards**:
   - **Min Pulse Ceiling**: Clamps requested doses to at least `1.0s` (configurable) to prevent motor stall.
   - **Max Pulse Floor**: Clamps requested doses to at most `5.0s` (configurable) to prevent vessel over-dosing.
3. **Re-Trigger Cooldown**: Enforces an adjustable dead-time (`60.0s` default) between dose pulses, allowing antifoam dispersion throughout the vessel broth and foam collapse before re-evaluating.
4. **Configurable Watchdog Baseline Backstop (Fallback)**:
   - Toggleable directly in the UI.
   - Operates in **Watchdog mode**: guarantees that if no camera triggers fire for `backstop_interval_min` (e.g. 15 min), a baseline `5.0s` pulse is executed.
   - Any camera dose resets the watchdog timer, avoiding duplicate dosing.
   - Allows operator to leave the backstop active as a safety net during initial evaluation, then toggle it off when fully confident in vision-based dosing.
5. **Camera Offline Health Watchdog**: Monitors MQTT timestamp freshness; flags warnings if camera stream or messages stall for > 5 minutes.
6. **UI Controls & Persistent Counters**:
   - **Manual Test Dose button**: Doses configurable duration (default 5.0s) on demand.
   - **Reset Totals button**: Resets cumulative metrics.
   - Tracks total dosed runtime, camera dose counts, backstop dose counts, and last dose timestamp/reason.

---

## ⚙️ Configuration in Mycodo

1. **Measurement Settings**:
   - **reCamera Dose Measurement**: Select the MQTT Input measurement representing `duration_sec` (e.g. `MQTT JSON` -> `duration`).
   - **Max Trigger Age**: Default `30s`. Discards stale measurements across reboots.
2. **Output Settings**:
   - **Antifoam Pump Channel**: Select the output channel configured for the pump (e.g. `Dosing Pump` on GPIO 3).
3. **Safety Settings**:
   - **Min Pulse**: `1.0s`
   - **Max Pulse**: `5.0s`
   - **Cooldown**: `60.0s`
4. **Backstop Settings**:
   - **Enable Watchdog**: `True` (Toggle OFF for 100% camera-only dosing)
   - **Backstop Interval**: `15.0 min`
   - **Backstop Duration**: `5.0s`
