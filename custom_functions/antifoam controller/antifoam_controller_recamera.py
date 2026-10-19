# coding=utf-8
#
# antifoam_controller_recamera.py - Dynamic Antifoam Dosing Controller via reCamera Vision
#
# Part of Mycodo-custom repository for bioreactor automation.
# Subscribes to reCamera MQTT duration_sec measurements, applies safety clamping,
# enforces re-trigger cooldown intervals, and provides a toggleable watchdog backstop timer.
#
import datetime
import threading
import time

from flask_babel import lazy_gettext

from mycodo.databases.models import CustomController
from mycodo.functions.base_function import AbstractFunction
from mycodo.mycodo_client import DaemonControl
from mycodo.utils.constraints_pass import (
    constraints_pass_positive_value,
    constraints_pass_positive_or_zero_value
)
from mycodo.utils.database import db_retrieve_table_daemon

FUNCTION_INFORMATION = {
    'function_name_unique': 'antifoam_controller_recamera',
    'function_name': 'Antifoam Controller (reCamera Optical Sentinel)',
    'function_name_short': 'Antifoam reCamera',

    'message': (
        'Intelligent dynamic antifoam dosing controller driven by reCamera optical foam detection. '
        'Subscribes to MQTT duration_sec measurements, applies safety clamping (min/max pulse duration), '
        'enforces re-trigger cooldown intervals, and features a configurable watchdog backstop timer '
        'to guarantee baseline dosing (e.g. 5s per 15m) when the camera is offline or while evaluating.'
    ),

    'options_enabled': [
        'custom_options'
    ],
    'options_disabled': [
        'measurements_select',
        'measurements_configure'
    ],

    'custom_commands': [
        {
            'id': 'cmd_test_dose',
            'type': 'button',
            'wait_for_return': True,
            'name': 'Manual Test Dose'
        },
        {
            'id': 'cmd_reset_totals',
            'type': 'button',
            'wait_for_return': True,
            'name': 'Reset Totals & Counters'
        }
    ],

    'custom_options': [
        # Loop Timing
        {
            'id': 'period',
            'type': 'float',
            'default_value': 1.0,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': lazy_gettext('Control Loop Period (seconds)'),
            'phrase': 'Interval between checking for fresh MQTT trigger measurements and evaluating backstop timer'
        },
        {
            'id': 'start_offset',
            'type': 'integer',
            'default_value': 5,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': lazy_gettext('Start Offset (seconds)'),
            'phrase': 'Wait time before starting the controller loop on startup'
        },
        {
            'type': 'new_line'
        },

        # Input Configuration
        {
            'type': 'message',
            'default_value': '<strong>Input Configuration (reCamera MQTT)</strong>'
        },
        {
            'id': 'measurement_duration',
            'type': 'select_measurement',
            'default_value': '',
            'required': True,
            'options_select': [
                'Input',
                'Function'
            ],
            'name': 'reCamera Dose Measurement (duration_sec)',
            'phrase': 'Select the duration_sec measurement from the MQTT JSON input'
        },
        {
            'id': 'max_trigger_age_sec',
            'type': 'integer',
            'default_value': 30,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': 'Max Trigger Age (seconds)',
            'phrase': 'Discard MQTT trigger measurements older than this threshold'
        },
        {
            'id': 'camera_timeout_min',
            'type': 'float',
            'default_value': 5.0,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': 'Camera Offline Warning (minutes)',
            'phrase': 'Log a warning when no fresh MQTT data has been received within this time window'
        },
        {
            'type': 'new_line'
        },

        # Actuator Output Configuration
        {
            'type': 'message',
            'default_value': '<strong>Actuator Output (Antifoam Pump)</strong>'
        },
        {
            'id': 'output_pump',
            'type': 'select_channel',
            'default_value': '',
            'required': True,
            'options_select': [
                'Output_Channels'
            ],
            'name': 'Antifoam Pump Output Channel',
            'phrase': 'Select the output channel connected to the antifoam pump (e.g. GPIO 3)'
        },
        {
            'type': 'new_line'
        },

        # Safety Limits & Cooldown
        {
            'type': 'message',
            'default_value': '<strong>Safety Limits & Cooldown Guards</strong>'
        },
        {
            'id': 'min_pulse_sec',
            'type': 'float',
            'default_value': 1.0,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': 'Min Pulse Duration Clamp (seconds)',
            'phrase': 'Lower bound clamp for any camera-requested dose pulse'
        },
        {
            'id': 'max_pulse_sec',
            'type': 'float',
            'default_value': 5.0,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': 'Max Pulse Duration Clamp (seconds)',
            'phrase': 'Upper bound safety ceiling for any camera-requested dose pulse'
        },
        {
            'id': 'cooldown_sec',
            'type': 'float',
            'default_value': 60.0,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': 'Re-trigger Cooldown (seconds)',
            'phrase': 'Minimum dead-time required between doses to allow chemical dispersion and optical clearing'
        },
        {
            'id': 'manual_dose_sec',
            'type': 'float',
            'default_value': 5.0,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': 'Manual Test Dose Duration (seconds)',
            'phrase': 'Duration of pulse executed when the Manual Test Dose button is pressed'
        },
        {
            'type': 'new_line'
        },

        # Watchdog Baseline Backstop
        {
            'type': 'message',
            'default_value': '<strong>Watchdog Baseline Backstop (Fallback)</strong>'
        },
        {
            'id': 'backstop_enabled',
            'type': 'bool',
            'default_value': True,
            'name': 'Enable Watchdog Backstop Timer',
            'phrase': 'Guarantees periodic baseline dosing if no camera triggers fire. Toggle OFF when confident in camera.'
        },
        {
            'id': 'backstop_interval_min',
            'type': 'float',
            'default_value': 15.0,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': 'Backstop Max Interval (minutes)',
            'phrase': 'Maximum elapsed time without any dose before a baseline watchdog pulse is triggered'
        },
        {
            'id': 'backstop_duration_sec',
            'type': 'float',
            'default_value': 5.0,
            'required': True,
            'constraints_pass': constraints_pass_positive_value,
            'name': 'Backstop Pulse Duration (seconds)',
            'phrase': 'Pulse duration for the periodic watchdog baseline dose'
        },
        {
            'type': 'new_line'
        },

        # Telemetry & Runtime Totals
        {
            'type': 'message',
            'default_value': '<strong>Runtime Statistics & Totals (Persistent)</strong>'
        },
        {
            'id': 'total_dosed_sec',
            'type': 'float',
            'default_value': 0.0,
            'name': 'Total Antifoam Dosed (seconds)',
            'phrase': 'Cumulative run time of the antifoam pump across all triggers'
        },
        {
            'id': 'count_camera_doses',
            'type': 'integer',
            'default_value': 0,
            'name': 'Camera Dose Count',
            'phrase': 'Total number of doses triggered by reCamera optical detection'
        },
        {
            'id': 'count_backstop_doses',
            'type': 'integer',
            'default_value': 0,
            'name': 'Backstop Dose Count',
            'phrase': 'Total number of doses triggered by the watchdog backstop timer'
        },
        {
            'id': 'count_manual_doses',
            'type': 'integer',
            'default_value': 0,
            'name': 'Manual Dose Count',
            'phrase': 'Total number of doses triggered manually from the UI button'
        },
        {
            'id': 'last_dose_timestamp',
            'type': 'text',
            'default_value': 'None',
            'name': 'Last Dose Timestamp',
            'phrase': 'Date and time when the most recent dose occurred'
        },
        {
            'id': 'last_dose_reason',
            'type': 'text',
            'default_value': 'None',
            'name': 'Last Dose Reason',
            'phrase': 'Trigger source and duration of the most recent dose'
        }
    ]
}


class CustomModule(AbstractFunction):
    """
    Antifoam Controller (reCamera Optical Sentinel)
    Monitors MQTT duration_sec measurements, applies pulse clamping and cooldown,
    and runs a watchdog backstop timer.
    """
    def __init__(self, function, testing=False):
        super().__init__(function, testing=testing, name=__name__)

        self.control = DaemonControl()
        self.timer_loop = time.time()

        # Timing
        self.period = 1.0
        self.start_offset = 5

        # Inputs
        self.measurement_duration_device_id = None
        self.measurement_duration_measurement_id = None
        self.max_trigger_age_sec = 30
        self.camera_timeout_min = 5.0

        # Outputs
        self.output_pump_device_id = None
        self.output_pump_channel_id = None
        self.output_pump_channel = None

        # Safety limits & Cooldown
        self.min_pulse_sec = 1.0
        self.max_pulse_sec = 5.0
        self.cooldown_sec = 60.0
        self.manual_dose_sec = 5.0

        # Watchdog Backstop
        self.backstop_enabled = True
        self.backstop_interval_min = 15.0
        self.backstop_duration_sec = 5.0

        # Runtime Tracking
        self.total_dosed_sec = 0.0
        self.count_camera_doses = 0
        self.count_backstop_doses = 0
        self.count_manual_doses = 0
        self.last_dose_timestamp = 'None'
        self.last_dose_reason = 'None'

        # Internal operational states
        self.last_dose_time = time.time()
        self.last_handled_ts = 0.0
        self.camera_offline_logged = False

        # Set custom options from Mycodo database
        custom_function = db_retrieve_table_daemon(
            CustomController, unique_id=self.unique_id)
        self.setup_custom_options(
            FUNCTION_INFORMATION['custom_options'], custom_function)

        if not testing:
            self.try_initialize()

    def initialize(self):
        """Initialize the controller runtime state and channels"""
        self.timer_loop = time.time() + self.start_offset

        if self.output_pump_channel_id:
            self.output_pump_channel = self.get_output_channel_from_channel_id(
                self.output_pump_channel_id)

        # Restore persistent runtime states from DB
        try:
            self.total_dosed_sec = float(self.get_custom_option("total_dosed_sec") or 0.0)
            self.count_camera_doses = int(self.get_custom_option("count_camera_doses") or 0)
            self.count_backstop_doses = int(self.get_custom_option("count_backstop_doses") or 0)
            self.count_manual_doses = int(self.get_custom_option("count_manual_doses") or 0)
            self.last_dose_timestamp = str(self.get_custom_option("last_dose_timestamp") or "None")
            self.last_dose_reason = str(self.get_custom_option("last_dose_reason") or "None")
        except Exception as e:
            self.logger.warning(f"Could not load previous totals: {e}")

        # Seed last handled timestamp from current latest measurement to prevent re-firing old messages
        if self.measurement_duration_device_id and self.measurement_duration_measurement_id:
            last_meas = self.get_last_measurement(
                self.measurement_duration_device_id,
                self.measurement_duration_measurement_id)
            if last_meas and last_meas[0] is not None:
                self.last_handled_ts = float(last_meas[0])
            else:
                self.last_handled_ts = time.time()
        else:
            self.last_handled_ts = time.time()

        self.last_dose_time = time.time()
        self.camera_offline_logged = False

        self.logger.info(
            f"Antifoam Controller (reCamera) initialized. "
            f"Output Channel: {self.output_pump_channel_id} (ch {self.output_pump_channel}), "
            f"Clamping: [{self.min_pulse_sec:.1f}s - {self.max_pulse_sec:.1f}s], "
            f"Cooldown: {self.cooldown_sec:.1f}s, "
            f"Backstop: {'ENABLED' if self.backstop_enabled else 'DISABLED'} "
            f"({self.backstop_duration_sec:.1f}s every {self.backstop_interval_min:.1f}m)"
        )

    def loop(self):
        """Main control loop executed periodically"""
        if self.timer_loop > time.time():
            return

        while self.timer_loop < time.time():
            self.timer_loop += self.period

        now = time.time()

        if self.output_pump_device_id is None or self.output_pump_channel is None:
            self.logger.error("Antifoam Controller: Output pump channel is not configured.")
            return

        # -------------------------------------------------------------
        # 1. Inspect reCamera MQTT duration measurement
        # -------------------------------------------------------------
        if self.measurement_duration_device_id and self.measurement_duration_measurement_id:
            last_meas = self.get_last_measurement(
                self.measurement_duration_device_id,
                self.measurement_duration_measurement_id)

            if last_meas and last_meas[0] is not None and last_meas[1] is not None:
                meas_ts = float(last_meas[0])
                raw_duration = float(last_meas[1])

                # Check camera freshness / connectivity status
                if (now - meas_ts) > (self.camera_timeout_min * 60.0):
                    if not self.camera_offline_logged:
                        self.logger.warning(
                            f"reCamera MQTT data stale: no updates for > {self.camera_timeout_min:.1f} min. "
                            f"Backstop watchdog active={'YES' if self.backstop_enabled else 'NO'}."
                        )
                        self.camera_offline_logged = True
                else:
                    if self.camera_offline_logged:
                        self.logger.info("reCamera MQTT data resumed and online.")
                        self.camera_offline_logged = False

                # Check for new trigger event
                if meas_ts > self.last_handled_ts:
                    self.last_handled_ts = meas_ts

                    if raw_duration > 0.0:
                        trigger_age = now - meas_ts
                        if trigger_age > self.max_trigger_age_sec:
                            self.logger.warning(
                                f"Discarding stale camera dose trigger (age {trigger_age:.1f}s > max {self.max_trigger_age_sec}s)"
                            )
                        else:
                            # Verify re-trigger cooldown
                            time_since_dose = now - self.last_dose_time
                            if time_since_dose < self.cooldown_sec:
                                cooldown_rem = self.cooldown_sec - time_since_dose
                                self.logger.warning(
                                    f"Camera dose trigger ({raw_duration:.1f}s) suppressed: "
                                    f"cooldown active ({cooldown_rem:.1f}s remaining)"
                                )
                            else:
                                # Apply safety pulse clamping
                                clamped_duration = max(self.min_pulse_sec, min(raw_duration, self.max_pulse_sec))
                                self.logger.info(
                                    f"reCamera foam detected: requested {raw_duration:.1f}s -> clamped to {clamped_duration:.1f}s"
                                )
                                self.execute_dose(
                                    clamped_duration,
                                    reason=f"reCamera ({clamped_duration:.1f}s)",
                                    trigger_type="camera"
                                )
            else:
                if not self.camera_offline_logged:
                    self.logger.warning("No MQTT duration measurement available from reCamera.")
                    self.camera_offline_logged = True

        # -------------------------------------------------------------
        # 2. Evaluate Watchdog Baseline Backstop Timer
        # -------------------------------------------------------------
        if self.backstop_enabled:
            backstop_interval_sec = self.backstop_interval_min * 60.0
            time_since_last_dose = now - self.last_dose_time

            if time_since_last_dose >= backstop_interval_sec:
                if (now - self.last_dose_time) >= self.cooldown_sec:
                    self.logger.info(
                        f"Watchdog backstop threshold reached ({time_since_last_dose / 60.0:.1f}m without dose >= {self.backstop_interval_min:.1f}m). "
                        f"Firing baseline dose of {self.backstop_duration_sec:.1f}s."
                    )
                    self.execute_dose(
                        self.backstop_duration_sec,
                        reason=f"Watchdog Backstop ({self.backstop_duration_sec:.1f}s)",
                        trigger_type="backstop"
                    )

    def execute_dose(self, duration_sec, reason="Dose", trigger_type="camera"):
        """Execute non-blocking pump dose pulse and update persistent telemetry"""
        if not self.output_pump_device_id or self.output_pump_channel is None or duration_sec <= 0:
            self.logger.error("Cannot execute dose: output channel unconfigured or duration <= 0")
            return

        # Trigger hardware pulse non-blockingly
        threading.Thread(
            target=self.control.output_on_off,
            args=(self.output_pump_device_id, "on",),
            kwargs={'output_type': 'sec', 'amount': duration_sec, 'output_channel': self.output_pump_channel},
            daemon=True
        ).start()

        now = time.time()
        self.last_dose_time = now
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Update totals & counters
        self.total_dosed_sec += duration_sec
        self.set_custom_option("total_dosed_sec", round(self.total_dosed_sec, 2))

        if trigger_type == "camera":
            self.count_camera_doses += 1
            self.set_custom_option("count_camera_doses", self.count_camera_doses)
        elif trigger_type == "backstop":
            self.count_backstop_doses += 1
            self.set_custom_option("count_backstop_doses", self.count_backstop_doses)
        elif trigger_type == "manual":
            self.count_manual_doses += 1
            self.set_custom_option("count_manual_doses", self.count_manual_doses)

        self.last_dose_timestamp = now_str
        self.last_dose_reason = reason
        self.set_custom_option("last_dose_timestamp", self.last_dose_timestamp)
        self.set_custom_option("last_dose_reason", self.last_dose_reason)

        self.logger.info(
            f"Dose executed: {duration_sec:.1f}s | Reason: {reason} | "
            f"Total: {self.total_dosed_sec:.1f}s (Cam: {self.count_camera_doses}, "
            f"Backstop: {self.count_backstop_doses}, Man: {self.count_manual_doses})"
        )

    def stop_function(self):
        """Called when function is deactivated or stopped"""
        self.logger.info("Antifoam Controller (reCamera) stopped.")

    # -----------------------------------------------------------------
    # UI Custom Commands
    # -----------------------------------------------------------------
    def cmd_test_dose(self, args_dict):
        """UI Button: Execute a manual test dose"""
        self.logger.info(f"Manual test dose initiated from UI ({self.manual_dose_sec:.1f}s)")
        now = time.time()
        if (now - self.last_dose_time) < self.cooldown_sec:
            rem = self.cooldown_sec - (now - self.last_dose_time)
            self.logger.warning(f"Manual dose fired during cooldown ({rem:.1f}s remaining)")

        self.execute_dose(
            self.manual_dose_sec,
            reason=f"Manual Test ({self.manual_dose_sec:.1f}s)",
            trigger_type="manual"
        )

    def cmd_reset_totals(self, args_dict):
        """UI Button: Reset all persistent counters and totals to zero"""
        self.total_dosed_sec = 0.0
        self.count_camera_doses = 0
        self.count_backstop_doses = 0
        self.count_manual_doses = 0
        self.last_dose_timestamp = "None"
        self.last_dose_reason = "Totals Reset"

        self.set_custom_option("total_dosed_sec", 0.0)
        self.set_custom_option("count_camera_doses", 0)
        self.set_custom_option("count_backstop_doses", 0)
        self.set_custom_option("count_manual_doses", 0)
        self.set_custom_option("last_dose_timestamp", self.last_dose_timestamp)
        self.set_custom_option("last_dose_reason", self.last_dose_reason)
        self.logger.info("Antifoam controller totals and counters reset to zero.")
