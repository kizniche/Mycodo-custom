# Changelog - Antifoam Controller (reCamera Optical Sentinel)

## [1.0.0] - 2026-10-20
### Added
- Initial release of `antifoam_controller_recamera.py`.
- Dynamic optical trigger ingestion from reCamera MQTT `duration_sec` measurement.
- Safety clamping between min pulse (1.0s) and max pulse (5.0s).
- Re-trigger cooldown deadband (default 60s) to allow antifoam diffusion.
- Configurable toggleable watchdog backstop timer (default 5.0s every 15m) with reset-on-camera-dose logic.
- Camera offline warning when MQTT timestamps age beyond threshold.
- Manual test dose button and counter reset custom commands.
- Persistent database tracking for cumulative dose runtime and dose category counters.
