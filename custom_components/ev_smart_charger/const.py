"""Constants for the EV Smart Charger integration."""

# ========== INTEGRATION METADATA ==========
DOMAIN = "ev_smart_charger"
VERSION = "2.19.0"
DEFAULT_NAME = "EV Smart Charger"
FRONTEND_URL_BASE = "/api/ev_smart_charger/frontend"
FRONTEND_CARD_FILENAME = "ev-smart-charger-dashboard.js"

# ========== AUTO-GENERATED DASHBOARD (v1.9.0+) ==========
# When CONF_CREATE_DASHBOARD is True the integration auto-creates a Lovelace
# storage-mode dashboard preloaded with the EV Smart Charger card and the
# user-mapped energy sensors. Zero YAML, ready-to-go after setup.
DASHBOARD_URL_PATH = "ev-smart-charger"
DASHBOARD_TITLE = DEFAULT_NAME
DASHBOARD_ICON = "mdi:ev-station"
DASHBOARD_RESOURCE_KEY = f"{DOMAIN}_auto_dashboard"

# ========== PLATFORMS ==========
PLATFORMS = ["switch", "number", "select", "sensor", "time", "button"]

# ========== AUTOMATION PRIORITIES ==========
PRIORITY_OVERRIDE = 1  # Forza Ricarica (kill switch)
PRIORITY_BOOST_CHARGE = 2  # Boost Charge override
PRIORITY_SMART_BLOCKER = 3  # Smart Charger Blocker
PRIORITY_NIGHT_CHARGE = 4  # Night Smart Charge
PRIORITY_BALANCER = 5  # Priority Balancer
PRIORITY_SOLAR_SURPLUS = 6  # Solar Surplus

# ========== PRIORITY BALANCER STATES ==========
PRIORITY_EV = "EV"  # EV charging priority
PRIORITY_HOME = "Home"  # Home battery charging priority
PRIORITY_EV_FREE = "EV_Free"  # Both targets met, opportunistic EV charging

# ========== CHARGER STATUS VALUES ==========
CHARGER_STATUS_CHARGING = "charger_charging"
CHARGER_STATUS_FREE = "charger_free"
CHARGER_STATUS_END = "charger_end"
CHARGER_STATUS_WAIT = "charger_wait"

# ========== NIGHT SMART CHARGE MODES ==========
NIGHT_CHARGE_MODE_BATTERY = "battery"  # Charging from home battery
NIGHT_CHARGE_MODE_GRID = "grid"  # Charging from grid
NIGHT_CHARGE_MODE_IDLE = "idle"  # Not active

# ========== CHARGING PROFILES ==========
PROFILE_MANUAL = "manual"
PROFILE_SOLAR_SURPLUS = "solar_surplus"
PROFILE_CHARGE_TARGET = "charge_target"  # Not implemented
PROFILE_CHEAPEST = "cheapest"  # Not implemented

CHARGING_PROFILES = [
    PROFILE_MANUAL,
    PROFILE_SOLAR_SURPLUS,
]

LEGACY_CHARGING_PROFILES = [
    PROFILE_CHARGE_TARGET,
    PROFILE_CHEAPEST,
]

# ========== CHARGER AMPERAGE LEVELS ==========
CHARGER_AMP_LEVELS = [6, 8, 10, 13, 16, 20, 24, 32]  # Tuya-style discrete levels
# Generic (non-Tuya) wallboxes accept any integer amperage → 1 A steps (v2.0.0)
GENERIC_AMP_LEVELS = list(range(6, 33))  # [6, 7, 8, ..., 32]
VOLTAGE_EU = 230  # European standard voltage (per phase)

# ========== CHARGING-STATE SSOT (v2.2.0) ==========
# Drawing-now threshold on the TOTAL measured charging power (single absolute
# value on the summed watts — NOT scaled by phase count). The minimum real
# charging session is ~1380 W single-phase / ~4140 W three-phase total, both far
# above this floor; the floor only rejects EVSE standby / CT noise (5-40 W).
# "Is a session intended / plugged in" is answered by status/command, never the
# floor. Tunable in beta against real wallbox standby observations.
CHARGING_POWER_DRAWING_FLOOR_W = 200
# Command-wins grace window. Measured charging power lags the commanded state
# (ramp-up at start, decay at stop, and the Tuya stop→set→start decrease), so a
# naive ``power > floor`` would oscillate against the rate-limited command loop.
# Within this many seconds of a start/stop command, the command wins.
CHARGING_POWER_GRACE_SECONDS = 15
# v2.18.1 (issue #77): longer low-draw debounce while the status reads
# 'charger_wait'. That status is also transitional (the stop -> set -> start
# amperage decrease), so it gets more time — but it never exempts a session.
CHARGING_POWER_WAIT_GRACE_SECONDS = 30
# v2.14.0 (issue #65): a button-controlled charger has no on/off state to read
# back. For this long after a press the commanded state is trusted; afterwards
# the measured charging state (power sensor, else status sensor) wins.
CHARGER_BUTTON_STATE_SETTLE_SECONDS = 60
# Night-charge GRID mode: suppress the measured-power blind-spot stop for this
# long after the session starts. An EV can take tens of seconds to begin drawing
# after the wallbox reports 'charging' (cold battery, scheduled charging,
# preconditioning, contactor delay); without this window the 15 s low-draw
# debounce would false-terminate a legitimate session ~30 s in.
NIGHT_GRID_DRAW_START_GRACE_SECONDS = 90
# v2.15.0 (issues #66 / #68): after a sustained grid loss the charger is
# stopped but the session stays armed ("waiting for grid"). Charging resumes
# only once grid_available has read ON continuously for this long, so a
# flapping grid never produces a start/stop storm.
GRID_RESTORE_STABLE_SECONDS = 180
# v2.15.0 (issue #67): Solar Surplus keeps ownership of a RUNNING charger when
# the status sensor briefly reports "disconnected" (charger_end/free/wait
# flicker). Control is released only once the disconnected status has held for
# this long — a glitch no longer leaves the charger running with no owner.
SOLAR_DISCONNECT_RELEASE_SECONDS = 90

# ========== PHASE MODE & CHARGER MODEL (v2.0.0, opt-in) ==========
# Phase mode: single-phase (default, unchanged behaviour) or three-phase.
# In three-phase, production/consumption/grid are THREE sensors each (summed)
# and the watt→amp conversion uses 3 × VOLTAGE_EU = 690 V, so per-phase amperage
# thresholds and amp levels stay valid downstream.
PHASE_MODE_SINGLE = "single"
PHASE_MODE_THREE = "three"
DEFAULT_PHASE_MODE = PHASE_MODE_SINGLE

# Charger model: tuya (discrete CHARGER_AMP_LEVELS, safe stop/set/start on decrease,
# default = current behaviour) or generic (1 A steps, live amperage decrease without
# stopping the charger).
CHARGER_MODEL_TUYA = "tuya"
CHARGER_MODEL_GENERIC = "generic"
DEFAULT_CHARGER_MODEL = CHARGER_MODEL_TUYA

# ========== CONFIGURATION FLOW KEYS ==========
CONF_EV_CHARGER_SWITCH = "ev_charger_switch"
CONF_EV_CHARGER_CURRENT = "ev_charger_current"
# v2.14.0 (issue #65): some wallbox integrations (e.g. Growatt THOR) expose
# start/stop as two `button` entities instead of an on/off switch. The switch is
# then optional: either a switch OR both buttons must be mapped.
CONF_EV_CHARGER_START_BUTTON = "ev_charger_start_button"
CONF_EV_CHARGER_STOP_BUTTON = "ev_charger_stop_button"
CONF_EV_CHARGER_STATUS = "ev_charger_status"
# v2.13.0 (issue #58): SOC fields accept a plain helper as well as a sensor.
# Many EVs expose no SOC at all; those users track it manually and had to wrap an
# `input_number` in a template sensor purely to satisfy a sensor-only selector.
# All readers go through state_helper, which is domain-agnostic.
SOC_INPUT_DOMAINS = ["sensor", "number", "input_number"]
CONF_SOC_CAR = "soc_car"
CONF_SOC_HOME = "soc_home"
CONF_FV_PRODUCTION = "fv_production"
CONF_HOME_CONSUMPTION = "home_consumption"
CONF_GRID_IMPORT = "grid_import"
CONF_PV_FORECAST = "pv_forecast"
# v2.6.0 (issue #36): optional binary_sensor reporting grid availability
# (on = grid present, off = grid lost). On hybrid "Battery First"/UPS inverters
# a grid outage is invisible to the integration (all power sensors keep
# reporting), so Night Smart Charge grid mode would keep draining the home
# battery. When mapped and OFF (sustained), the night session stops. Unmapped =
# byte-for-byte legacy behaviour.
CONF_GRID_AVAILABLE = "grid_available"

# Phase mode + per-phase sensors (v2.0.0). The existing keys above act as L1
# (so single-phase installs are byte-for-byte unchanged); L2/L3 are only mapped
# and read when CONF_PHASE_MODE == PHASE_MODE_THREE. NOTE: only power quantities
# are per-phase — soc_car / soc_home stay single (they are battery percentages).
CONF_PHASE_MODE = "phase_mode"
CONF_CHARGER_MODEL = "charger_model"
CONF_FV_PRODUCTION_L2 = "fv_production_l2"
CONF_FV_PRODUCTION_L3 = "fv_production_l3"
CONF_HOME_CONSUMPTION_L2 = "home_consumption_l2"
CONF_HOME_CONSUMPTION_L3 = "home_consumption_l3"
CONF_GRID_IMPORT_L2 = "grid_import_l2"
CONF_GRID_IMPORT_L3 = "grid_import_l3"

# v2.2.0 — Measured EV charging power (W) sensor(s). The SSOT for "is the car
# drawing current right now" (drawing_now). Unlike production/consumption/grid,
# L1 is a NEW key (no pre-v2.2 single-phase equivalent). Single-phase = 1 sensor;
# three-phase = 3 sensors summed. Optional: when unmapped, the charging-state
# answer falls back to the textual CONF_EV_CHARGER_STATUS sensor → existing
# installs are byte-for-byte unchanged. Unsigned positive watts (no sign toggle;
# reversed-sign sensors read a flat 0 W after the clamp in read_charging_power).
CONF_CHARGING_POWER = "charging_power"
CONF_CHARGING_POWER_L2 = "charging_power_l2"
CONF_CHARGING_POWER_L3 = "charging_power_l3"
# v1.11.14: distinct from CONF_PV_FORECAST. Optional sensor that reports
# the *next-day* solar production forecast in kWh. Consumed only by the
# auto-dashboard "Forecast Domani" chip — Night Smart Charge stays wired
# to CONF_PV_FORECAST so existing installs keep their current behaviour.
CONF_PV_FORECAST_TOMORROW = "pv_forecast_tomorrow"

# Hybrid Inverter Mode (v2.1.0 — issue #29). Optional signed battery-power (W)
# sensor used to detect battery-discharge masking. Convention: negative =
# discharging, positive = charging (normalised in ChargingModel.read_battery_discharge).
# Single sensor (never per-phase, like SOC). CONF_HYBRID_INVERTER_MODE is a config
# key that seeds the evsc_hybrid_inverter_mode switch's first-run state (NOT a new entity).
CONF_BATTERY_POWER = "battery_power"
CONF_HYBRID_INVERTER_MODE = "hybrid_inverter_mode"
DEFAULT_HYBRID_INVERTER_MODE = False

# Mobile Notifications
CONF_NOTIFY_SERVICES = "notify_services"
CONF_CAR_OWNER = "car_owner"  # Person entity for car owner (v1.3.19+)

# Energy Forecast Configuration (v1.4.8+)
CONF_BATTERY_CAPACITY = "battery_capacity"
CONF_ENERGY_FORECAST_TARGET = "energy_forecast_target"

# Auto-generated Dashboard (v1.9.0+)
CONF_CREATE_DASHBOARD = "create_dashboard"
DEFAULT_CREATE_DASHBOARD = False
# v2.16.4: old entries used an implicit true default. Only treat the new
# one-shot flag as fresh, explicit consent to create a dashboard.
CONF_DASHBOARD_BUILD_REQUESTED = "dashboard_build_requested"

# Anonymous telemetry — strictly opt-in (v2.16.0+), default OFF
CONF_TELEMETRY_ENABLED = "telemetry_enabled"
DEFAULT_TELEMETRY_ENABLED = False

# Energy Forecast Defaults
DEFAULT_BATTERY_CAPACITY = 50.0  # kWh
MIN_BATTERY_CAPACITY = 10.0
MAX_BATTERY_CAPACITY = 200.0

# ========== HELPER ENTITY SUFFIXES ==========

# Switches
HELPER_FORZA_RICARICA_SUFFIX = "evsc_forza_ricarica"
# v2.10.0 (issue #55): manual "stop and hold" override — the mirror image of
# Forza Ricarica. When ON the charger is stopped immediately and no automation
# may turn it back on. Evaluated BEFORE Forza Ricarica in the coordinator.
HELPER_STOP_CHARGING_SUFFIX = "evsc_stop_charging"
# v2.11.0: opt-in housekeeping for Force Charge — when ON, unplugging the EV
# automatically turns `evsc_forza_ricarica` OFF, so the next plug-in starts from
# the normal automation state instead of a forgotten override.
HELPER_FORCE_CHARGE_AUTO_DISARM_SUFFIX = "evsc_force_charge_auto_disarm"
HELPER_BOOST_CHARGE_ENABLED_SUFFIX = "evsc_boost_charge_enabled"
HELPER_SMART_BLOCKER_ENABLED_SUFFIX = "evsc_smart_charger_blocker_enabled"
HELPER_USE_HOME_BATTERY_SUFFIX = "evsc_use_home_battery"
HELPER_PRIORITY_BALANCER_ENABLED_SUFFIX = "evsc_priority_balancer_enabled"
HELPER_NIGHT_CHARGE_ENABLED_SUFFIX = "evsc_night_smart_charge_enabled"
HELPER_PRESERVE_HOME_BATTERY_SUFFIX = "evsc_preserve_home_battery"

# Notification Switches
HELPER_NOTIFY_SMART_BLOCKER_SUFFIX = "evsc_notify_smart_blocker_enabled"
HELPER_NOTIFY_PRIORITY_BALANCER_SUFFIX = "evsc_notify_priority_balancer_enabled"
HELPER_NOTIFY_NIGHT_CHARGE_SUFFIX = "evsc_notify_night_charge_enabled"
HELPER_LIVE_ACTIVITIES_ENABLED_SUFFIX = "evsc_live_activities_enabled"

# ── Live Activity update policy (v2.12.0) ────────────────────────────────────
# The Companion App docs are explicit that iOS throttles (and silently drops)
# frequent Live Activity updates, and that the separate push-to-start budget is
# exhausted by repeated start/end cycles. So the tag is driven by *discrete
# state changes*, never by polling:
#   • Only mode, EV target and a 5-point EV SOC step schedule a push.
#   • Amperage, charging power and charger status are DISPLAY-ONLY: they never
#     trigger a push immediately, but a changed message is refreshed at most
#     every LIVE_ACTIVITY_MIN_DISPLAY_REFRESH_SECONDS (v2.16.3, issue #70).
#     (The Tuya safe-decrease sequence flaps charger_charging→wait→charging on
#     every amperage step, and solar surplus moves the wattage continuously —
#     letting either drive the tag produced an update per minute.)
# Live Activity default state is re-applied once on upgrade (see
# LIVE_ACTIVITIES_DEFAULT_GENERATION).
DEFAULT_LIVE_ACTIVITIES_ENABLED = True
# Bump when the default above changes and the new default must be re-applied to
# existing installs exactly once. EVSCSwitch stamps this into its restore extra
# data, so a user who then turns the switch off keeps it off forever.
LIVE_ACTIVITIES_DEFAULT_GENERATION = 1
# Floor between two SOC-driven refreshes of the open activity.
LIVE_ACTIVITY_MIN_UPDATE_SECONDS = 300
# Floor between two refreshes that only carry changed display text (wallbox
# status / power / amperage). 300 s caps this at 288 pushes/day, well inside
# the Companion App's 500/day budget (issue #70: card stuck on stale status).
LIVE_ACTIVITY_MIN_DISPLAY_REFRESH_SECONDS = 300
# Floor between two transition-driven pushes (mode / target changed).
LIVE_ACTIVITY_MIN_TRANSITION_SECONDS = 30
# EV SOC hysteresis: push only after the SOC moved this many points away from
# the value that was last pushed (not a fixed bucket, so a reading oscillating
# across a boundary cannot flap).
LIVE_ACTIVITY_SOC_STEP_PERCENT = 1
# v2.19.0: the card carries a native countdown to the EV target. The estimate
# uses the same 0.9 charging efficiency as the Night Charge feasibility check,
# and is left out when it would be meaningless (not drawing, or absurdly far).
LIVE_ACTIVITY_ETA_EFFICIENCY = 0.9
LIVE_ACTIVITY_ETA_MAX_SECONDS = 24 * 3600
# A restored "open" activity older than Apple's 8-hour limit no longer exists.
LIVE_ACTIVITY_MAX_AGE_SECONDS = 8 * 3600
LIVE_ACTIVITY_STORAGE_VERSION = 1
LIVE_ACTIVITY_STORAGE_SAVE_DELAY_SECONDS = 5
# How long charging must stay undetected before the activity is ended, when the
# only evidence is that measured power fell away. Longer than the Tuya
# stop→set→start decrease sequence and than one monitor tick.
LIVE_ACTIVITY_CLEAR_GRACE_SECONDS = 300
# v2.12.1: the grace above is calibrated for an AMBIGUOUS gap (a power dip that
# may just be an amperage step). A commanded stop is not ambiguous — the charger
# switch is OFF — but the Tuya decrease sequence also drops the switch for ~6 s,
# so this tier is short rather than immediate.
LIVE_ACTIVITY_STOP_GRACE_SECONDS = 60
# Definitive end-of-session signals (cable out, charge complete, manual stop
# hold engaged) can never be produced by an amperage step, so the activity is
# closed on the spot: leaving a "charging" card on the Lock Screen after the
# session ended is the one failure users actually see.
LIVE_ACTIVITY_DEFINITIVE_STOP_GRACE_SECONDS = 0
# After ending an activity, refuse to start a new one for this long: each start
# consumes push-to-start budget, and once that is exhausted new activities fail
# silently (no error anywhere).
LIVE_ACTIVITY_RESTART_COOLDOWN_SECONDS = 120

# Live Activity mode keys (localized at render time via localization.py).
LIVE_ACTIVITY_MODE_BOOST = "boost"
LIVE_ACTIVITY_MODE_NIGHT_BATTERY = "night_battery"
LIVE_ACTIVITY_MODE_NIGHT_GRID = "night_grid"
LIVE_ACTIVITY_MODE_SOLAR_SURPLUS = "solar_surplus"
LIVE_ACTIVITY_MODE_FORCE_CHARGE = "force_charge"
LIVE_ACTIVITY_MODE_CHARGING = "charging"

# Accent colour (icon + progress bar) per charging mode.
LIVE_ACTIVITY_COLOR_DEFAULT = "#34C759"  # green: solar surplus / normal
LIVE_ACTIVITY_MODE_COLORS = {
    LIVE_ACTIVITY_MODE_BOOST: "#FF3B30",  # red
    LIVE_ACTIVITY_MODE_NIGHT_BATTERY: "#AF52DE",  # purple
    LIVE_ACTIVITY_MODE_NIGHT_GRID: "#AF52DE",
    LIVE_ACTIVITY_MODE_FORCE_CHARGE: "#FF9500",  # orange
}

# Persistent notification IDs (fixed → updated in place, never stacked)
# v2.5.0 (issue #35): surfaced when Priority Balancer is disabled while home
# SOC targets are configured (silent battery-protection bypass).
NOTIF_ID_BALANCER_DISABLED = "evsc_priority_balancer_disabled"

# File Logging Switch (v1.3.25)
HELPER_ENABLE_FILE_LOGGING_SUFFIX = "evsc_enable_file_logging"
HELPER_TRACE_LOGGING_ENABLED_SUFFIX = "evsc_trace_logging_enabled"

# Numbers - Solar Surplus
HELPER_CHECK_INTERVAL_SUFFIX = "evsc_check_interval"
HELPER_GRID_IMPORT_THRESHOLD_SUFFIX = "evsc_grid_import_threshold"
HELPER_GRID_IMPORT_DELAY_SUFFIX = "evsc_grid_import_delay"
HELPER_SURPLUS_DROP_DELAY_SUFFIX = "evsc_surplus_drop_delay"
HELPER_HOME_BATTERY_MIN_SOC_SUFFIX = "evsc_home_battery_min_soc"
HELPER_BATTERY_SUPPORT_AMPERAGE_SUFFIX = "evsc_battery_support_amperage"
HELPER_BATTERY_SUPPORT_SUNSET_BUFFER_SUFFIX = "evsc_battery_support_sunset_buffer"
HELPER_SOLAR_MAX_AMPERAGE_SUFFIX = "evsc_solar_max_amperage"
# v2.13.0 (issue #57) — per-phase amperage ceiling applied by Solar Surplus ONLY
# while the optional `grid_available` binary_sensor reads explicitly off (the
# inverter is islanded). Default 32 (top of CHARGER_AMP_LEVELS) = cap disabled.
HELPER_OFFGRID_MAX_AMPERAGE_SUFFIX = "evsc_offgrid_max_amperage"
# v2.1.0 (issue #29) — max home-battery discharge (W) allowed to cover the EV
# charging floor (deadband buffer + Hybrid Mode masking checks). 0 = feature off.
# Battery-only helper (meaningless without a home battery).
HELPER_MAX_BATTERY_DISCHARGE_FOR_EV_SUFFIX = "evsc_max_battery_discharge_for_ev"

# v2.8.0 — consumption-spike fast response. Debounce (seconds) for the
# event-driven grid-import listener that reacts to HOME-CONSUMPTION spikes
# (washing machine, induction hob, ...) while the EV is charging on Solar
# Surplus. When PV production is stable and grid import stays above the
# grid-import threshold for this many seconds, the charger steps down in ONE
# operation to the amp level that zeroes the measured import — instead of the
# legacy one-level-per-cycle ramp (~2 min per level). 0 = disabled (legacy
# behaviour, byte-for-byte). Production drops (clouds) always keep the legacy
# conservative path.
HELPER_SPIKE_RESPONSE_DELAY_SUFFIX = "evsc_spike_response_delay"

# Numbers - Nighttime window (v2.6.0, issue #42). Customise the "nighttime"
# period that gates Solar Surplus (the "SKIPPED: Nighttime" decision). Both
# default to 0 = astronomical sunset/sunrise (legacy behaviour). Positive values
# EXTEND the night window: it starts <sunset_offset> minutes before sunset and
# ends <sunrise_offset> minutes after sunrise.
HELPER_NIGHTTIME_SUNSET_OFFSET_SUFFIX = "evsc_nighttime_sunset_offset"
HELPER_NIGHTTIME_SUNRISE_OFFSET_SUFFIX = "evsc_nighttime_sunrise_offset"

# Numbers - Night Smart Charge
HELPER_NIGHT_CHARGE_AMPERAGE_SUFFIX = "evsc_night_charge_amperage"
HELPER_MIN_SOLAR_FORECAST_THRESHOLD_SUFFIX = "evsc_min_solar_forecast_threshold"
# v2.3.0 (issue #32): PV-production handoff threshold (W). 0 = disabled (legacy
# sunrise stop). When > 0, on car_ready=OFF days Night Smart Charge continues past
# astronomical sunrise and stops only once measured PV production stays >= this
# value for NIGHT_PV_HANDOFF_SUSTAIN_SECONDS, handing off to Solar Surplus.
HELPER_NIGHT_PV_HANDOFF_THRESHOLD_SUFFIX = "evsc_night_pv_handoff_threshold"

# Numbers - Boost Charge
HELPER_BOOST_CHARGE_AMPERAGE_SUFFIX = "evsc_boost_charge_amperage"
HELPER_BOOST_TARGET_SOC_SUFFIX = "evsc_boost_target_soc"
# v2.15.0 (issue #68): Boost Charge protections, each with its own switch.
HELPER_BOOST_HOME_BATTERY_PROTECTION_SUFFIX = "evsc_boost_home_battery_protection"
HELPER_BOOST_STOP_ON_GRID_LOSS_SUFFIX = "evsc_boost_stop_on_grid_loss"
HELPER_BOOST_STALE_SOC_GUARD_SUFFIX = "evsc_boost_stale_soc_guard"
HELPER_BOOST_STALE_SOC_MINUTES_SUFFIX = "evsc_boost_stale_soc_minutes"

# Switches - Schedule Boost Charge
HELPER_BOOST_SCHEDULE_ENABLED_SUFFIX = "evsc_boost_schedule_enabled"

# Times - Schedule Boost Charge
HELPER_BOOST_SCHEDULE_START_TIME_SUFFIX = "evsc_boost_schedule_start_time"
HELPER_BOOST_SCHEDULE_END_TIME_SUFFIX = "evsc_boost_schedule_end_time"

# Numbers - Daily SOC targets (EV)
HELPER_EV_MIN_SOC_MONDAY_SUFFIX = "evsc_ev_min_soc_monday"
HELPER_EV_MIN_SOC_TUESDAY_SUFFIX = "evsc_ev_min_soc_tuesday"
HELPER_EV_MIN_SOC_WEDNESDAY_SUFFIX = "evsc_ev_min_soc_wednesday"
HELPER_EV_MIN_SOC_THURSDAY_SUFFIX = "evsc_ev_min_soc_thursday"
HELPER_EV_MIN_SOC_FRIDAY_SUFFIX = "evsc_ev_min_soc_friday"
HELPER_EV_MIN_SOC_SATURDAY_SUFFIX = "evsc_ev_min_soc_saturday"
HELPER_EV_MIN_SOC_SUNDAY_SUFFIX = "evsc_ev_min_soc_sunday"

# Numbers - Daily SOC targets (Home)
HELPER_HOME_MIN_SOC_MONDAY_SUFFIX = "evsc_home_min_soc_monday"
HELPER_HOME_MIN_SOC_TUESDAY_SUFFIX = "evsc_home_min_soc_tuesday"
HELPER_HOME_MIN_SOC_WEDNESDAY_SUFFIX = "evsc_home_min_soc_wednesday"
HELPER_HOME_MIN_SOC_THURSDAY_SUFFIX = "evsc_home_min_soc_thursday"
HELPER_HOME_MIN_SOC_FRIDAY_SUFFIX = "evsc_home_min_soc_friday"
HELPER_HOME_MIN_SOC_SATURDAY_SUFFIX = "evsc_home_min_soc_saturday"
HELPER_HOME_MIN_SOC_SUNDAY_SUFFIX = "evsc_home_min_soc_sunday"

# Switches - Car Ready Flags (daily)
HELPER_CAR_READY_MONDAY_SUFFIX = "evsc_car_ready_monday"
HELPER_CAR_READY_TUESDAY_SUFFIX = "evsc_car_ready_tuesday"
HELPER_CAR_READY_WEDNESDAY_SUFFIX = "evsc_car_ready_wednesday"
HELPER_CAR_READY_THURSDAY_SUFFIX = "evsc_car_ready_thursday"
HELPER_CAR_READY_FRIDAY_SUFFIX = "evsc_car_ready_friday"
HELPER_CAR_READY_SATURDAY_SUFFIX = "evsc_car_ready_saturday"
HELPER_CAR_READY_SUNDAY_SUFFIX = "evsc_car_ready_sunday"

# Selects
HELPER_CHARGING_PROFILE_SUFFIX = "evsc_charging_profile"

# Time
HELPER_NIGHT_CHARGE_TIME_SUFFIX = "evsc_night_charge_time"
HELPER_CAR_READY_TIME_SUFFIX = "evsc_car_ready_time"

# Sensors
HELPER_DIAGNOSTIC_SENSOR_SUFFIX = "evsc_diagnostic"
HELPER_PRIORITY_STATE_SUFFIX = "evsc_priority_daily_state"
HELPER_SOLAR_SURPLUS_DIAGNOSTIC_SUFFIX = "evsc_solar_surplus_diagnostic"
HELPER_LOG_FILE_PATH_SUFFIX = "evsc_log_file_path"  # v1.3.25
HELPER_TODAY_EV_TARGET_SUFFIX = "evsc_today_ev_target"  # v1.3.26
HELPER_TODAY_HOME_TARGET_SUFFIX = "evsc_today_home_target"  # v1.3.26
HELPER_CACHED_EV_SOC_SUFFIX = "evsc_cached_ev_soc"  # v1.4.0
HELPER_NIGHT_SESSION_STATE_SUFFIX = "evsc_night_session_state"  # v1.11.9 — runtime session state for hero banner

# Hybrid Inverter Mode (v1.8.0 — issue #20)
HELPER_HYBRID_INVERTER_MODE_SUFFIX = "evsc_hybrid_inverter_mode"
HELPER_HYBRID_BATTERY_FULL_THRESHOLD_SUFFIX = "evsc_hybrid_battery_full_threshold"
HELPER_HYBRID_PROBE_DURATION_SUFFIX = "evsc_hybrid_probe_duration"
HELPER_HYBRID_MAX_IMPORT_DURATION_SUFFIX = "evsc_hybrid_max_import_duration"
HELPER_HYBRID_MAX_FAILED_PROBES_SUFFIX = "evsc_hybrid_max_failed_probes"
HELPER_HYBRID_DIAGNOSTIC_SUFFIX = "evsc_hybrid_inverter_diagnostic"

# ========== DEFAULT VALUES - SOLAR SURPLUS ==========
DEFAULT_CHECK_INTERVAL = 1  # minutes
DEFAULT_GRID_IMPORT_THRESHOLD = 50  # watts
DEFAULT_GRID_IMPORT_DELAY = 30  # seconds
DEFAULT_SURPLUS_DROP_DELAY = 30  # seconds
# v2.8.0 — consumption-spike fast response debounce (seconds). 0 = disabled.
DEFAULT_SPIKE_RESPONSE_DELAY = 10  # seconds

# ========== CONSUMPTION-SPIKE FAST RESPONSE (v2.8.0) ==========
# A grid-import event is classified as a HOME-CONSUMPTION spike (fast path)
# only when PV production has NOT dropped materially vs the last healthy
# baseline: production >= baseline - max(ABS_W, RATIO * baseline). Otherwise
# the drop is (also) production-caused (cloud) and the legacy conservative
# grid-import protection handles it.
SPIKE_PRODUCTION_STABILITY_TOLERANCE_W = 300  # watts (absolute floor)
SPIKE_PRODUCTION_STABILITY_TOLERANCE_RATIO = 0.15  # fraction of baseline
# Minimum seconds between two fast step-down actions (aligned with the
# ChargerController rate limit so the fast path never queues behind itself).
SPIKE_MIN_ACTION_INTERVAL = 30  # seconds
# Safety margin (W) added on top of the measured import when computing the
# one-shot target level, so the landing level actually zeroes the import
# instead of leaving a residual trickle just under the threshold.
SPIKE_STEP_DOWN_MARGIN_W = 100  # watts

# ========== SURPLUS HYSTERESIS SETTINGS ==========
SURPLUS_START_THRESHOLD = 6.5  # amps - minimum surplus to START charging (with margin)
SURPLUS_STOP_THRESHOLD = 5.5   # amps - minimum surplus to CONTINUE charging
SURPLUS_INCREASE_DELAY = 60  # seconds - delay before increasing amperage (cloud protection)
SURPLUS_DEADBAND_START_DELAY = 120  # seconds - persistent dead band surplus before opportunistic start

# ========== DEFAULT VALUES - HOME BATTERY SUPPORT ==========
DEFAULT_HOME_BATTERY_MIN_SOC = 20  # percent
DEFAULT_BATTERY_SUPPORT_AMPERAGE = 16  # amps (user configurable)
DEFAULT_BATTERY_SUPPORT_SUNSET_BUFFER_MIN = 60  # minutes before sunset (block battery support when close to sunset)
DEFAULT_SOLAR_MAX_AMPERAGE = 32  # amps (user configurable, default = no cap)
DEFAULT_OFFGRID_MAX_AMPERAGE = 32  # amps (32 = off, top of CHARGER_AMP_LEVELS)
DEFAULT_MAX_BATTERY_DISCHARGE_FOR_EV = 0  # watts (0 = feature off, current behaviour)

# ========== DEFAULT VALUES - PRIORITY BALANCER ==========
DEFAULT_EV_MIN_SOC_WEEKDAY = 50  # percent (Monday-Friday)
DEFAULT_EV_MIN_SOC_WEEKEND = 80  # percent (Saturday-Sunday)
DEFAULT_HOME_MIN_SOC = 50  # percent (all days)

# ========== DEFAULT VALUES - NIGHT SMART CHARGE ==========
DEFAULT_NIGHT_CHARGE_TIME = "01:00:00"
DEFAULT_MIN_SOLAR_FORECAST_THRESHOLD = 20  # kWh
DEFAULT_NIGHT_CHARGE_AMPERAGE = 16  # amps
DEFAULT_CAR_READY_TIME = "08:00:00"  # Default deadline when car must be ready
NIGHT_CHARGE_COOLDOWN_SECONDS = 3600  # 1 hour - prevent re-evaluation after completion
# v2.3.0 (issue #32): PV-production handoff. 0 W = disabled (legacy sunrise stop).
DEFAULT_NIGHT_PV_HANDOFF_THRESHOLD = 0  # watts (recommended ~200 when enabled)
# Sustained seconds PV must stay >= threshold before handing off (internal, not a helper).
NIGHT_PV_HANDOFF_SUSTAIN_SECONDS = 300  # 5 minutes

# v2.6.0 (issue #42): nighttime window offsets (minutes). 0 = astronomical
# sunset/sunrise (legacy). Positive extends the night: starts this many minutes
# before sunset / ends this many minutes after sunrise.
DEFAULT_NIGHTTIME_SUNSET_OFFSET = 0  # minutes before sunset
DEFAULT_NIGHTTIME_SUNRISE_OFFSET = 0  # minutes after sunrise

# ========== NIGHT SMART CHARGE RETRY SETTINGS (v1.6.1) ==========
NIGHT_CHARGE_START_MAX_RETRIES = 3  # Maximum attempts to start charger
NIGHT_CHARGE_START_RETRY_DELAYS = [5, 15, 30]  # Seconds between retry attempts (backoff)

# ========== DEFAULT VALUES - BOOST CHARGE ==========
DEFAULT_BOOST_CHARGE_AMPERAGE = 16  # amps
DEFAULT_BOOST_TARGET_SOC = 80  # percent
# v2.15.0 (issue #68): only the home-battery floor is ON by default.
DEFAULT_BOOST_HOME_BATTERY_PROTECTION = True
DEFAULT_BOOST_STOP_ON_GRID_LOSS = False
DEFAULT_BOOST_STALE_SOC_GUARD = False
DEFAULT_BOOST_STALE_SOC_MINUTES = 60  # minutes without an EV SOC change
DEFAULT_BOOST_SCHEDULE_START_TIME = "07:00:00"
DEFAULT_BOOST_SCHEDULE_END_TIME = "08:00:00"

# ========== NIGHT SMART CHARGE WINDOW ACTIVATION SETTINGS (v1.4.4) ==========
ACTIVATION_GRACE_BEFORE_MINUTES = 2  # Activate 2 minutes before scheduled time (handles clock drift)
ACTIVATION_GRACE_AFTER_MINUTES = 5   # Continue accepting activation up to 5 minutes after scheduled time

# ========== DEFAULT VALUES - CAR READY FLAGS ==========
DEFAULT_CAR_READY_WEEKDAY = True  # Monday-Friday (car needed for work)
DEFAULT_CAR_READY_WEEKEND = False  # Saturday-Sunday (car not urgently needed)

# ========== SMART BLOCKER SETTINGS ==========
SMART_BLOCKER_ENFORCEMENT_TIMEOUT = 1800  # 30 minutes in seconds

# ========== MANUAL STOP (v2.10.0 — issue #55) ==========
# Re-assert interval for the manual "Stop Charging" hold. The coordinator veto
# already denies every automation turn_on, so this only catches charging that
# started outside the integration (wallbox auto-resume, manual switch flip).
MANUAL_STOP_RECHECK_INTERVAL_SECONDS = 60

# ========== RATE LIMITING ==========
SOLAR_SURPLUS_MIN_CHECK_INTERVAL = 30  # seconds between checks
SOLAR_SURPLUS_MAX_CHECKS_PER_MINUTE = 10  # warning threshold

# issue #47/#48: consecutive ticks a mapped energy sensor must read
# unknown/unavailable before the Solar Surplus diagnostic shows the hard
# "ERROR: Invalid sensor values" state. Below this, a softer "WAITING: sensor
# momentarily unavailable" is shown — so a single flap from a noisy integration
# (e.g. GivEnergy/givtcp briefly dropping sensors) does not look like a fault.
# Display-only: the tick still skips while sensors are unavailable.
SENSOR_UNAVAILABLE_ERROR_TICKS = 3

# ========== CHARGER CONTROLLER SETTINGS ==========
CHARGER_MIN_OPERATION_INTERVAL = 30  # seconds between charger operations (rate limiting)

# ========== DELAYS ==========
CHARGER_COMMAND_DELAY = 2  # seconds to wait after charger commands
CHARGER_START_SEQUENCE_DELAY = 2  # seconds between turn_on and set amperage
CHARGER_STOP_SEQUENCE_DELAY = 5  # seconds after stop before setting amperage
CHARGER_AMPERAGE_STABILIZATION_DELAY = 1  # seconds after setting amperage

# ========== TIMEOUTS ==========
SERVICE_CALL_TIMEOUT = 10  # seconds for service calls

# ========== FILE LOGGING SETTINGS (v1.4.15) ==========
# Date-based log structure: logs/<year>/<month>/<day>.log
# Example: logs/2025/12/29.log
# No rotation needed - new file each day, automatic midnight transition

# ========== EV SOC MONITOR SETTINGS (v1.4.0) ==========
EV_SOC_MONITOR_INTERVAL = 5  # seconds - polling frequency for cloud sensor reliability

# ========== HYBRID INVERTER MODE (v1.8.0 — issue #20) ==========
# User-configurable defaults
DEFAULT_HYBRID_BATTERY_FULL_THRESHOLD = 95  # percent — minimum home SOC to consider "battery full"
DEFAULT_HYBRID_PROBE_DURATION = 60  # seconds — total probing window length
DEFAULT_HYBRID_MAX_IMPORT_DURATION = 60  # seconds — max sustained grid import before backoff
DEFAULT_HYBRID_MAX_FAILED_PROBES = 5  # sliding window count before COOLDOWN_LONG

# Internal constants (not user-configurable)
HYBRID_COOLDOWN_SHORT_SECONDS = 120  # 2 min after a failed probe
HYBRID_COOLDOWN_LONG_SECONDS = 900   # 15 min after N consecutive fails (sliding window)
HYBRID_FAILURE_WINDOW_SECONDS = 1800  # 30 min sliding window for failure counting
HYBRID_HEADROOM_STABLE_SECONDS = 60  # how long grid_import must stay low before stepping up
HYBRID_EDGE_CEILING_SECONDS = 600  # v2.13.2: block re-climbing a level that forced a step-down for 10 min
HYBRID_SUNSET_BUFFER_MIN = 90  # minutes before sunset — do not probe when sun is too low
HYBRID_TRANSIENT_GRACE_SECONDS = 20  # first N seconds of PROBING: ignore grid_import (inverter ramp)
HYBRID_GRID_ENTRY_SMOOTH_SECONDS = 60  # how long grid_import must stay low BEFORE entering PROBING
HYBRID_RIDING_EDGE_SUCCESS_DURATION = 300  # 5 min sustained RIDING_EDGE → reset failure window
HYBRID_MAX_DAILY_LONG_COOLDOWNS = 3  # after 3 long cooldowns, HARD_EXIT until next sunrise
HYBRID_MAX_NEGATIVE_SURPLUS_W = -500  # entry blocked if surplus is below this (house >> PV ceiling)
HYBRID_PROBE_AMPERAGE = 6  # initial probing amperage (always the minimum charger level)

# State string constants
HYBRID_STATE_IDLE = "IDLE"
HYBRID_STATE_PROBING = "PROBING"
HYBRID_STATE_RIDING_EDGE = "RIDING_EDGE"
HYBRID_STATE_COOLDOWN_SHORT = "COOLDOWN_SHORT"
HYBRID_STATE_COOLDOWN_LONG = "COOLDOWN_LONG"
HYBRID_STATE_HARD_EXIT = "HARD_EXIT"

# ========== ENTITY REGISTRATION ==========
# Verified count (v2.3.0): 67 entities when home battery is configured.
# v1.8.0 set the baseline to 64 (added 6 Hybrid Mode entities). v1.11.9 added
# 1 sensor (evsc_night_session_state) → 65. v2.1.0 (issue #29) adds 1 battery-only
# number (evsc_max_battery_discharge_for_ev) → 66. v2.3.0 (issue #32) adds 1
# always-created number (evsc_night_pv_handoff_threshold) → 67. v2.6.0 (issue #42)
# adds 2 always-created numbers (nighttime sunset/sunrise offsets) → 69.
# v2.7.4 adds 1 always-created switch (live activities enabled) → 70.
# v2.8.0 adds 1 always-created number (spike response delay) → 71.
# v2.10.0 (issue #55) adds 1 always-created switch (evsc_stop_charging) → 72.
# v2.11.0 adds 1 always-created switch (evsc_force_charge_auto_disarm) → 73.
# COUPLING (issue #22): the disabled-helper tolerance in
# __init__._async_wait_for_helper_registration assumes this equals the number
# of entities actually created when nothing is disabled. If it drifts above
# reality (cf. v1.6.20), a single user-disabled entity turns the tolerant
# startup path back into a hard ConfigEntryNotReady. Keep this in sync.
# v2.13.0 adds 1 always-created number (evsc_offgrid_max_amperage) → 74.
# v2.15.0 (issue #68) adds 3 Boost protection switches + 1 number → 78.
# v2.16.4 adds one configuration button → 79 / 64.
TOTAL_INTEGRATION_ENTITIES = 79
# Verified count (v2.3.0): 53 entities when running in PV-only mode.
# Unchanged in v2.1.0: the discharge number is battery-only (skipped in PV-only mode).
# v2.3.0 (issue #32): evsc_night_pv_handoff_threshold is NOT battery-only → +1 → 53.
# v2.6.0 (issue #42): 2 nighttime offset numbers are NOT battery-only → +2 → 55.
# v2.7.4: live activities enabled switch is NOT battery-only → +1 → 56.
# v2.8.0: spike response delay number is NOT battery-only → +1 → 57.
# v2.10.0 (issue #55): the manual stop switch is NOT battery-only → +1 → 58.
# v2.11.0: the force-charge auto-disarm switch is NOT battery-only → +1 → 59.
# Skipped helpers (13): 2 switches (use_home_battery, preserve_home_battery),
# 3 numbers (home_battery_min_soc, battery_support_amperage, battery_support_sunset_buffer),
# 7 daily home min SOC numbers (Monday–Sunday), 1 sensor (today_home_target).
# Hybrid Mode entities are still created in PV-only mode but stay IDLE (requires soc_home).
# v2.13.0 (issue #57): the off-grid amperage cap is NOT battery-only → +1 → 60.
# v2.15.0 (issue #68): grid-loss + stale-SOC switches and the stale-SOC minutes
# number are NOT battery-only (+3); the home-battery protection switch is → 63.
TOTAL_INTEGRATION_ENTITIES_NO_BATTERY = 64


def uses_charger_buttons(config: dict) -> bool:
    """Return True when the charger is driven by start/stop buttons (issue #65).

    A mapped switch always wins, so existing installs are unchanged.
    """
    return not config.get(CONF_EV_CHARGER_SWITCH) and bool(
        config.get(CONF_EV_CHARGER_START_BUTTON)
        and config.get(CONF_EV_CHARGER_STOP_BUTTON)
    )


def has_home_battery(config: dict) -> bool:
    """Return True if the user configured a home battery SOC sensor (v1.7.0)."""
    return bool(config.get(CONF_SOC_HOME))


def is_three_phase(config: dict) -> bool:
    """Return True if the install is configured as three-phase (v2.0.0)."""
    return config.get(CONF_PHASE_MODE, DEFAULT_PHASE_MODE) == PHASE_MODE_THREE


def get_phase_count(config: dict) -> int:
    """Return the number of phases (1 single, 3 three-phase) (v2.0.0)."""
    return 3 if is_three_phase(config) else 1


def get_effective_voltage(config: dict) -> float:
    """Return the watt→amp conversion voltage (phase_count × VOLTAGE_EU).

    Single-phase → 230 V (unchanged). Three-phase → 690 V, so that
    ``surplus_watts / effective_voltage`` yields the per-phase amperage a
    balanced three-phase charger can sustain (P = 3 · V · I).
    """
    return get_phase_count(config) * VOLTAGE_EU


def get_charger_model(config: dict) -> str:
    """Return the configured charger model (v2.0.0)."""
    return config.get(CONF_CHARGER_MODEL, DEFAULT_CHARGER_MODEL)


def get_amp_levels(config: dict) -> list[int]:
    """Return the amperage level set for the configured charger model (v2.0.0).

    ``tuya`` → discrete CHARGER_AMP_LEVELS (default, unchanged).
    ``generic`` → GENERIC_AMP_LEVELS (1 A steps, 6–32 A).
    """
    if get_charger_model(config) == CHARGER_MODEL_GENERIC:
        return GENERIC_AMP_LEVELS
    return CHARGER_AMP_LEVELS

# ========== ANONYMOUS TELEMETRY ==========
# Google Apps Script Web App endpoint (insert-only, no personal data).
# Strictly opt-in since v2.16.0: nothing is sent unless the user enables the
# "Share anonymous usage statistics" toggle in the config flow (default OFF).
# The EVSC_DISABLE_TELEMETRY env var remains as an additional hard kill switch.
TELEMETRY_ENDPOINT = (
    "https://script.google.com/macros/s/"
    "AKfycbyMG7ALlmvOC1ao2WTTpuLvFgiinapPtJPFwDUGYuMdHdImhunJjQ3GjXFe-wOsXpR-"
    "/exec"
)
TELEMETRY_PING_INTERVAL_HOURS = 24
