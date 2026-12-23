"""Night Smart Charge automation for EV Smart Charger."""
from __future__ import annotations
import asyncio
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_time_interval, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import (
    LIVE_ACTIVITY_MODE_NIGHT_BATTERY,
    LIVE_ACTIVITY_MODE_NIGHT_GRID,
    CONF_CAR_OWNER,
    CONF_EV_CHARGER_STATUS,
    CONF_EV_CHARGER_START_BUTTON,
    CONF_EV_CHARGER_SWITCH,
    CONF_SOC_HOME,
    CONF_PV_FORECAST,
    CONF_GRID_IMPORT,
    CONF_NOTIFY_SERVICES,
    CONF_EV_CHARGER_CURRENT,
    CONF_BATTERY_CAPACITY,
    CONF_ENERGY_FORECAST_TARGET,
    CHARGER_STATUS_WAIT,
    CHARGING_POWER_DRAWING_FLOOR_W,
    CHARGING_POWER_GRACE_SECONDS,
    CHARGING_POWER_WAIT_GRACE_SECONDS,
    NIGHT_GRID_DRAW_START_GRACE_SECONDS,
    GRID_RESTORE_STABLE_SECONDS,
    NIGHT_CHARGE_MODE_BATTERY,
    NIGHT_CHARGE_MODE_GRID,
    NIGHT_CHARGE_MODE_IDLE,
    HELPER_NIGHT_CHARGE_ENABLED_SUFFIX,
    HELPER_PRESERVE_HOME_BATTERY_SUFFIX,
    HELPER_NIGHT_CHARGE_TIME_SUFFIX,
    HELPER_CAR_READY_TIME_SUFFIX,
    HELPER_MIN_SOLAR_FORECAST_THRESHOLD_SUFFIX,
    HELPER_NIGHT_CHARGE_AMPERAGE_SUFFIX,
    HELPER_NIGHT_PV_HANDOFF_THRESHOLD_SUFFIX,
    NIGHT_PV_HANDOFF_SUSTAIN_SECONDS,
    HELPER_HOME_BATTERY_MIN_SOC_SUFFIX,
    HELPER_GRID_IMPORT_THRESHOLD_SUFFIX,
    HELPER_GRID_IMPORT_DELAY_SUFFIX,
    HELPER_CAR_READY_MONDAY_SUFFIX,
    HELPER_CAR_READY_TUESDAY_SUFFIX,
    HELPER_CAR_READY_WEDNESDAY_SUFFIX,
    HELPER_CAR_READY_THURSDAY_SUFFIX,
    HELPER_CAR_READY_FRIDAY_SUFFIX,
    HELPER_CAR_READY_SATURDAY_SUFFIX,
    HELPER_CAR_READY_SUNDAY_SUFFIX,
    DEFAULT_BATTERY_CAPACITY,
    DEFAULT_CAR_READY_TIME,
    DEFAULT_EV_MIN_SOC_WEEKDAY,
    DEFAULT_EV_MIN_SOC_WEEKEND,
    PRIORITY_NIGHT_CHARGE,
    NIGHT_CHARGE_COOLDOWN_SECONDS,
    NIGHT_CHARGE_START_MAX_RETRIES,
    NIGHT_CHARGE_START_RETRY_DELAYS,
    ACTIVATION_GRACE_BEFORE_MINUTES,
    ACTIVATION_GRACE_AFTER_MINUTES,
    HELPER_NIGHT_SESSION_STATE_SUFFIX,
    has_home_battery,
)
from .localization import translate_runtime
from .power_model import (
    ChargingModel,
    is_charge_complete_status,
    is_disconnected_status,
)
from .runtime import EVSCRuntimeData
from .charger_controller import CurrentControlAdapter
from .utils.logging_helper import EVSCLogger
from .utils import state_helper
from .utils.mobile_notification_service import MobileNotificationService
from .utils.astral_time_service import AstralTimeService
from .utils.amperage_helper import AmperageCalculator, StabilityTracker, GridImportProtection
from .utils.time_parsing_service import TimeParsingService

STOP_REASON_DEADLINE_OR_TARGET = "deadline_or_target_reached"
_DAY_NAMES_LOWER = [
    "monday", "tuesday", "wednesday", "thursday",
    "friday", "saturday", "sunday",
]

STOP_REASON_HOME_BATTERY_MIN = "home_battery_min_reached"
STOP_REASON_EV_TARGET = "ev_target_reached"
STOP_REASON_CHARGER_NOT_CHARGING = "charger_not_charging"
STOP_REASON_GRID_FALLBACK_FAILED = "grid_fallback_failed"
STOP_REASON_GRID_IMPORT_CAR_NOT_READY = "grid_import_detected_car_not_ready"
STOP_REASON_BOOST_PREEMPTED = "boost_preempted"
# v2.6.0 (issue #36): grid outage detected via the optional grid_available
# binary_sensor. Terminal — grid mode has nothing to draw from; continuing would
# drain the home battery during the outage.
STOP_REASON_GRID_LOSS = "grid_loss"
REASON_CODE_PRESERVE_HOME_BATTERY = "preserve_home_battery"


class NightSmartCharge:
    """Manages Night Smart Charge automation with Priority Balancer integration."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        config: dict,
        priority_balancer,
        charger_controller,
        runtime_data: EVSCRuntimeData | None = None,
        coordinator=None,
        boost_charge=None,
    ) -> None:
        """
        Initialize Night Smart Charge.

        Args:
            hass: Home Assistant instance
            entry_id: Config entry ID
            config: User configuration
            priority_balancer: PriorityBalancer instance for target checks
            charger_controller: ChargerController instance for charger operations
        """
        self.hass = hass
        self.entry_id = entry_id
        self.config = config
        self.priority_balancer = priority_balancer
        self.charger_controller = charger_controller
        self._runtime_data = runtime_data
        self._coordinator = coordinator
        self._boost_charge = boost_charge
        self.logger = EVSCLogger("NIGHT SMART CHARGE")
        self._astral_service = AstralTimeService(hass)
        self._mobile_notifier = MobileNotificationService(
            hass,
            config.get(CONF_NOTIFY_SERVICES, []),
            entry_id,
            config.get(CONF_CAR_OWNER),
            runtime_data=runtime_data,
        )

        # User-configured entities
        self._charger_status = config.get(CONF_EV_CHARGER_STATUS)
        self._charger_current = config.get(CONF_EV_CHARGER_CURRENT)
        self._charger_switch = config.get(CONF_EV_CHARGER_SWITCH)  # v1.4.11: Fixed missing initialization
        self._soc_home = config.get(CONF_SOC_HOME)
        self._pv_forecast_entity = config.get(CONF_PV_FORECAST)
        self._grid_import = config.get(CONF_GRID_IMPORT)  # v1.3.23: Grid import sensor
        # v1.7.0: PV-only mode (no home battery configured)
        self._has_home_battery = has_home_battery(config)

        # v2.0.0: phase-aware grid-import reader (sums L1/L2/L3 in three-phase).
        # Single source = runtime power_model; fall back to building from config.
        _pm = runtime_data.power_model if runtime_data is not None else None
        self._power_model = (
            _pm if isinstance(_pm, ChargingModel) else ChargingModel.from_config(config)
        )

        # Helper entities (discovered in async_setup)
        self._night_charge_enabled_entity = None
        self._preserve_home_battery_entity = None
        self._night_charge_time_entity = None
        self._car_ready_time_entity = None  # v1.3.18: Car ready deadline
        self._solar_forecast_threshold_entity = None
        self._night_charge_amperage_entity = None
        self._home_battery_min_soc_entity = None
        self._grid_import_threshold_entity = None  # v1.3.23: Grid import max threshold
        self._grid_import_delay_entity = None  # v1.3.23: Grid import protection delay
        self._car_ready_entities = {}  # Dict: {0: monday_entity, ..., 6: sunday_entity}

        # Timer and state tracking
        self._timer_unsub = None
        self._charger_status_unsub = None
        self._battery_monitor_unsub = None
        self._grid_monitor_unsub = None  # Grid charge monitoring timer (v1.3.17)
        self._intent_unsub = None  # User-intent (target/car_ready) listener (v2.9.0)
        # v2.2.0: debounce clock for the power-based grid-stop. Holds the time the
        # measured charging power first fell below the floor; a terminal stop only
        # fires once it has stayed low for CHARGING_POWER_GRACE_SECONDS (so the
        # controller's stop/set/start decrease and transient dips don't false-stop).
        self._grid_drawing_low_since = None
        # v2.2.0: grid session start, for the startup ramp grace (an EV can take
        # tens of seconds to begin drawing after the wallbox says 'charging').
        self._grid_session_start = None
        # v2.18.1 (issue #77): both fields above now serve battery mode too.
        # True once the running session has drawn real power: only then does an
        # amperage decrease earn a new ramp grace (an empty wallbox never does).
        self._session_has_drawn = False
        # v2.4.0 (issue #33): debounce for the grid-mode home-battery masking
        # stop. On hybrid 'Battery First' inverters the EV charge silently drains
        # the home battery (grid_import ~ 0) instead of the grid; this tracker
        # holds the time the masking condition first held so a transient battery
        # discharge spike never false-stops a legitimate grid session.
        self._grid_battery_masking_tracker = StabilityTracker()
        # v2.6.0 (issue #36): debounce for the grid-availability stop. Requires
        # the grid_available sensor to read OFF for a sustained period (reusing
        # the grid-import delay, default 30s) before the terminal stop — so a
        # 1-tick glitch on a noisy binary sensor never kills a night session.
        self._grid_loss_tracker = StabilityTracker()
        # v2.15.0 (issue #66): a sustained grid loss no longer ends the night.
        # The charger is stopped but the session stays armed and bound to its
        # night window ("waiting for grid"); charging resumes once the grid has
        # been back for GRID_RESTORE_STABLE_SECONDS (anti-flap).
        self._waiting_for_grid = False
        self._grid_restore_tracker = StabilityTracker()
        # v2.16.3 (#69): start-time hold while the grid is absent
        self._start_grid_hold = False
        self._start_grid_tracker = StabilityTracker()
        self._night_charge_active = False
        # v1.11.9: `_active_mode` is now a property — assignments are
        # automatically published to sensor.evsc_night_session_state so the
        # bundled Lovelace card can show the blue-violet hero banner when a
        # night session is running. Bootstrap the underlying storage
        # directly to avoid triggering the publish before the sensor
        # platform has registered (runtime_data.get_entity(...) would
        # return None and the publish would no-op anyway, but storing
        # directly keeps init side-effect-free).
        self._active_mode_value = NIGHT_CHARGE_MODE_IDLE
        self._last_window_check_time = None
        self._last_completion_time = None  # Track when session completed

        # v1.3.23: Dynamic amperage management state
        self._grid_import_trigger_time = None  # When grid import first exceeded threshold
        self._recovery_tracker = StabilityTracker()  # Track stability for recovery (60s)

        # v2.3.0 (issue #32): PV-production handoff debounce. Tracks how long
        # measured PV production has stayed >= the configured threshold before
        # Night Smart Charge stops and hands off to Solar Surplus (car_ready=OFF).
        self._night_pv_handoff_threshold_entity = None
        self._pv_handoff_tracker = StabilityTracker()
        # Timestamp the current night session started (battery or grid). Used to
        # anchor the PV-handoff hard-cap to the right morning deadline so an
        # evening-started session (e.g. night_charge_time=23:00) caps tomorrow
        # at car_ready_time, not the deadline that already passed today.
        self._night_session_start = None

        # v1.4.4: Robust window check state machine
        self._session_state = "ready"  # ready|active|completed_today|cooldown
        self._activation_date = None  # Date when last activated (prevents re-activation same day)
        self._last_completion_date = None  # Date when last completed
        self._last_diagnostic_log_time = None  # For throttling diagnostic logs
        self._preserve_skip_announced = False
        # v2.17.0: one informational notification per night session when the
        # home battery is drained below its minimum for a car_ready night, and
        # one "may not be ready" warning per session.
        self._home_override_notified = False
        self._deadline_risk_notified = False

    @property
    def _automation_name(self) -> str:
        """Return the coordinator owner name for Night Smart Charge."""
        return "Night Smart Charge"

    # v1.11.9: `_active_mode` is a property whose setter mirrors every state
    # transition into sensor.evsc_night_session_state. All ~12 existing call
    # sites (start battery, start grid, complete, control loss, cleanup …)
    # keep working unchanged because they use plain attribute syntax —
    # `self._active_mode = NIGHT_CHARGE_MODE_BATTERY` now ALSO fires the
    # publish below. The setter is intentionally cheap and graceful: if the
    # sensor isn't registered yet (init time, before the platform setup) or
    # the publish task can't be scheduled (HA shutting down), it silently
    # no-ops — the bootstrap stored the initial value directly to keep init
    # side-effect-free, and `async_added_to_hass` on the sensor restores any
    # mid-session state from disk after a HA restart.
    @property
    def _active_mode(self) -> str:
        """Return the current runtime night charge mode."""
        return self._active_mode_value

    @_active_mode.setter
    def _active_mode(self, value: str) -> None:
        """Set the runtime mode and publish it to the session-state sensor."""
        old_value = getattr(self, "_active_mode_value", None)
        self._active_mode_value = value
        if old_value == value:
            return
        runtime = getattr(self, "_runtime_data", None)
        if runtime is None:
            return
        sensor_entity = runtime.get_entity(HELPER_NIGHT_SESSION_STATE_SUFFIX)
        if sensor_entity is None or not hasattr(sensor_entity, "async_publish"):
            return
        if getattr(sensor_entity, "hass", None) is None:
            return
        try:
            self.hass.async_create_task(sensor_entity.async_publish(value))
        except RuntimeError:
            # HA event loop closed (shutdown path) — drop silently.
            return

    def _has_control(self) -> bool:
        """Return True when Night Smart Charge currently owns the session."""
        if self._coordinator is None:
            return True
        return self._coordinator.is_automation_active(self._automation_name)

    async def _emit_diagnostic(
        self,
        *,
        event: str,
        result: str,
        reason_code: str,
        reason_detail: str,
        raw_values: dict | None = None,
        severity: str = "info",
        external_cause: str | None = None,
    ) -> None:
        """Publish structured night charge diagnostics when available."""
        if self._runtime_data is None or self._runtime_data.diagnostic_manager is None:
            return

        await self._runtime_data.diagnostic_manager.async_emit_event(
            component="Night Smart Charge",
            event=event,
            result=result,
            reason_code=reason_code,
            reason_detail=reason_detail,
            raw_values=raw_values,
            severity=severity,
            external_cause=external_cause,
        )

    async def _acquire_control(self, action: str, reason: str) -> bool:
        """Acquire coordinator ownership for a charger action."""
        if self._coordinator is None or self._has_control():
            return True

        allowed, denial_reason = await self._coordinator.request_charger_action(
            automation_name=self._automation_name,
            action=action,
            reason=reason,
            priority=PRIORITY_NIGHT_CHARGE,
        )
        if not allowed:
            self.logger.info(f"Coordinator denied Night Smart Charge action: {denial_reason}")
            active = self._coordinator.get_active_automation()
            snapshot = self._coordinator.get_debug_snapshot()
            if active:
                timestamp = active.get("timestamp")
                since = timestamp.strftime("%Y-%m-%d %H:%M:%S") if timestamp else "unknown"
                self.logger.info(
                    "Coordinator owner snapshot: "
                    f"name={active.get('name')}, "
                    f"priority={active.get('priority')}, "
                    f"action={active.get('action')}, "
                    f"reason={active.get('reason')}, "
                    f"since={since}"
                )
            await self._emit_diagnostic(
                event="coordinator_denied",
                result="denied",
                reason_code="coordinator_denied",
                reason_detail=denial_reason,
                raw_values={
                    "requested_action": action,
                    "requested_reason": reason,
                    "active_owner": active,
                    "coordinator_snapshot": snapshot,
                },
                severity="warning",
                external_cause="stale_owner_detected" if "health=stale" in denial_reason else None,
            )
            return False
        return True

    async def _ensure_control(self, reason: str) -> bool:
        """Ensure Night Smart Charge still owns the active session."""
        if self._coordinator is None:
            return True
        if self._has_control():
            return True
        await self._handle_control_loss(f"Ownership lost: {reason}")
        return False

    def _release_control(self, reason: str) -> None:
        """Release coordinator ownership when Night Smart Charge completes."""
        if self._coordinator is not None:
            self._coordinator.release_control(self._automation_name, reason)

    async def _handle_control_loss(self, reason: str) -> None:
        """Stand down after another automation preempts Night Smart Charge."""
        if self._battery_monitor_unsub:
            self._battery_monitor_unsub()
            self._battery_monitor_unsub = None

        if self._grid_monitor_unsub:
            self._grid_monitor_unsub()
            self._grid_monitor_unsub = None

        if self.is_active():
            self.logger.warning(f"Night Smart Charge lost ownership: {reason}")
            await self._emit_diagnostic(
                event="ownership_lost",
                result="stopped",
                reason_code="coordinator_denied",
                reason_detail=reason,
                raw_values={"active_mode": self._active_mode},
                severity="warning",
            )

        self._night_charge_active = False
        self._active_mode = NIGHT_CHARGE_MODE_IDLE
        self._waiting_for_grid = False
        self._session_state = "completed_today"
        self._last_completion_time = dt_util.now()
        self._last_completion_date = dt_util.now().date()

    async def _stop_charger_with_control(self, reason: str) -> bool:
        """Stop the charger only while Night Smart Charge still owns the session."""
        if not await self._ensure_control(reason):
            return False
        if not await self._acquire_control("turn_off", reason):
            return False
        result = await self.charger_controller.stop_charger(reason)
        return self._operation_succeeded(result)

    async def _adjust_for_grid_import_with_control(self, reason: str):
        """Adjust charger amperage only while Night Smart Charge owns the session."""
        if not await self._ensure_control(reason):
            return None
        return await self.charger_controller.adjust_for_grid_import(reason=reason)

    async def _recover_to_target_with_control(self, target_amps: int, reason: str):
        """Recover charger amperage only while Night Smart Charge owns the session."""
        if not await self._ensure_control(reason):
            return None
        return await self.charger_controller.recover_to_target(
            target_amps=target_amps,
            reason=reason,
        )

    @staticmethod
    def _operation_succeeded(result) -> bool:
        """Handle both OperationResult and boolean-like mocks."""
        if hasattr(result, "success"):
            return result.success
        return bool(result)

    async def async_setup(self) -> None:
        """Set up Night Smart Charge automation."""
        self.logger.separator()
        self.logger.start("Night Smart Charge initialization")
        self.logger.separator()

        # Discover helper entities (optional for backward compatibility)
        self._night_charge_enabled_entity = self._resolve_entity(HELPER_NIGHT_CHARGE_ENABLED_SUFFIX)
        # v1.7.0: skip battery-only helper discovery in PV-only mode
        if self._has_home_battery:
            self._preserve_home_battery_entity = self._resolve_entity(
                HELPER_PRESERVE_HOME_BATTERY_SUFFIX
            )
            self._home_battery_min_soc_entity = self._resolve_entity(
                HELPER_HOME_BATTERY_MIN_SOC_SUFFIX
            )
        self._night_charge_time_entity = self._resolve_entity(HELPER_NIGHT_CHARGE_TIME_SUFFIX)
        self._car_ready_time_entity = self._resolve_entity(HELPER_CAR_READY_TIME_SUFFIX)
        self._solar_forecast_threshold_entity = self._resolve_entity(
            HELPER_MIN_SOLAR_FORECAST_THRESHOLD_SUFFIX
        )
        self._night_charge_amperage_entity = self._resolve_entity(
            HELPER_NIGHT_CHARGE_AMPERAGE_SUFFIX
        )
        self._night_pv_handoff_threshold_entity = self._resolve_entity(
            HELPER_NIGHT_PV_HANDOFF_THRESHOLD_SUFFIX
        )
        self._grid_import_threshold_entity = self._resolve_entity(
            HELPER_GRID_IMPORT_THRESHOLD_SUFFIX
        )
        self._grid_import_delay_entity = self._resolve_entity(
            HELPER_GRID_IMPORT_DELAY_SUFFIX
        )

        # Discover car_ready switches for each day (v1.3.13+)
        days_suffixes = [
            HELPER_CAR_READY_MONDAY_SUFFIX,
            HELPER_CAR_READY_TUESDAY_SUFFIX,
            HELPER_CAR_READY_WEDNESDAY_SUFFIX,
            HELPER_CAR_READY_THURSDAY_SUFFIX,
            HELPER_CAR_READY_FRIDAY_SUFFIX,
            HELPER_CAR_READY_SATURDAY_SUFFIX,
            HELPER_CAR_READY_SUNDAY_SUFFIX,
        ]

        for idx, suffix in enumerate(days_suffixes):
            entity = self._resolve_entity(suffix)
            if entity:
                self._car_ready_entities[idx] = entity
                self.logger.info(f"Found car_ready entity for day {idx}: {entity}")
            else:
                self.logger.warning(f"Car ready entity not found for day {idx} (suffix: {suffix})")

        # Warn about missing entities (backward compatibility)
        missing_entities = []
        if not self._night_charge_enabled_entity:
            missing_entities.append(HELPER_NIGHT_CHARGE_ENABLED_SUFFIX)
        # v1.7.0: only flag battery helpers as missing when battery is configured
        if self._has_home_battery and not self._preserve_home_battery_entity:
            missing_entities.append(HELPER_PRESERVE_HOME_BATTERY_SUFFIX)
        if not self._night_charge_time_entity:
            missing_entities.append(HELPER_NIGHT_CHARGE_TIME_SUFFIX)
        if not self._solar_forecast_threshold_entity:
            missing_entities.append(HELPER_MIN_SOLAR_FORECAST_THRESHOLD_SUFFIX)
        if not self._night_charge_amperage_entity:
            missing_entities.append(HELPER_NIGHT_CHARGE_AMPERAGE_SUFFIX)
        if self._has_home_battery and not self._home_battery_min_soc_entity:
            missing_entities.append(HELPER_HOME_BATTERY_MIN_SOC_SUFFIX)

        if missing_entities:
            self.logger.warning(
                f"Helper entities not found: {', '.join(missing_entities)} - "
                f"Using default values. Restart Home Assistant to create missing helper entities."
            )

        # Log configuration
        self._log_configuration()

        # Start periodic check timer (every 1 minute)
        self._timer_unsub = async_track_time_interval(
            self.hass,
            self._async_periodic_check,
            timedelta(minutes=1),
        )

        # Listen to charger status changes for late arrival detection.
        # v2.2.0: CONF_EV_CHARGER_STATUS is optional — guard before subscribing
        # (async_track_state_change_event raises on a None entity id). Without a
        # status sensor there is no late-arrival event source; the periodic check
        # still runs.
        if self._charger_status:
            self._charger_status_unsub = async_track_state_change_event(
                self.hass,
                self._charger_status,
                self._async_charger_status_changed
            )
        else:
            self.logger.info(
                "No charger status sensor mapped - late arrival detection disabled"
            )

        # v2.9.0: listen for user-intent changes (today's EV SOC target numbers
        # and car_ready switches). A terminal stop latches the session state to
        # "completed_today" for the rest of the day; without this listener a
        # target raised (or car_ready enabled) AFTER that stop was silently
        # ignored until the next day. See _async_user_intent_changed.
        intent_entities = [e for e in self._car_ready_entities.values() if e]
        ev_target_map = getattr(self.priority_balancer, "_ev_min_soc_entities", None)
        if isinstance(ev_target_map, dict):
            intent_entities.extend(e for e in ev_target_map.values() if e)
        if intent_entities:
            self._intent_unsub = async_track_state_change_event(
                self.hass,
                intent_entities,
                self._async_user_intent_changed,
            )
            self.logger.info(
                f"User-intent re-arm listener active on {len(intent_entities)} entities"
            )

        self.logger.success("Night Smart Charge setup completed successfully")
        self.logger.info("Periodic check interval: 1 minute")
        self.logger.info("Late arrival detection: Enabled")
        self.logger.separator()

    def _resolve_entity(self, key: str) -> str | None:
        """Resolve an integration-owned helper entity."""
        if self._runtime_data is None:
            return None
        return self._runtime_data.get_entity_id(key)

    async def async_remove(self) -> None:
        """Remove Night Smart Charge automation."""
        self.logger.info("Removing Night Smart Charge")

        if self._timer_unsub:
            self._timer_unsub()
        if self._charger_status_unsub:
            self._charger_status_unsub()
        if self._battery_monitor_unsub:
            self._battery_monitor_unsub()
        if self._grid_monitor_unsub:
            self._grid_monitor_unsub()
        if self._intent_unsub:
            self._intent_unsub()

        self.logger.success("Night Smart Charge removed")

    # ========== PUBLIC INTERFACE ==========

    def is_enabled(self) -> bool:
        """Check if Night Smart Charge is enabled."""
        if not self._night_charge_enabled_entity:
            return False
        return state_helper.get_bool(self.hass, self._night_charge_enabled_entity)

    def is_active(self) -> bool:
        """Check if currently charging (mode != IDLE)."""
        return self._night_charge_active and self._active_mode != NIGHT_CHARGE_MODE_IDLE

    def get_active_mode(self) -> str:
        """
        Get current night charge mode.

        Returns:
            NIGHT_CHARGE_MODE_BATTERY, NIGHT_CHARGE_MODE_GRID, or NIGHT_CHARGE_MODE_IDLE
        """
        return self._active_mode

    async def async_request_immediate_check(self, reason: str = "") -> None:
        """Force an immediate evaluation cycle."""
        if reason:
            self.logger.info(f"Immediate Night Smart Charge check requested: {reason}")
        await self._async_periodic_check(dt_util.now())

    async def async_pause_for_external_override(self, reason: str = "") -> None:
        """Pause an active night charge session because another override took control."""
        if not self.is_active():
            return

        self.logger.info(
            f"Pausing Night Smart Charge due to external override: {reason or 'No reason provided'}"
        )
        self._release_control(reason or "External override")
        await self._handle_control_loss(reason or "External override")

    def _is_in_active_window_for_handover(self, now: datetime) -> tuple[bool, str]:
        """
        Check handover window without mutating the session state machine.

        This is used by Solar Surplus sunset handover validation and must stay side-effect free.
        """

        if self._session_state == "completed_today" and self._last_completion_date == now.date():
            return False, "already_completed_today"

        if self._session_state == "cooldown" and self._last_completion_time:
            elapsed = (now - self._last_completion_time).total_seconds()
            if elapsed < NIGHT_CHARGE_COOLDOWN_SECONDS:
                return False, "cooldown_active"

        if self._session_state == "active":
            return True, "session_already_active"

        if not self._night_charge_time_entity:
            return False, "night_charge_time_not_configured"

        time_state = state_helper.get_state(self.hass, self._night_charge_time_entity)
        if not time_state or time_state in ("unknown", "unavailable"):
            return False, "night_charge_time_unavailable"

        try:
            scheduled_time = self._get_scheduled_time_for_today(now, time_state)
        except (ValueError, TypeError, IndexError):
            return False, "invalid_night_charge_time"

        sunrise = self._astral_service.get_next_sunrise_after(scheduled_time)
        if not sunrise:
            return False, "sunrise_unavailable"
        # v2.17.0: car_ready ON keeps the window open until the car-ready deadline.
        sunrise = self._extend_window_end_for_car_ready(sunrise, scheduled_time)

        grace_start = scheduled_time - timedelta(minutes=ACTIVATION_GRACE_BEFORE_MINUTES)
        grace_end = scheduled_time + timedelta(minutes=ACTIVATION_GRACE_AFTER_MINUTES)

        in_grace = grace_start <= now < grace_end
        past_scheduled = now >= scheduled_time
        before_sunrise = now < sunrise
        in_window = in_grace or (past_scheduled and before_sunrise)

        if not in_window:
            return False, "outside_active_window"

        return True, "ok"

    async def async_try_handover_from_solar_surplus(self, reason: str = "") -> bool:
        """
        Try to hand over control from Solar Surplus to Night Smart Charge.

        Returns:
            True when Night Smart Charge accepted control and is active, False otherwise.
        """
        handover_reason = reason or "unspecified"
        self.logger.info(f"Sunset transition - handover requested (reason: {handover_reason})")

        if self._boost_charge and self._boost_charge.is_active():
            self.logger.info("Handover rejected - Boost Charge is active")
            return False

        if not self.is_enabled():
            self.logger.info("Handover rejected - Night Smart Charge disabled")
            return False

        now = dt_util.now()
        in_window, window_reason = self._is_in_active_window_for_handover(now)
        if not in_window:
            self.logger.info(f"Handover rejected - window validation failed ({window_reason})")
            return False

        # v2.2.0: status sensor is optional. Only gate handover on plug state when
        # a status sensor is mapped; without one, accept the handover and let the
        # power-based monitor stop if the car is not actually charging.
        if self._charger_status:
            charger_status = state_helper.get_state(self.hass, self._charger_status)
            # v2.9.1: brand-vocabulary aware — 'available' (OCPP) etc. mean
            # disconnected just like Tuya's 'charger_free'.
            if (
                not charger_status
                or charger_status in ("unknown", "unavailable")
                or is_disconnected_status(charger_status)
            ):
                self.logger.info(f"Handover rejected - charger not ready (status: {charger_status})")
                return False

        ev_target_reached = await self._is_session_ev_target_reached()
        if ev_target_reached:
            ev_soc = await self.priority_balancer.get_ev_current_soc()
            ev_target = self._get_session_ev_target()
            self.logger.info(
                f"Handover rejected - EV target already reached ({ev_soc}% >= {ev_target}%)"
            )
            return False

        if self.is_active():
            self.logger.success("Handover accepted - Night Smart Charge already active")
            return True

        previous_session_state = self._session_state
        previous_activation_date = self._activation_date

        # Mirror standard activation transition without waiting for periodic tick.
        if self._session_state == "ready":
            self._session_state = "active"
            self._activation_date = now.date()

        try:
            await self._evaluate_and_charge()
        except Exception as ex:
            self._session_state = previous_session_state
            self._activation_date = previous_activation_date
            self.logger.error(f"Handover rejected - evaluation failed: {ex}")
            return False

        if self.is_active():
            self.logger.success("Sunset transition - Handover accepted")
            return True

        self._session_state = previous_session_state
        self._activation_date = previous_activation_date
        self.logger.info("Handover rejected - evaluation completed without starting Night Smart Charge")
        return False

    # ========== PERIODIC MONITORING ==========

    @callback
    async def _async_periodic_check(self, now) -> None:
        """Periodic check every minute."""
        current_time = dt_util.now()
        self.logger.debug(f"Periodic check at {current_time.strftime('%H:%M:%S')}")

        if self._boost_charge and self._boost_charge.is_active():
            self.logger.debug("Boost Charge active - skipping Night Smart Charge check")
            return

        if not self.is_active() and self._has_control():
            self._release_control("Night Smart Charge idle without an active session")

        # Check if session recently completed (within 1 hour cooldown)
        if self._last_completion_time:
            time_since = (current_time - self._last_completion_time).total_seconds()
            if time_since < NIGHT_CHARGE_COOLDOWN_SECONDS:
                self.logger.debug(
                    f"Session completed {time_since:.0f}s ago "
                    f"(cooldown: {NIGHT_CHARGE_COOLDOWN_SECONDS}s) - skipping re-evaluation"
                )
                return

        # Check if already active - validate stop conditions (v1.3.18)
        if self.is_active():
            if not await self._ensure_control("periodic_check_active_session"):
                return
            # Validate stop conditions (deadline/sunrise based on car_ready flag)
            should_stop, reason = await self._should_stop_for_deadline(current_time)
            if should_stop:
                self.logger.warning(
                    f"{self.logger.ALERT} Active session detected past stop condition - terminating"
                )
                if await self._stop_charger_with_control(reason):
                    await self._complete_night_charge(STOP_REASON_DEADLINE_OR_TARGET, terminal=True)
            else:
                self.logger.debug("Already active and within valid window, skipping re-evaluation")
            return

        # Check if enabled FIRST (issue #45): _is_in_active_window() is not a
        # pure predicate — it mutates _session_state to "active" at the
        # activation window. If the enabled check ran after it, a never-enabled
        # install would get stuck logging "Already active (hysteresis)" +
        # "disabled, skipping" every minute. Gating on enabled first means the
        # window check (and its mutation) is never reached while the switch is off.
        if not self.is_enabled():
            self.logger.debug("Night Smart Charge disabled, skipping")
            return

        # Check if we're in active window
        if not await self._is_in_active_window(current_time):
            self.logger.debug("Not in active window, skipping")
            return

        # Run evaluation
        self.logger.separator()
        self.logger.start(f"Night charge evaluation at {current_time.strftime('%H:%M:%S')}")
        await self._evaluate_and_charge()

    @callback
    async def _async_charger_status_changed(self, event) -> None:
        """Handle charger status changes for late arrival detection."""
        new_state: State = event.data.get("new_state")
        old_state: State = event.data.get("old_state")

        if not new_state or not old_state:
            return

        # Detect car just plugged in (from a disconnected status to any other).
        # v2.9.1: brand-vocabulary aware — the old exact 'charger_free'
        # comparison never fired on wallboxes reporting e.g. 'available'.
        if is_disconnected_status(old_state.state) and not is_disconnected_status(
            new_state.state
        ):
            self.logger.info(f"{self.logger.EV} Car plugged in (status: {new_state.state})")

            # Check if we're in active window and enabled
            now = dt_util.now()
            if self._boost_charge and self._boost_charge.is_active():
                self.logger.info("Boost Charge active - skipping late arrival handling")
            elif await self._is_in_active_window(now) and self.is_enabled():
                self.logger.info("Late arrival detected - running immediate check")
                await self._evaluate_and_charge()

    async def _async_user_intent_changed(self, event) -> None:
        """Re-arm a completed session when the user changes today's intent (v2.9.0).

        Every session stop is terminal: it latches ``_session_state =
        "completed_today"`` (plus the 1-hour cooldown) for the rest of the day.
        That latch is correct against restart loops, but it is blind to the
        user: raising TODAY's EV SOC target or enabling TODAY's car_ready flag
        AFTER a stop was silently ignored until the next day — the EV sat below
        the new target all night.

        This listener fires on the 7 daily EV-target numbers and the 7
        car_ready switches. When the changed entity belongs to TODAY, the
        session is completed, and the EV is below the (new) target, the state
        machine resets to "ready" and the completion latch (including the
        cooldown timestamp) is cleared — a deliberate user edit outranks the
        anti-loop cooldown. The next periodic tick (≤1 min) then re-evaluates
        and restarts the session if the night window is still open; outside the
        window the reset is harmless (the window check stays False and the
        midnight rollover re-arms anyway).
        """
        if self._session_state != "completed_today" or self.is_active():
            return

        new_state: State = event.data.get("new_state")
        old_state: State = event.data.get("old_state")
        if not new_state or not old_state:
            return  # entity registered/removed, not a user change
        if new_state.state in ("unknown", "unavailable") or old_state.state in (
            "unknown",
            "unavailable",
        ):
            return  # restore/availability churn, not a user change
        if new_state.state == old_state.state:
            return

        # Only the TARGET DAY's entities express intent for the current session.
        # v2.17.0: the target day is the day of the car-ready deadline (an
        # evening window opening Saturday 23:00 belongs to Sunday).
        now = dt_util.now()
        target_day = self._get_target_day(now)
        today_idx = target_day.weekday()
        today_name = _DAY_NAMES_LOWER[today_idx]
        ev_targets = getattr(self.priority_balancer, "_ev_min_soc_entities", None)
        if not isinstance(ev_targets, dict):
            ev_targets = {}
        is_today_target = event.data.get("entity_id") == ev_targets.get(today_name)
        is_today_car_ready = (
            event.data.get("entity_id") == self._car_ready_entities.get(today_idx)
        )
        if not (is_today_target or is_today_car_ready):
            return
        # car_ready turning OFF lowers urgency — never resurrect a session for it.
        if is_today_car_ready and new_state.state != "on":
            return

        # Charging must actually be needed again under the new settings.
        ev_soc = await self.priority_balancer.get_ev_current_soc()
        ev_target = self._get_session_ev_target()
        if ev_soc >= ev_target:
            return

        self.logger.separator()
        self.logger.info(
            f"{self.logger.DECISION} User intent changed after session completion: "
            f"{event.data.get('entity_id')} -> {new_state.state} "
            f"(EV {ev_soc}% < target {ev_target}%)"
        )
        self.logger.info(
            "🔄 Re-arming session state machine (completed_today -> ready, "
            "cooldown cleared) - next periodic check will re-evaluate"
        )
        self.logger.separator()
        self._session_state = "ready"
        self._last_completion_time = None
        self._last_completion_date = None

    # ========== ACTIVE WINDOW DETECTION ==========

    async def _is_in_active_window(self, now: datetime) -> bool:
        """
        ROBUST window check with hybrid approach (v1.4.4).

        Features:
        - Grace period (±2-5 minutes) for clock drift tolerance
        - Hysteresis (stay active once activated)
        - Date-based completion tracking (prevents re-activation same day)
        - State machine (ready|active|completed_today|cooldown)
        - Comprehensive diagnostic logging

        Args:
            now: Current datetime

        Returns:
            True if in active window
        """
        # === STEP 1: State-based protection ===
        if self._session_state == "completed_today":
            # v2.15.0 (issue #66): the latch follows the NIGHT the stop belongs
            # to, not the calendar date — an evening window keeps its latch
            # across midnight, and a morning deadline stop no longer blocks
            # the same evening's window. Unknown time entity → legacy date rule.
            in_night = self._completion_in_current_night(now)
            latched = (
                in_night if in_night is not None
                else self._last_completion_date == now.date()
            )
            if not latched:
                # New day - reset to ready
                self._session_state = "ready"
                self.logger.info("🔄 New day detected - reset to ready state")
            else:
                self.logger.debug("Already completed today - inactive")
                return False

        if self._session_state == "cooldown":
            if self._cooldown_expired(now):
                self._session_state = "ready"
                self.logger.info("✅ Cooldown expired - ready for activation")
            else:
                elapsed = (now - self._last_completion_time).total_seconds()
                remaining = NIGHT_CHARGE_COOLDOWN_SECONDS - elapsed
                self.logger.debug(f"Cooldown active - {remaining:.0f}s remaining")
                return False

        # === STEP 2: Hysteresis - stay active once activated ===
        if self._session_state == "active":
            # v2.9.2: an ARMED window with NO running session must not survive
            # past its own stop conditions. Before this guard, a window armed
            # at 00:01 with no EV connected stayed "active" all day via
            # hysteresis; a morning plug-in (2026-07-21 incident, 08:13) then
            # launched a battery session in broad daylight that the periodic
            # check killed 3 seconds later — latching completed_today + the
            # 1-hour cooldown, which also froze Solar Surplus with full sun
            # available. Disarming back to "ready" (NOT completed_today: no
            # session ever ran, there is nothing to anti-loop against) lets
            # STEP 3 re-evaluate the real window, which is False past the stop
            # condition, so the plug-in is handled by Solar Surplus instead.
            # A genuinely RUNNING session keeps the legacy hysteresis — its
            # stop conditions are enforced by the monitors / periodic check.
            if not self.is_active():
                should_stop, stop_reason = await self._should_stop_for_deadline(now)
                if should_stop:
                    self.logger.info(
                        "🔄 Armed window expired with no session started "
                        f"({stop_reason}) - disarming without completion latch"
                    )
                    self._session_state = "ready"
                    # Fall through to STEP 3: recompute the real window.
                else:
                    self.logger.debug(
                        "Already active - maintaining state (hysteresis)"
                    )
                    return True
            else:
                self.logger.debug("Already active - maintaining state (hysteresis)")
                return True

        # === STEP 3: Time range validation with grace period ===
        if not self._night_charge_time_entity:
            self.logger.warning("Night charge time entity not configured")
            return False

        time_state = state_helper.get_state(self.hass, self._night_charge_time_entity)

        if not time_state or time_state in ("unknown", "unavailable"):
            self.logger.warning("Time entity unavailable for window check")
            return False

        # Get the start of the night window ``now`` belongs to. v2.15.0 (issue
        # #66): an evening window (e.g. 23:15) evaluated after midnight resolves
        # to YESTERDAY's 23:15 while that night is still running (before its
        # sunrise), so the window survives midnight instead of reading as
        # "not yet started".
        try:
            scheduled_time = self._resolve_night_window_start(now, time_state)
        except (ValueError, TypeError, IndexError) as e:
            self.logger.error(f"Invalid time configuration: {time_state} - {e}")
            return False

        # Get next sunrise
        sunrise = self._astral_service.get_next_sunrise_after(scheduled_time)

        if not sunrise:
            self.logger.warning("Could not determine sunrise time")
            return False

        # v2.17.0: with car_ready ON the window ends at max(sunrise, car-ready
        # deadline) so a morning plug-in before the deadline still charges.
        sunrise = self._extend_window_end_for_car_ready(sunrise, scheduled_time)

        # Grace window: activate 2 min before → 5 min after scheduled time
        grace_start = scheduled_time - timedelta(minutes=ACTIVATION_GRACE_BEFORE_MINUTES)
        grace_end = scheduled_time + timedelta(minutes=ACTIVATION_GRACE_AFTER_MINUTES)

        # Check activation conditions
        in_grace = grace_start <= now < grace_end
        past_scheduled = now >= scheduled_time
        before_sunrise = now < sunrise

        is_active = (in_grace or (past_scheduled and before_sunrise))

        # === STEP 4: Comprehensive diagnostic logging ===
        # issue #40: this WINDOW CHECK DIAGNOSTIC block (added in v1.4.2 to debug
        # an activation failure, fixed in v1.4.4) ran at INFO every 60s ALL DAY —
        # e.g. ~18h of INFO before a 23:13 window. Emit it at INFO only when the
        # window is active OR within 30 min of the grace window opening; otherwise
        # a single DEBUG line. The 60s throttle still applies to the INFO case.
        time_to_grace = (grace_start - now).total_seconds()
        approaching = 0 <= time_to_grace <= 1800  # within 30 min before grace start
        throttle_ok = (
            self._last_diagnostic_log_time is None
            or (now - self._last_diagnostic_log_time).total_seconds() >= 60
        )
        if (is_active or approaching) and throttle_ok:
            self.logger.separator()
            self.logger.info(f"{self.logger.CALENDAR} 🔍 WINDOW CHECK DIAGNOSTIC")
            self.logger.info(f"   Current: {now.strftime('%Y-%m-%d %H:%M:%S')}")
            self.logger.info(f"   Scheduled (today): {scheduled_time.strftime('%Y-%m-%d %H:%M:%S')}")
            self.logger.info(f"   Grace window: [{grace_start.strftime('%H:%M')} - {grace_end.strftime('%H:%M')}]")
            self.logger.info(f"   Sunrise: {sunrise.strftime('%Y-%m-%d %H:%M:%S')}")
            self.logger.info(f"   Session state: {self._session_state}")
            self.logger.info(f"   Last activation date: {self._activation_date}")
            self.logger.info(f"   Last completion date: {self._last_completion_date}")
            self.logger.info("   ─────────────────────")
            self.logger.info(f"   In grace window: {in_grace}")
            self.logger.info(f"   Past scheduled: {past_scheduled}")
            self.logger.info(f"   Before sunrise: {before_sunrise}")
            self.logger.info(f"   Window ACTIVE: {is_active}")
            self.logger.separator()
            self._last_diagnostic_log_time = now
        else:
            # Frequent checks - debug level
            self.logger.debug(
                f"Window check: now={now.strftime('%H:%M')}, "
                f"scheduled={scheduled_time.strftime('%H:%M')}, "
                f"grace=[{grace_start.strftime('%H:%M')}-{grace_end.strftime('%H:%M')}], "
                f"state={self._session_state}, active={is_active}"
            )

        # === STEP 5: State transition ===
        if is_active and self._session_state == "ready":
            self.logger.info(f"{self.logger.SUCCESS} Activation window detected - marking as ACTIVE")
            self._session_state = "active"
            self._activation_date = now.date()

        return is_active

    # ========== MAIN EVALUATION LOGIC ==========

    async def _evaluate_and_charge(self) -> None:
        """Main decision logic for Night Smart Charge."""
        # v1.4.11: Comprehensive exception handling to prevent silent failures
        try:
            if self._boost_charge and self._boost_charge.is_active():
                self.logger.info("Boost Charge active - skipping Night Smart Charge evaluation")
                return

            # v1.4.2: Diagnostic snapshot at evaluation start
            now = dt_util.now()
            today = now.strftime("%A").lower()

            self.logger.separator()
            self.logger.info(f"{self.logger.DECISION} 📊 NIGHT SMART CHARGE - DIAGNOSTIC SNAPSHOT")
            self.logger.info(f"   Timestamp: {now.strftime('%Y-%m-%d %H:%M:%S')}")
            self.logger.info(f"   Day: {today.capitalize()}")
            self.logger.separator()

            # Configuration values
            try:
                self.logger.info("⚙️ Configuration:")

                # Safe retrieval of values
                is_enabled = state_helper.get_bool(self.hass, self._night_charge_enabled_entity) if self._night_charge_enabled_entity else False
                scheduled_time = self._get_night_charge_time()
                amperage = self._get_night_charge_amperage()
                solar_threshold = self._get_solar_threshold()
                preserve_home_battery = self._is_preserve_home_battery_enabled()

                # Get car ready status (this method logs internally too)
                car_ready_today = self._get_car_ready_for_today()
                car_ready_deadline = self._get_car_ready_time()

                self.logger.info(f"   Night Charge Enabled: {is_enabled}")
                self.logger.info(f"   Preserve Home Battery: {preserve_home_battery}")
                self.logger.info(f"   Scheduled Time: {scheduled_time}")
                self.logger.info(f"   Night Charge Amperage: {amperage}A")
                self.logger.info(f"   Solar Forecast Threshold: {solar_threshold} kWh")
                self.logger.info(f"   Car Ready (target day {_DAY_NAMES_LOWER[self._get_target_day(now).weekday()].capitalize()}): {car_ready_today}")
                self.logger.info(f"   Car Ready Deadline: {car_ready_deadline}")
            except Exception as e:
                self.logger.error(f"Error logging configuration: {e}")
                # Continue execution even if logging fails

            # Current readings
            self.logger.info("📈 Current Readings:")
            ev_soc = await self.priority_balancer.get_ev_current_soc()
            home_soc = await self.priority_balancer.get_home_current_soc()
            ev_target = self._get_session_ev_target()
            home_target = self.priority_balancer.get_home_target_for_today()
            pv_forecast = await self._get_pv_forecast()

            self.logger.info(f"   EV SOC: {ev_soc}%")
            self.logger.info(f"   EV Target (target day): {ev_target}%")
            self.logger.info(f"   Home Battery SOC: {home_soc}%")
            self.logger.info(f"   Home Battery Target (today): {home_target}%")
            self.logger.info(f"   Home Battery Min SOC: {self._get_home_battery_min_soc()}%")
            self.logger.info(f"   PV Forecast (tomorrow): {pv_forecast} kWh")

            # Charger status
            charger_status = state_helper.get_state(self.hass, self._charger_status)
            charger_amperage = state_helper.get_int(self.hass, self._charger_current, default=0)
            self.logger.info(f"   Charger Status: {charger_status}")
            self.logger.info(f"   Charger Current Amperage: {charger_amperage}A")

            # Priority Balancer state
            priority_enabled = self.priority_balancer.is_enabled()
            priority_state = self.priority_balancer.get_current_priority() if priority_enabled else "N/A"
            self.logger.info(f"   Priority Balancer Enabled: {priority_enabled}")
            self.logger.info(f"   Priority State: {priority_state}")

            # Active session state
            self.logger.info(f"   Active Night Charge Session: {self.is_active()}")
            self.logger.info(f"   Active Mode: {self._active_mode}")

            self.logger.separator()

            # v1.4.10: Enhanced pre-flight check with car_ready emergency override
            car_ready_today = self._get_car_ready_for_today()
            preserve_home_battery = self._is_preserve_home_battery_enabled()
            # v2.17.0: the EV target entity of the TARGET day (deadline day).
            target_day_name = _DAY_NAMES_LOWER[self._get_target_day(now).weekday()]
            ev_target_entity = self.priority_balancer._ev_min_soc_entities.get(
                target_day_name
            )

            if car_ready_today or not preserve_home_battery:
                self._preserve_skip_announced = False

            # EMERGENCY OVERRIDE: When car_ready=True, bypass validation and force charge
            if car_ready_today:
                self.logger.warning(
                    f"{self.logger.ALERT} car_ready=True detected - PRIORITY: Ensure car is charged"
                )
    
                # Only check ABSOLUTE essentials (control entities must exist)
                # v2.14.0 (issue #65): a start/stop button pair replaces the switch
                charger_control = self._charger_switch or self.config.get(
                    CONF_EV_CHARGER_START_BUTTON
                )
                if not charger_control:
                    self.logger.error("❌ CRITICAL: Charger switch entity not configured - cannot charge")
                    return
    
                if not self._charger_current:
                    self.logger.error("❌ CRITICAL: Charger amperage entity not configured - cannot charge")
                    return
    
                # Check if control entities are available (not the sensors, the control entities)
                switch_state = self.hass.states.get(charger_control)
                current_state = self.hass.states.get(self._charger_current)
    
                if not switch_state:
                    self.logger.error(
                        f"❌ CRITICAL: Charger switch entity unavailable: {charger_control}"
                    )
                    return
    
                if not current_state:
                    self.logger.error(
                        f"❌ CRITICAL: Charger amperage entity unavailable: {self._charger_current}"
                    )
                    return
    
                # Control entities OK - proceed with emergency charging
                self.logger.success("✅ Essential control entities available")
    
                # Check if monitoring sensors are available (informational only)
                monitoring_sensors = {
                    "Charger Status": self._charger_status,
                    "EV SOC": self.priority_balancer._soc_car,
                    f"EV Target ({target_day_name.capitalize()})": ev_target_entity,
                }
    
                unavailable_monitoring = []
                for name, entity_id in monitoring_sensors.items():
                    if entity_id:
                        state = state_helper.get_state(self.hass, entity_id)
                        if state in ["unavailable", "unknown", None]:
                            unavailable_monitoring.append(f"{name}: {entity_id} (state={state})")
    
                if unavailable_monitoring:
                    self.logger.warning("⚠️ Monitoring sensors unavailable (will use defaults):")
                    for item in unavailable_monitoring:
                        self.logger.warning(f"   • {item}")
    
                    # Use emergency charge with defaults
                    await self._emergency_charge_with_defaults()
                    return
                else:
                    self.logger.success("✅ All monitoring sensors available")
                    # Continue with normal logic below
    
            # NORMAL MODE: car_ready=False - use relaxed validation and defer mode decision.
            else:
                self.logger.info(
                    "car_ready=False - using normal validation before overnight source selection"
                )
    
                # Check monitoring sensors with fallback logic
                critical_sensors = {
                    "Charger Status": self._charger_status,
                    "EV SOC": self.priority_balancer._soc_car,
                    f"EV Target ({target_day_name.capitalize()})": ev_target_entity,
                }
    
                unavailable = []
                for name, entity_id in critical_sensors.items():
                    if entity_id:
                        state = state_helper.get_state(self.hass, entity_id)
                        if state in ["unavailable", "unknown", None]:
                            unavailable.append(f"{name}: {entity_id} (state={state})")
    
                if unavailable:
                    self.logger.warning("⚠️ Monitoring sensors unavailable:")
                    for item in unavailable:
                        self.logger.warning(f"   • {item}")
    
                    # For non-car_ready scenarios, still delay if sensors unavailable
                    # (User doesn't need car urgently, better to wait for sensors)
                    self.logger.warning("car_ready=False - delaying evaluation until sensors available")
                    self.logger.warning("Will retry at next periodic check (1 minute)")
                    self.logger.separator()
                    return
    
            # Step 1: Check if Priority Balancer is enabled
            self.logger.info(f"{self.logger.BALANCE} Step 1: Check Priority Balancer")
    
            if not self.priority_balancer.is_enabled():
                self.logger.warning("Priority Balancer disabled - SKIPPING")
                self.logger.warning("Night Smart Charge requires Priority Balancer to be enabled")
                self.logger.separator()
                return
    
            self.logger.success("Priority Balancer enabled")
    
            # Step 2: Check if charger is connected
            self.logger.info(f"{self.logger.EV} Step 2: Check charger connection")

            # v2.2.0: CONF_EV_CHARGER_STATUS is optional. When mapped it gates on
            # plug state (FREE/unknown/unavailable → not connected). When NOT
            # mapped we cannot read plug state from a status string, so we proceed
            # — the power-based grid monitor (startup ramp grace + blind-spot
            # debounce) stops the session if the car turns out not to be drawing.
            if self._charger_status:
                charger_status = state_helper.get_state(self.hass, self._charger_status)
                self.logger.info(f"   Charger status: {charger_status}")

                # v1.3.22: Check for invalid/unavailable states
                # v2.9.1: brand-vocabulary aware disconnect detection — an
                # OCPP-style 'available' (= no EV plugged) previously passed
                # this gate (only 'charger_free' was rejected) and a session
                # started with no car connected.
                if (
                    not charger_status
                    or charger_status in ["unavailable", "unknown"]
                    or is_disconnected_status(charger_status)
                ):
                    if charger_status in ["unavailable", "unknown"]:
                        self.logger.warning(f"{self.logger.ALERT} Charger status sensor {charger_status} - cannot determine connection")
                        reason = f"sensor {charger_status}"
                    else:
                        reason = "not connected"

                    self.logger.skip(f"Charger {reason}")
                    self.logger.separator()
                    return

                self.logger.success("Charger connected")
            else:
                self.logger.info("No charger status sensor - assuming connected (status optional)")
    
            # Step 3: Check if EV target reached
            self.logger.info(f"{self.logger.EV} Step 3: Check EV target SOC")
    
            ev_target_reached = await self._is_session_ev_target_reached()
            ev_soc = await self.priority_balancer.get_ev_current_soc()
            ev_target = self._get_session_ev_target()
    
            self.logger.sensor_value("Current EV SOC", ev_soc, "%")
            self.logger.sensor_value("Target EV SOC", ev_target, "%")
    
            if ev_target_reached:
                self.logger.success(f"EV at or above target ({ev_soc}% >= {ev_target}%)")
                self.logger.info("No charging needed")
                await self._emit_diagnostic(
                    event="night_charge_evaluation",
                    result="skipped",
                    reason_code="target_reached",
                    reason_detail=f"EV at or above target ({ev_soc}% >= {ev_target}%)",
                    raw_values={"ev_soc": ev_soc, "ev_target": ev_target},
                )

                # If we were charging, mark as complete
                if self.is_active():
                    self.logger.info("Completing active night charge session")
                    await self._complete_night_charge(STOP_REASON_EV_TARGET, terminal=True)
                # v1.6.2: If state machine is "active" but no charging session
                # was started (target already reached at activation time),
                # transition to "completed_today" to prevent infinite
                # re-evaluation loop (hysteresis keeps _is_in_active_window
                # returning True while _session_state == "active").
                elif self._session_state == "active":
                    self.logger.info(
                        f"{self.logger.DECISION} Target already reached at "
                        "activation - marking session as completed_today"
                    )
                    self._session_state = "completed_today"
                    self._last_completion_date = dt_util.now().date()
                    self._last_completion_time = dt_util.now()

                self.logger.separator()
                return
    
            self.logger.info(f"{self.logger.ACTION} EV below target ({ev_soc}% < {ev_target}%) - CHARGING NEEDED")
    
            # Step 4: Evaluate energy source
            self.logger.info(f"{self.logger.SOLAR} Step 4: Evaluate energy source")
    
            pv_forecast = await self._get_pv_forecast()
            threshold = self._get_solar_threshold()
    
            self.logger.sensor_value("PV Forecast", pv_forecast, "kWh")
            self.logger.sensor_value("Threshold", threshold, "kWh")
    
            # Step 5: Decide charging mode
            self.logger.info(f"{self.logger.DECISION} Step 5: Decide charging mode")

            # v1.7.0: PV-only mode → home battery not configured, force GRID MODE.
            # BATTERY MODE relies on home battery SOC monitoring that is meaningless
            # without a configured battery, so we always overnight-charge from grid.
            if not self._has_home_battery:
                await self._emit_diagnostic(
                    event="night_charge_mode_selected",
                    result="grid",
                    reason_code="pv_only_mode",
                    reason_detail="PV-only mode (no home battery configured) - forcing GRID MODE",
                    raw_values={
                        "car_ready": car_ready_today,
                        "pv_forecast": pv_forecast,
                        "threshold": threshold,
                        "has_home_battery": False,
                    },
                )
                self.logger.decision(
                    "Charging mode",
                    "GRID MODE",
                    "PV-only mode (no home battery configured)",
                )
                await self._start_grid_charge(pv_forecast)
                return

            if not car_ready_today and preserve_home_battery:
                reason_detail = (
                    "Preserve Home Battery enabled while car_ready is OFF - "
                    "skipping overnight charging to avoid unnecessary home battery cycles"
                )
                raw_values = {
                    "car_ready": car_ready_today,
                    "preserve_home_battery": preserve_home_battery,
                    "ev_soc": ev_soc,
                    "ev_target": ev_target,
                    "home_soc": home_soc,
                    "home_min_soc": self._get_home_battery_min_soc(),
                    "pv_forecast": pv_forecast,
                    "threshold": threshold,
                }

                if self.is_active():
                    self.logger.debug(
                        "Preserve Home Battery enabled while a night charge session is already active - "
                        "leaving the current session unchanged"
                    )
                    self.logger.separator()
                    return

                if not self._preserve_skip_announced:
                    await self._emit_diagnostic(
                        event="night_charge_mode_selected",
                        result="skipped",
                        reason_code=REASON_CODE_PRESERVE_HOME_BATTERY,
                        reason_detail=reason_detail,
                        raw_values=raw_values,
                    )
                    await self._mobile_notifier.send_night_charge_skipped_notification(
                        reason=translate_runtime(
                            self.hass,
                            "night_charge.reason.preserve_home_battery",
                        )
                    )
                    self._preserve_skip_announced = True
                    self.logger.decision("Charging mode", "SKIP", reason_detail)
                    self.logger.info(
                        "Night charge session skipped; waiting for a future evaluation if conditions change"
                    )
                else:
                    self.logger.debug(
                        "Preserve-home-battery skip already announced for the current night charge conditions"
                    )

                self.logger.separator()
                return

            if not car_ready_today:
                await self._emit_diagnostic(
                    event="night_charge_mode_selected",
                    result="battery",
                    reason_code="night_window",
                    reason_detail=(
                        "Car ready OFF - battery-only overnight charging "
                        "(grid disabled; stop at home battery minimum SOC)"
                    ),
                    raw_values={
                        "car_ready": car_ready_today,
                        "pv_forecast": pv_forecast,
                        "threshold": threshold,
                    },
                )
                self.logger.decision(
                    "Charging mode",
                    "BATTERY MODE",
                    (
                        "Car ready OFF - battery-only overnight charging "
                        "(grid disabled; stop at home battery minimum SOC)"
                    ),
                )
                await self._start_battery_charge(pv_forecast)
            elif pv_forecast >= threshold:
                await self._emit_diagnostic(
                    event="night_charge_mode_selected",
                    result="battery",
                    reason_code="night_window",
                    reason_detail=f"Good solar forecast ({pv_forecast} kWh >= {threshold} kWh)",
                    raw_values={
                        "car_ready": car_ready_today,
                        "pv_forecast": pv_forecast,
                        "threshold": threshold,
                    },
                )
                self.logger.decision(
                    "Charging mode",
                    "BATTERY MODE",
                    f"Good solar forecast ({pv_forecast} kWh >= {threshold} kWh)"
                )
                await self._start_battery_charge(pv_forecast)
            else:
                await self._emit_diagnostic(
                    event="night_charge_mode_selected",
                    result="grid",
                    reason_code="night_window",
                    reason_detail=f"Low/no solar forecast ({pv_forecast} kWh < {threshold} kWh)",
                    raw_values={
                        "car_ready": car_ready_today,
                        "pv_forecast": pv_forecast,
                        "threshold": threshold,
                    },
                )
                self.logger.decision(
                    "Charging mode",
                    "GRID MODE",
                    f"Low/no solar forecast ({pv_forecast} kWh < {threshold} kWh)"
                )
                await self._start_grid_charge(pv_forecast)

        except AttributeError as ex:
            # v1.4.11: Catch missing attribute errors (e.g., self._charger_switch)
            self.logger.error(f"❌ CRITICAL: Missing attribute during evaluation: {ex}")
            self.logger.error("This indicates a configuration error or incomplete initialization")
            self._night_charge_active = False
            self._active_mode = NIGHT_CHARGE_MODE_IDLE
            raise  # Re-raise to surface the error

        except Exception as ex:
            # v1.4.11: Catch all other exceptions to prevent silent failures
            self.logger.error(f"❌ FATAL: Unexpected error in evaluate_and_charge: {ex}")
            self.logger.error("Stack trace:", exc_info=True)
            self._night_charge_active = False
            self._active_mode = NIGHT_CHARGE_MODE_IDLE
            raise

    # ========== BATTERY CHARGE MODE ==========

    async def _start_battery_charge(self, pv_forecast: float) -> None:
        """Start charging using home battery at configured amperage with continuous monitoring."""
        self.logger.separator()
        self.logger.start(f"{self.logger.BATTERY} Battery charge mode")

        amperage = self._get_night_charge_amperage()
        home_min_soc = self._get_home_battery_min_soc()
        ev_target = self._get_session_ev_target()
        threshold = self._get_solar_threshold()

        # ========== PRE-CHECK: Home Battery SOC (v1.3.13+) ==========
        self.logger.info(f"{self.logger.BATTERY} Pre-check: Validating home battery SOC...")
        home_soc = await self.priority_balancer.get_home_current_soc()

        home_override_at_start = False
        if home_soc <= home_min_soc:
            # Battery below threshold!
            self.logger.warning(
                f"{self.logger.ALERT} Home battery below threshold: "
                f"{home_soc}% <= {home_min_soc}%"
            )

            # Check car_ready flag for the target day
            car_ready_today = self._get_car_ready_for_today()

            if car_ready_today:
                # v2.17.0: car_ready ON → the home battery minimum is irrelevant.
                # The EV MUST reach its target by the car-ready deadline, so the
                # battery may be drained below the minimum (down to the
                # inverter's own floor). Previously this branch fell back to
                # GRID mode, where a "battery first" hybrid inverter drained the
                # same battery anyway.
                home_override_at_start = True
                self.logger.warning(
                    f"{self.logger.CAR} Car ready flag is ON for the target day → "
                    f"home battery minimum ignored, starting BATTERY MODE to "
                    f"ensure EV is ready by the deadline"
                )
            else:
                # Car not needed → SKIP
                self.logger.info(
                    f"{self.logger.CAR} Car ready flag is OFF for today → "
                    "Home battery already at minimum, skipping overnight charge "
                    "and waiting for solar surplus"
                )
                self.logger.info("Night charge session cancelled (waiting for solar)")
                await self._emit_diagnostic(
                    event="battery_charge_precheck",
                    result="skipped",
                    reason_code="home_battery_min",
                    reason_detail="Home battery already at minimum, waiting for solar",
                    raw_values={
                        "home_soc": home_soc,
                        "home_min_soc": home_min_soc,
                        "car_ready": car_ready_today,
                    },
                )
                self.logger.separator()
                return

        if not home_override_at_start:
            self.logger.success(f"Home battery SOC check passed: {home_soc}% > {home_min_soc}%")
        # ========== END PRE-CHECK ==========

        self.logger.info(f"   Charger amperage: {amperage}A")
        self.logger.info(f"   EV target SOC: {ev_target}%")
        self.logger.info(f"   Home battery minimum SOC: {home_min_soc}%")

        if not await self._acquire_control("turn_on", "Night charge - Battery mode"):
            self.logger.warning("Night Smart Charge battery start blocked by coordinator")
            self.logger.separator()
            return

        # Start charger with exception handling and state cleanup (v1.3.21, v1.6.1 retry)
        try:
            # Set internal state BEFORE starting charger to prevent race condition with Smart Blocker
            # The Smart Blocker listens to the switch turn_on event, so we must be "active" before that happens.
            self._night_charge_active = True
            self._active_mode = NIGHT_CHARGE_MODE_BATTERY

            # Calculate and save energy forecast (non-blocking) (v1.4.8+)
            await self._calculate_and_save_energy_forecast(NIGHT_CHARGE_MODE_BATTERY)

            # v1.6.1: Start charger with retry logic - check OperationResult
            result = await self._start_charger_with_retry(
                amperage, "Night charge - Battery mode"
            )

            if not result or not result.success:
                raise RuntimeError(
                    f"Failed to start charger after "
                    f"{NIGHT_CHARGE_START_MAX_RETRIES} attempts: "
                    f"{result.error_message if result else 'unknown error'}"
                )

            await self._emit_diagnostic(
                event="battery_charge_started",
                result="started",
                reason_code="command_executed",
                reason_detail="Battery mode charging started",
                raw_values={
                    "amperage": amperage,
                    "ev_target": ev_target,
                    "home_min_soc": home_min_soc,
                    "pv_forecast": pv_forecast,
                },
            )

            # v2.17.0: car_ready ON with the home battery already at/below its
            # minimum → one informational notification, and a deadline
            # feasibility check at the configured night amperage.
            if home_override_at_start:
                await self._notify_home_battery_override(home_soc, home_min_soc)
            await self._check_deadline_feasibility(amperage)

            # v1.6.1: Send notification ONLY after confirmed charger start
            try:
                current_time = dt_util.now()
                scheduled_time = self._get_night_charge_time()
                self.logger.info(f"📱 Preparing to send BATTERY mode notification at {current_time.strftime('%H:%M:%S')}")
                self.logger.info(f"   Window check: scheduled_time={scheduled_time}, current={current_time.strftime('%H:%M')}")

                car_ready_today = self._get_car_ready_for_today()
                if car_ready_today:
                    reason = (
                        f"Sufficient solar forecast ({pv_forecast:.1f} kWh >= {threshold} kWh)"
                    )
                else:
                    reason = (
                        "Car ready OFF - battery-only overnight charging "
                        "(grid disabled; stop at home battery minimum SOC)"
                    )
                await self._mobile_notifier.send_night_charge_notification(
                    mode=NIGHT_CHARGE_MODE_BATTERY,
                    reason=reason,
                    amperage=amperage,
                    forecast=pv_forecast
                )
                await self._mobile_notifier.send_ev_charging_live_activity(
                    mode=LIVE_ACTIVITY_MODE_NIGHT_BATTERY,
                    amperage=amperage,
                    target_soc=ev_target,
                    force=True,
                )
            except Exception as ex:
                self.logger.warning(f"Notification logging failed (non-critical): {ex}")

            # v2.3.0 (issue #32): start each session with a clean PV-handoff debounce
            # and stamp the session start for the handoff hard-cap anchor.
            self._pv_handoff_tracker.reset()
            self._night_session_start = dt_util.now()
            # v2.18.1 (issue #77): fresh low-draw debounce + startup ramp grace.
            self._grid_drawing_low_since = None
            self._grid_session_start = dt_util.now()
            self._session_has_drawn = False

            # Start continuous battery monitoring (every 15 seconds for faster protection)
            if self._battery_monitor_unsub:
                self._battery_monitor_unsub()  # Cancel existing monitor if any

            self._battery_monitor_unsub = async_track_time_interval(
                self.hass,
                self._async_monitor_battery_charge,
                timedelta(seconds=15),
            )

            self.logger.success("Battery charge started successfully")
            self.logger.info("Monitoring: Continuous (every 15 seconds)")
            self.logger.info("Will stop when:")
            self.logger.info(f"  1. EV reaches target SOC ({ev_target}%)")
            self.logger.info(f"  2. Home battery reaches minimum SOC ({home_min_soc}%)")
            self.logger.info("  3. Sunrise occurs")
            self.logger.separator()

        except Exception as ex:
            # Critical failure during battery charge start - cleanup state (v1.3.21)
            self.logger.error(f"Failed to start battery charge: {ex}")

            # Cleanup internal state
            self._night_charge_active = False
            self._active_mode = NIGHT_CHARGE_MODE_IDLE

            # Cancel any monitoring timers
            if self._battery_monitor_unsub:
                self._battery_monitor_unsub()
                self._battery_monitor_unsub = None

            self._release_control(f"Battery start failed: {ex}")
            self.logger.error("Battery charge start aborted - state cleaned up")
            self.logger.separator()
            raise  # Re-raise to allow caller to handle

    @callback
    async def _async_monitor_battery_charge(self, now) -> None:
        """
        Monitor battery charge with dynamic amperage management (v1.3.23).

        Runs every 15 seconds to check:
        - Stop conditions (deadline, home battery min, EV target)
        - Grid import protection (reduce amperage if importing)
        - Amperage recovery (increase when conditions improve)
        """
        # Only monitor if battery mode is active
        if not self.is_active() or self._active_mode != NIGHT_CHARGE_MODE_BATTERY:
            return

        if self._boost_charge and self._boost_charge.is_active():
            return

        if not await self._ensure_control("battery_monitor"):
            return

        current_time = dt_util.now()
        self.logger.separator()
        self.logger.info(f"{self.logger.BATTERY} Battery monitoring at {current_time.strftime('%H:%M:%S')}")

        # Check 0: Car ready deadline / sunrise (v1.3.18)
        should_stop, reason = await self._should_stop_for_deadline(current_time)
        if should_stop:
            self.logger.info(f"{self.logger.CALENDAR} Stop condition: {reason}")
            if await self._stop_charger_with_control(reason):
                await self._complete_night_charge(STOP_REASON_DEADLINE_OR_TARGET, terminal=True)
            return

        # Check 1: Home battery SOC threshold
        home_soc = await self.priority_balancer.get_home_current_soc()
        home_min = self._get_home_battery_min_soc()

        self.logger.sensor_value(f"{self.logger.HOME} Home Battery SOC", home_soc, "%")
        self.logger.sensor_value("   Minimum threshold", home_min, "%")

        if home_soc <= home_min and self._get_car_ready_for_today():
            # v2.17.0: car_ready ON → the home battery minimum is irrelevant.
            # The EV MUST reach its target by the car-ready deadline, so keep
            # charging from the home battery (down to the inverter's own floor)
            # instead of switching to grid or stopping. The previous
            # battery→grid fallback is gone: on "battery first" hybrid
            # inverters grid mode drains the same battery, so it only added a
            # restart and a terminal-stop risk.
            self.logger.warning(
                f"{self.logger.HOME} Home battery at/below minimum "
                f"({home_soc}% <= {home_min}%) but car_ready is ON - "
                "minimum ignored, charging continues"
            )
            await self._notify_home_battery_override(home_soc, home_min)
        elif home_soc <= home_min:
            self.logger.warning(f"{self.logger.STOP} Home battery threshold reached!")
            self.logger.warning(f"   Current: {home_soc}% <= Minimum: {home_min}%")
            self.logger.warning("   Car ready is OFF - stopping session to protect home battery")
            await self._stop_charger_with_control(
                f"Home battery protection ({home_soc}% <= {home_min}%)"
            )
            await self._complete_night_charge(STOP_REASON_HOME_BATTERY_MIN, terminal=True)
            return
        else:
            self.logger.success(f"Home battery above minimum ({home_soc}% > {home_min}%)")

        # Check 2: EV SOC target (via Priority Balancer)
        ev_target_reached = await self._is_session_ev_target_reached()
        ev_soc = await self.priority_balancer.get_ev_current_soc()
        ev_target = self._get_session_ev_target()

        self.logger.sensor_value(f"{self.logger.EV} EV Battery SOC", ev_soc, "%")
        self.logger.sensor_value("   Target", ev_target, "%")

        if ev_target_reached:
            self.logger.success(f"{self.logger.SUCCESS} EV target reached!")
            self.logger.info(f"   Current: {ev_soc}% >= Target: {ev_target}%")
            self.logger.warning("Target hard cap enforced [night_smart_charge:battery_monitor]")
            await self._stop_charger_with_control(
                f"Target hard cap enforced (Night Smart Charge battery): {ev_soc}% >= {ev_target}%"
            )
            await self._complete_night_charge(STOP_REASON_EV_TARGET, terminal=True)
            return

        # Check 2.2 (v2.18.1, issue #77): the car must really be drawing. No-op
        # without a readable charging-power sensor.
        if await self._end_session_if_not_drawing(
            current_time, self._read_charging_power()
        ):
            return

        self.logger.info(f"   {self.logger.ACTION} EV below target ({ev_soc}% < {ev_target}%) - continuing charge")
        await self._mobile_notifier.send_ev_charging_live_activity(
            mode=LIVE_ACTIVITY_MODE_NIGHT_BATTERY,
            amperage=self._get_night_charge_amperage(),
            ev_soc=ev_soc,
            target_soc=ev_target,
        )

        # Check 2.5 (v2.17.0): car_ready deadline feasibility. When grid-import
        # protection has reduced the amperage so far that the EV can no longer
        # reach its target by the deadline, escalate to GRID mode (full night
        # amperage).
        if await self._escalate_to_grid_if_deadline_at_risk(current_time):
            return

        # Check 3: Dynamic amperage management (v1.3.23)
        await self._handle_dynamic_amperage()

        self.logger.info("Monitoring will continue...")
        self.logger.separator()

    def _read_charging_power(self) -> float | None:
        """Measured EV charging power (W), None when unmapped or unreadable."""
        power_model = self._runtime_data.power_model if self._runtime_data else None
        return power_model.read_charging_power(self.hass) if power_model else None

    async def _end_session_not_charging(self, reason: str) -> None:
        """Stop the charger and complete the session: the car is not charging.

        v2.18.1: the charger is switched off explicitly. It used to be left ON,
        relying on Solar Surplus's per-minute night "safe stop", which no longer
        touches a charger it does not own (issue #78). A failed stop keeps the
        session, so the next monitor tick retries.
        """
        self.logger.warning(f"{self.logger.STOP} {reason} - ending session")
        if await self._stop_charger_with_control(reason):
            self._grid_drawing_low_since = None
            await self._complete_night_charge(STOP_REASON_CHARGER_NOT_CHARGING, terminal=True)

    async def _end_session_if_not_drawing(
        self, current_time: datetime, measured: float | None
    ) -> bool:
        """End the session when measured power stays below the floor (issue #77).

        Shared by the grid and battery monitors. Power is authoritative: no
        status exempts the session, 'charger_wait' only gets a longer debounce.
        Suppressed during the startup ramp grace, so an EV that has not begun
        drawing yet is not killed. Returns True when the tick must end.
        """
        if measured is None:
            # No evidence: drop the clock so a stale timestamp cannot fire the
            # instant the sensor recovers.
            self._grid_drawing_low_since = None
            return False
        if measured > CHARGING_POWER_DRAWING_FLOOR_W:
            self._session_has_drawn = True
            self._grid_drawing_low_since = None
            return False
        if (
            self._grid_session_start is not None
            and (current_time - self._grid_session_start).total_seconds()
            < NIGHT_GRID_DRAW_START_GRACE_SECONDS
        ):
            self._grid_drawing_low_since = None
            return False

        status = (
            state_helper.get_state(self.hass, self._charger_status)
            if self._charger_status
            else None
        )
        required = (
            CHARGING_POWER_WAIT_GRACE_SECONDS
            if status == CHARGER_STATUS_WAIT
            else CHARGING_POWER_GRACE_SECONDS
        )
        if self._grid_drawing_low_since is None:
            self._grid_drawing_low_since = current_time
        elapsed = (current_time - self._grid_drawing_low_since).total_seconds()
        if elapsed >= required:
            await self._end_session_not_charging(
                f"Charger drawing {measured:.0f}W (below floor) for {elapsed:.0f}s, "
                f"status '{status}'"
            )
            return True
        self.logger.info(
            f"Low draw {measured:.0f}W for {elapsed:.0f}s (need {required}s) - waiting"
        )
        return False

    async def _notify_home_battery_override(self, home_soc: float, home_min: float) -> None:
        """Once per session: car_ready keeps charging below the home battery minimum (v2.17.0)."""
        if self._home_override_notified:
            return
        self._home_override_notified = True
        deadline = self._get_car_ready_time()
        await self._emit_diagnostic(
            event="night_charge_home_battery_override",
            result="continued",
            reason_code="car_ready_home_battery_override",
            reason_detail=(
                f"car_ready ON: charging continues with home battery at "
                f"{home_soc}% (minimum {home_min}%)"
            ),
            raw_values={
                "home_soc": home_soc,
                "home_min_soc": home_min,
                "deadline": deadline.strftime("%H:%M"),
            },
            severity="warning",
        )
        try:
            await self._mobile_notifier.send_night_charge_info_notification(
                "mobile.night_charge_home_battery_override.message",
                time=deadline.strftime("%H:%M"),
                soc=f"{home_soc:.0f}",
                min=f"{home_min:.0f}",
            )
        except Exception as ex:
            self.logger.warning(f"Home battery override notification failed (non-critical): {ex}")

    async def _estimate_hours_to_target(self, amps: float) -> float | None:
        """Hours needed to reach the session target at ``amps`` (v2.17.0).

        energy = (target - SOC)% x battery capacity; power = amps x voltage x
        0.9 charging efficiency. None when the EV SOC cannot be read.
        """
        try:
            ev_soc = await self.priority_balancer.get_ev_current_soc()
            ev_target = self._get_session_ev_target()
            if ev_soc is None or ev_target is None or not amps or amps <= 0:
                return None
            capacity = self.config.get(CONF_BATTERY_CAPACITY) or DEFAULT_BATTERY_CAPACITY
            energy_kwh = max(0.0, (ev_target - ev_soc)) / 100.0 * float(capacity)
            power_kw = amps * self._power_model.effective_voltage / 1000.0 * 0.9
            if power_kw <= 0:
                return None
            return energy_kwh / power_kw
        except (TypeError, ValueError):
            return None

    async def _check_deadline_feasibility(self, amps: float) -> None:
        """Once per session: warn when the EV may miss its car_ready deadline (v2.17.0).

        Never blocks charging; car_ready ON only.
        """
        if self._deadline_risk_notified:
            return
        try:
            if not self._get_car_ready_for_today():
                return
            now = dt_util.now()
            deadline = self._get_car_ready_time(now)
            hours_left = (deadline - now).total_seconds() / 3600.0
            needed = await self._estimate_hours_to_target(amps)
            if needed is None or needed <= hours_left:
                return
            self._deadline_risk_notified = True
            target = self._get_session_ev_target()
            self.logger.warning(
                f"{self.logger.ALERT} EV may not reach {target}% by "
                f"{deadline.strftime('%H:%M')}: needs {needed:.1f}h at {amps}A, "
                f"{hours_left:.1f}h left"
            )
            await self._emit_diagnostic(
                event="night_charge_deadline_at_risk",
                result="warning",
                reason_code="deadline_at_risk",
                reason_detail=(
                    f"Estimated {needed:.1f}h to reach {target}% at {amps}A, "
                    f"{hours_left:.1f}h left until {deadline.strftime('%H:%M')}"
                ),
                raw_values={
                    "needed_hours": round(needed, 2),
                    "hours_left": round(hours_left, 2),
                    "amperage": amps,
                    "ev_target": target,
                },
                severity="warning",
            )
            await self._mobile_notifier.send_night_charge_info_notification(
                "mobile.night_charge_deadline_at_risk.message",
                target=target,
                time=deadline.strftime("%H:%M"),
            )
        except Exception as ex:
            self.logger.warning(f"Deadline feasibility check failed (non-critical): {ex}")

    async def _escalate_to_grid_if_deadline_at_risk(self, current_time: datetime) -> bool:
        """Battery mode, car_ready ON: switch to GRID when the deadline is at risk (v2.17.0).

        Triggers when the estimate at the CURRENT amperage exceeds the hours
        left and the current amperage is below the configured night amperage
        (grid-import protection reduced it). Returns True when the monitor tick
        must end (a switch was attempted).
        """
        if not self._get_car_ready_for_today():
            return False
        current_amps = await self.charger_controller.get_current_amperage()
        night_amps = self._get_night_charge_amperage()
        if not current_amps or not night_amps or current_amps >= night_amps:
            return False
        needed = await self._estimate_hours_to_target(current_amps)
        if needed is None:
            return False
        deadline = self._get_car_ready_time(current_time)
        hours_left = (deadline - current_time).total_seconds() / 3600.0
        if needed <= hours_left:
            return False
        if self._power_model.is_grid_available(self.hass) is False:
            self.logger.warning(
                f"{self.logger.GRID} Deadline at risk but grid unavailable - "
                "staying in battery mode"
            )
            return False

        self.logger.warning(
            f"{self.logger.DECISION} Deadline at risk: {needed:.1f}h needed at "
            f"{current_amps}A, {hours_left:.1f}h left - switching to GRID mode "
            f"at {night_amps}A"
        )
        # Stop battery monitor before transition to avoid overlapping callbacks.
        if self._battery_monitor_unsub:
            self._battery_monitor_unsub()
            self._battery_monitor_unsub = None
        await self._stop_charger_with_control(
            f"Deadline at risk at {current_amps}A - switching to grid"
        )
        try:
            pv_forecast = await self._get_pv_forecast()
            await self._start_grid_charge(pv_forecast)
            if self._active_mode != NIGHT_CHARGE_MODE_GRID:
                raise RuntimeError("grid start held or blocked")
            self.logger.success("Battery→Grid escalation completed successfully")
        except Exception as ex:
            self.logger.error(f"Grid escalation failed: {ex}")
            # Non-terminal: next periodic tick re-evaluates (state ready, no cooldown).
            await self._complete_night_charge(STOP_REASON_GRID_FALLBACK_FAILED, terminal=False)
        return True

    async def _handle_grid_availability(self, current_time: datetime) -> bool:
        """Grid-loss stop / resume state machine for grid mode (v2.15.0, #66).

        Returns True when the caller must end this monitor tick (charger
        stopped, waiting for the grid, or just resumed).
        """
        grid_available = self._power_model.is_grid_available(self.hass)

        if self._waiting_for_grid:
            if grid_available is True:
                self._grid_restore_tracker.start_tracking()
                elapsed = self._grid_restore_tracker.get_elapsed()
                if not self._grid_restore_tracker.is_stable(GRID_RESTORE_STABLE_SECONDS):
                    self.logger.info(
                        f"{self.logger.GRID} Grid back - confirming stability "
                        f"({elapsed:.0f}s / {GRID_RESTORE_STABLE_SECONDS}s) before resuming"
                    )
                    return True
                await self._resume_after_grid_restore()
                return True
            # Grid still off, or unknown/unmapped: keep waiting, restart the
            # stability window (an 'unknown' reading never counts as stable).
            self._grid_restore_tracker.reset()
            self.logger.debug("Waiting for grid to return (night session armed)")
            return True

        if grid_available is False:
            sustain = self._get_grid_import_delay()
            self._grid_loss_tracker.start_tracking()
            elapsed = self._grid_loss_tracker.get_elapsed()
            if self._grid_loss_tracker.is_stable(sustain):
                reason = (
                    "Grid lost (grid_available = off) - pausing grid mode to "
                    "preserve home battery until the grid returns"
                )
                self.logger.warning(
                    f"{self.logger.GRID} {self.logger.STOP} {reason} "
                    f"(sustained {elapsed:.0f}s)"
                )
                if await self._stop_charger_with_control(reason):
                    self._waiting_for_grid = True
                    self._grid_loss_tracker.reset()
                    self._grid_restore_tracker.reset()
                    self._grid_drawing_low_since = None
                    await self._mobile_notifier.clear_ev_charging_live_activity()
                    await self._emit_diagnostic(
                        event="grid_loss_paused",
                        result="waiting",
                        reason_code=STOP_REASON_GRID_LOSS,
                        reason_detail=reason,
                        raw_values={"sustained_s": round(elapsed)},
                        severity="warning",
                    )
                return True
            self.logger.warning(
                f"{self.logger.GRID} Grid reported unavailable (grid_available = off) "
                f"- confirming for {sustain}s ({elapsed:.0f}s elapsed)"
            )
            return False

        # Grid present (True) or unknown/unmapped (None) → clear debounce.
        self._grid_loss_tracker.reset()
        return False

    async def _resume_after_grid_restore(self) -> None:
        """Restart grid-mode charging once the grid is stably back (#66)."""
        if await self._is_session_ev_target_reached():
            self.logger.info("Grid restored but EV target already reached - completing session")
            self._waiting_for_grid = False
            await self._complete_night_charge(STOP_REASON_EV_TARGET, terminal=True)
            return

        amperage = self._get_night_charge_amperage()
        reason = "Night charge - Grid restored"
        if not await self._acquire_control("turn_on", reason):
            self.logger.warning("Grid restored but coordinator denied the restart - still waiting")
            return
        result = await self._start_charger_with_retry(amperage, reason)
        if not self._operation_succeeded(result):
            self.logger.warning("Grid restored but charger restart failed - will retry next tick")
            self._grid_restore_tracker.reset()
            return

        self.logger.success(
            f"{self.logger.GRID} Grid stable for {GRID_RESTORE_STABLE_SECONDS}s - "
            f"grid-mode charging resumed at {amperage}A"
        )
        self._waiting_for_grid = False
        self._grid_restore_tracker.reset()
        # Fresh draw debounce + startup ramp grace for the resumed session.
        self._grid_drawing_low_since = None
        self._grid_session_start = dt_util.now()
        await self._emit_diagnostic(
            event="grid_restored_resumed",
            result="started",
            reason_code="command_executed",
            reason_detail=reason,
            raw_values={"amperage": amperage},
        )

    @callback
    async def _async_monitor_grid_charge(self, now) -> None:
        """
        Monitor grid charge and enforce stop conditions (runs every 15 seconds).

        New in v1.3.17: GRID mode now has monitoring loop to check:
        - Sunrise termination
        - EV target SOC reached
        - Charger status validation
        """
        # Only monitor if grid mode is active
        if not self.is_active() or self._active_mode != NIGHT_CHARGE_MODE_GRID:
            return

        if self._boost_charge and self._boost_charge.is_active():
            return

        if not await self._ensure_control("grid_monitor"):
            return

        current_time = dt_util.now()
        self.logger.separator()
        self.logger.info(f"{self.logger.GRID} Grid monitoring at {current_time.strftime('%H:%M:%S')}")

        # Check 0: Car ready deadline / sunrise (v1.3.18)
        should_stop, reason = await self._should_stop_for_deadline(current_time)
        if should_stop:
            self.logger.info(f"{self.logger.CALENDAR} Stop condition: {reason}")
            if await self._stop_charger_with_control(reason):
                await self._complete_night_charge(STOP_REASON_DEADLINE_OR_TARGET, terminal=True)
            return

        # Check 0.5 (v2.6.0, issue #36): grid availability. On hybrid
        # 'Battery First'/UPS inverters a grid outage is invisible to the
        # integration (PV/consumption/SOC/battery-power sensors all keep
        # reporting), so grid mode would keep draining the HOME battery during
        # the outage. When the optional grid_available binary_sensor reads OFF
        # (debounced for the grid-import delay), stop — terminal, because grid
        # mode has nothing to draw from. Fail-safe: is_grid_available() returns
        # None when the sensor is unmapped OR unavailable/unknown → no action
        # (a boot-time 'unavailable' never spuriously kills the session).
        #
        # v2.15.0 (issue #66): the stop is NO LONGER terminal. A grid outage is
        # transient by nature; latching completed_today forfeited the whole
        # night on a single 3-minute flap. The charger is stopped, ownership is
        # kept (Solar Surplus / Smart Blocker stay out), and the session waits
        # for the grid — still bound to its night window, because Check 0
        # (deadline / sunrise / target) above keeps running every tick.
        if await self._handle_grid_availability(current_time):
            return

        # Check 1: EV target SOC reached
        ev_target_reached = await self._is_session_ev_target_reached()
        ev_soc = await self.priority_balancer.get_ev_current_soc()
        ev_target = self._get_session_ev_target()

        self.logger.sensor_value(f"{self.logger.EV} EV Battery SOC", ev_soc, "%")
        self.logger.sensor_value("   Target", ev_target, "%")

        if ev_target_reached:
            self.logger.success(f"{self.logger.SUCCESS} EV target reached!")
            self.logger.info(f"   Current: {ev_soc}% >= Target: {ev_target}%")
            self.logger.warning("Target hard cap enforced [night_smart_charge:grid_monitor]")
            await self._stop_charger_with_control(
                f"Target hard cap enforced (Night Smart Charge grid): {ev_soc}% >= {ev_target}%"
            )
            await self._complete_night_charge(STOP_REASON_EV_TARGET, terminal=True)
            return

        self.logger.info(f"   {self.logger.ACTION} EV below target ({ev_soc}% < {ev_target}%) - continuing charge")
        await self._mobile_notifier.send_ev_charging_live_activity(
            mode=LIVE_ACTIVITY_MODE_NIGHT_GRID,
            amperage=self._get_night_charge_amperage(),
            ev_soc=ev_soc,
            target_soc=ev_target,
        )

        # Check 1.5 (v2.4.0, issue #33): home-battery masking protection.
        # On hybrid 'Battery First' inverters (Deye/Sunsynk/Solis), grid mode
        # can silently drain the home battery instead of the grid: the inverter
        # covers the EV load from the battery (grid_import ~ 0) until it reaches
        # its own internal min SOC, bypassing evsc_home_battery_min_soc. Make
        # that floor effective in grid mode too — but ONLY when a battery-power
        # sensor is mapped (read_battery_discharge != None). No sensor → no-op,
        # byte-for-byte v2.3.x. Orthogonal to Hybrid Inverter Mode's masking
        # check (daytime, lower priority); they never run concurrently here.
        if self._has_home_battery:
            discharge = self._power_model.read_battery_discharge(self.hass)
            if discharge is None:
                # No battery-power sensor mapped → feature off.
                self._grid_battery_masking_tracker.reset()
            else:
                grid_import = self._power_model.read_grid_import(self.hass)
                # get_home_current_soc() returns the sentinel 100.0 on an
                # unavailable/unknown SOC sensor → home_soc <= home_min is False
                # → fail-safe (a sensor fault never triggers a spurious stop).
                home_soc = await self.priority_balancer.get_home_current_soc()
                home_min = self._get_home_battery_min_soc()
                threshold = self._get_grid_import_threshold()
                sustain = self._get_grid_import_delay()
                # Masking signature: battery discharging meaningfully AND grid
                # near zero (so the EV's energy is NOT really from the grid) AND
                # the home battery already at/below its protection floor. The
                # grid_import guard avoids stopping when the EV genuinely charges
                # from the grid while the battery serves house loads separately.
                masking = (
                    discharge > threshold
                    and grid_import < threshold
                    and home_soc <= home_min
                )
                if masking and self._get_car_ready_for_today():
                    # v2.17.0: car_ready ON → never stop for the home battery
                    # minimum. The EV MUST reach its target by the car-ready
                    # deadline; the inverter's own floor ends the drain. This
                    # check forfeited the night of 2026-12-05 (stopped 50 s
                    # after start, EV left at ~43% vs 70%).
                    self._grid_battery_masking_tracker.start_tracking()
                    if self._grid_battery_masking_tracker.is_stable(sustain):
                        self.logger.warning(
                            f"{self.logger.HOME} Home battery masking in grid mode "
                            f"(discharge {discharge:.0f}W, grid {grid_import:.0f}W, "
                            f"SOC {home_soc}% <= {home_min}%) but car_ready is ON - "
                            "minimum ignored, charging continues"
                        )
                        await self._notify_home_battery_override(home_soc, home_min)
                        self._grid_battery_masking_tracker.reset()
                elif masking:
                    self._grid_battery_masking_tracker.start_tracking()
                    elapsed = self._grid_battery_masking_tracker.get_elapsed()
                    if self._grid_battery_masking_tracker.is_stable(sustain):
                        reason = (
                            f"Home battery masking in grid mode: discharge "
                            f"{discharge:.0f}W, grid {grid_import:.0f}W, "
                            f"SOC {home_soc}% <= {home_min}%"
                        )
                        self.logger.warning(
                            f"{self.logger.HOME} {self.logger.STOP} {reason} "
                            f"(sustained {elapsed:.0f}s) - stopping grid mode"
                        )
                        if await self._stop_charger_with_control(reason):
                            await self._complete_night_charge(
                                STOP_REASON_HOME_BATTERY_MIN, terminal=True
                            )
                        return
                    self.logger.info(
                        f"{self.logger.HOME} Home battery masking "
                        f"(discharge {discharge:.0f}W, grid {grid_import:.0f}W, "
                        f"SOC {home_soc}% <= {home_min}%) sustained {elapsed:.0f}s "
                        f"(need {sustain}s) - waiting"
                    )
                else:
                    self._grid_battery_masking_tracker.reset()

        # Check 2: Validate the charger is still actually charging.
        #   (a) Lifecycle stop — an explicit unplugged / charge-complete status
        #       ends the session immediately.
        #   (b) Draw check — measured power below the floor, sustained, ends it
        #       in ANY status (v2.18.1, issue #77: 'charger_wait' used to be
        #       exempt, so an empty wallbox reporting it ran until the deadline).
        # Without a readable power sensor the status is the only signal, and
        # 'charger_wait' or an unavailable status also stop (v2.1.x). Statuses
        # are matched as a tolerant blocklist (v2.9.0): brand strings such as
        # "charging" never end a session. With no status sensor mapped there is
        # nothing to judge, so it never stops the session (v2.18.1).
        charger_status = (
            state_helper.get_state(self.hass, self._charger_status)
            if self._charger_status
            else None
        )
        measured = self._read_charging_power()
        not_charging = is_disconnected_status(charger_status) or is_charge_complete_status(
            charger_status
        )
        if measured is None and self._charger_status:
            not_charging = (
                not_charging
                or not charger_status
                or charger_status in ("unknown", "unavailable", CHARGER_STATUS_WAIT)
            )
        if not_charging:
            await self._end_session_not_charging(
                f"Charger no longer charging (status: {charger_status})"
            )
            return
        if await self._end_session_if_not_drawing(current_time, measured):
            return

        self.logger.info("Monitoring will continue...")
        self.logger.separator()

    # ========== GRID CHARGE MODE ==========

    def _grid_start_blocked(self) -> bool:
        """v2.16.3 (#69): hold a grid-mode start while the grid is absent.

        Blocks while grid_available is explicitly OFF, then until it has read
        ON for GRID_RESTORE_STABLE_SECONDS. Unmapped sensor -> never blocks.
        """
        grid_available = self._power_model.is_grid_available(self.hass)
        if grid_available is False:
            self._start_grid_hold = True
            self._start_grid_tracker.reset()
            return True
        if self._start_grid_hold:
            if grid_available is True:
                self._start_grid_tracker.start_tracking()
                if self._start_grid_tracker.is_stable(GRID_RESTORE_STABLE_SECONDS):
                    self._start_grid_hold = False
                    self._start_grid_tracker.reset()
                    return False
            else:
                self._start_grid_tracker.reset()
            return True
        return False

    async def _start_grid_charge(self, pv_forecast: float) -> None:
        """Start charging from grid at configured amperage."""
        if self._grid_start_blocked():
            self.logger.warning(
                f"{self.logger.GRID} Grid absent or not yet stable - "
                "night grid charge start held"
            )
            return

        self.logger.separator()
        self.logger.start(f"{self.logger.GRID} Grid charge mode")

        amperage = self._get_night_charge_amperage()
        ev_target = self._get_session_ev_target()
        threshold = self._get_solar_threshold()

        self.logger.info(f"   Charger amperage: {amperage}A")
        self.logger.info(f"   EV target SOC: {ev_target}%")

        if not await self._acquire_control("turn_on", "Night charge - Grid mode"):
            self.logger.warning("Night Smart Charge grid start blocked by coordinator")
            self.logger.separator()
            return

        # Start charger with exception handling and state cleanup (v1.3.21, v1.6.1 retry)
        try:
            # Set internal state BEFORE starting charger to prevent race condition with Smart Blocker
            # The Smart Blocker listens to the switch turn_on event, so we must be "active" before that happens.
            self._night_charge_active = True
            self._active_mode = NIGHT_CHARGE_MODE_GRID

            # Calculate and save energy forecast (non-blocking) (v1.4.8+)
            await self._calculate_and_save_energy_forecast(NIGHT_CHARGE_MODE_GRID)

            # v1.6.1: Start charger with retry logic - check OperationResult
            result = await self._start_charger_with_retry(
                amperage, "Night charge - Grid mode"
            )

            if not result or not result.success:
                raise RuntimeError(
                    f"Failed to start charger after "
                    f"{NIGHT_CHARGE_START_MAX_RETRIES} attempts: "
                    f"{result.error_message if result else 'unknown error'}"
                )

            await self._emit_diagnostic(
                event="grid_charge_started",
                result="started",
                reason_code="command_executed",
                reason_detail="Grid mode charging started",
                raw_values={
                    "amperage": amperage,
                    "ev_target": ev_target,
                    "pv_forecast": pv_forecast,
                    "threshold": threshold,
                },
            )

            # v2.17.0: warn once if the EV cannot reach the target by the deadline.
            await self._check_deadline_feasibility(amperage)

            # v1.6.1: Send notification ONLY after confirmed charger start
            try:
                current_time = dt_util.now()
                scheduled_time = self._get_night_charge_time()
                self.logger.info(f"📱 Preparing to send GRID mode notification at {current_time.strftime('%H:%M:%S')}")
                self.logger.info(f"   Window check: scheduled_time={scheduled_time}, current={current_time.strftime('%H:%M')}")

                reason = (
                    f"Insufficient solar forecast ({pv_forecast:.1f} kWh < {threshold} kWh)"
                )
                await self._mobile_notifier.send_night_charge_notification(
                    mode=NIGHT_CHARGE_MODE_GRID,
                    reason=reason,
                    amperage=amperage,
                    forecast=pv_forecast
                )
                await self._mobile_notifier.send_ev_charging_live_activity(
                    mode=LIVE_ACTIVITY_MODE_NIGHT_GRID,
                    amperage=amperage,
                    target_soc=ev_target,
                    force=True,
                )
            except Exception as ex:
                self.logger.warning(f"Notification logging failed (non-critical): {ex}")

            # Start continuous grid monitoring (v1.3.17 - NEW)
            if self._grid_monitor_unsub:
                self._grid_monitor_unsub()  # Cancel existing monitor if any

            # v2.2.0: fresh session → clear any stale low-draw debounce clock and
            # stamp the session start for the startup ramp grace.
            self._grid_drawing_low_since = None
            self._grid_session_start = dt_util.now()
            self._session_has_drawn = False
            # v2.4.0 (issue #33): fresh session → clear the home-battery masking
            # debounce so a leftover _stable_since can't fire on the first tick.
            self._grid_battery_masking_tracker.reset()
            # v2.6.0 (issue #36): same for the grid-loss debounce.
            self._grid_loss_tracker.reset()
            # v2.15.0 (issue #66): a fresh session never starts "waiting".
            self._waiting_for_grid = False
            self._grid_restore_tracker.reset()
            # v2.3.0 (issue #32): start each session with a clean PV-handoff debounce
            # and stamp the session start for the handoff hard-cap anchor.
            self._pv_handoff_tracker.reset()
            self._night_session_start = dt_util.now()
            self._grid_monitor_unsub = async_track_time_interval(
                self.hass,
                self._async_monitor_grid_charge,
                timedelta(seconds=15),
            )

            self.logger.success("Grid charge started successfully")
            self.logger.info("Monitoring: Continuous (every 15 seconds)")
            self.logger.info("Will stop when:")
            self.logger.info(f"  1. EV reaches target SOC ({ev_target}%)")
            self.logger.info("  2. Sunrise occurs")
            self.logger.info("Grid import detection is disabled for night charging")
            self.logger.separator()

        except Exception as ex:
            # Critical failure during grid charge start - cleanup state (v1.3.21)
            self.logger.error(f"Failed to start grid charge: {ex}")

            # Cleanup internal state
            self._night_charge_active = False
            self._active_mode = NIGHT_CHARGE_MODE_IDLE

            # Cancel any monitoring timers
            if self._grid_monitor_unsub:
                self._grid_monitor_unsub()
                self._grid_monitor_unsub = None

            self._release_control(f"Grid start failed: {ex}")
            self.logger.error("Grid charge start aborted - state cleaned up")
            self.logger.separator()
            raise  # Re-raise to allow caller to handle

    # ========== DYNAMIC AMPERAGE MANAGEMENT (v1.3.23) ==========

    async def _handle_dynamic_amperage(self) -> None:
        """
        Handle dynamic amperage adjustments during BATTERY mode.

        Logic:
        1. Check grid import (reduce if importing from grid)
        2. Check recovery conditions (increase if stable and below target)

        Uses ChargerController convenience methods:
        - adjust_for_grid_import() - Gradual reduction
        - recover_to_target() - Gradual recovery
        """
        # Get current amperage
        if not await self._ensure_control("dynamic_amperage"):
            return

        current_amps = await self.charger_controller.get_current_amperage()
        if current_amps is None:
            self.logger.warning("Cannot read current amperage, skipping dynamic adjustment")
            return

        # Get configuration
        target_amps = self._get_night_charge_amperage()
        grid_threshold = self._get_grid_import_threshold()
        grid_delay = self._get_grid_import_delay()

        # Read grid import (v2.0.0: sums all phases in three-phase mode)
        grid_import = self._power_model.read_grid_import(self.hass)

        self.logger.info(f"{self.logger.CHARGER} Dynamic amperage check:")
        self.logger.info(f"   Current: {current_amps}A, Target: {target_amps}A")
        self.logger.info(f"   Grid import: {grid_import:.0f}W (threshold: {grid_threshold:.0f}W)")

        # STEP 1: Check grid import protection (REDUCTION)
        should_reduce = GridImportProtection.should_reduce(
            grid_import=grid_import,
            threshold=grid_threshold,
            delay_seconds=grid_delay,
            last_trigger_time=self._grid_import_trigger_time,
        )

        if should_reduce:
            # First detection or delay elapsed
            if self._grid_import_trigger_time is None:
                # First detection - start tracking
                self._grid_import_trigger_time = dt_util.now()
                self.logger.warning(
                    f"{self.logger.ALERT} Grid import detected: {grid_import:.0f}W > {grid_threshold:.0f}W"
                )
                self.logger.info(f"   Waiting {grid_delay}s before reducing amperage...")
                self._recovery_tracker.reset()  # Reset recovery tracker
                return

            # Delay elapsed - reduce amperage
            self.logger.warning(
                f"{self.logger.ALERT} Grid import persistent: {grid_import:.0f}W > {grid_threshold:.0f}W "
                f"({grid_delay}s elapsed)"
            )

            car_ready_today = self._get_car_ready_for_today()
            if not car_ready_today:
                self.logger.warning(
                    "   Car ready is OFF - stopping session to avoid importing from public grid"
                )
                self._grid_import_trigger_time = None
                self._recovery_tracker.reset()

                if await self._stop_charger_with_control(
                    f"Grid import detected with car_ready OFF ({grid_import:.0f}W > {grid_threshold:.0f}W)"
                ):
                    await self._complete_night_charge(
                        STOP_REASON_GRID_IMPORT_CAR_NOT_READY,
                        terminal=True,
                    )
                else:
                    self.logger.error(
                        "Failed to stop charger after persistent grid import with car_ready OFF"
                    )
                return

            # v2.17.0: with car_ready ON, grid-import protection may reduce the
            # amperage but must never stop the charger — at the minimum level
            # adjust_for_grid_import() would stop it (next level down is 0).
            levels = self._power_model.amp_levels
            if AmperageCalculator.get_next_level_down(current_amps, levels) == 0:
                self.logger.warning(
                    f"   Car ready is ON - already at the minimum amperage "
                    f"({current_amps}A), keeping the charger running despite grid import"
                )
                self._grid_import_trigger_time = None
                self._recovery_tracker.reset()
                return

            result = await self._adjust_for_grid_import_with_control(
                reason=f"Grid import protection ({grid_import:.0f}W > {grid_threshold:.0f}W)"
            )

            if result and result.success:
                self.logger.success(f"Amperage reduced: {current_amps}A → {result.amperage}A")
                # v2.18.1: the decrease may stop and restart the charger; give a
                # car that was charging a new ramp grace.
                self._grid_drawing_low_since = None
                if self._session_has_drawn:
                    self._grid_session_start = dt_util.now()
                self._grid_import_trigger_time = None  # Reset for next detection
                self._recovery_tracker.reset()  # Reset recovery tracker
            elif result is not None:
                self.logger.error(f"Failed to reduce amperage: {result.error_message}")

            return

        # Grid import normal - reset trigger
        if self._grid_import_trigger_time is not None:
            self.logger.info(f"   Grid import cleared (was above threshold)")
            self._grid_import_trigger_time = None

        # STEP 2: Check recovery conditions (INCREASE)
        if current_amps >= target_amps:
            # Already at target
            self.logger.info(f"   At target amperage ({current_amps}A)")
            self._recovery_tracker.reset()
            return

        # Check if conditions allow recovery
        can_recover = GridImportProtection.should_recover(
            grid_import=grid_import,
            threshold=grid_threshold,
            hysteresis_factor=0.5,  # Recover at 50% of threshold
        )

        if not can_recover:
            recovery_threshold = grid_threshold * 0.5
            self.logger.info(
                f"   Cannot recover yet: grid {grid_import:.0f}W >= {recovery_threshold:.0f}W "
                f"(50% threshold)"
            )
            self._recovery_tracker.reset()
            return

        # Conditions good - track stability (60s required)
        self._recovery_tracker.start_tracking()
        elapsed = self._recovery_tracker.get_elapsed()

        if not self._recovery_tracker.is_stable(60):
            self.logger.info(
                f"   Recovery conditions stable for {elapsed:.0f}s (need 60s for cloud protection)"
            )
            return

        # Stable for 60s - recover one level
        self.logger.info(
            f"{self.logger.SUCCESS} Conditions stable for 60s, recovering amperage..."
        )

        result = await self._recover_to_target_with_control(
            target_amps,
            reason=f"Conditions improved (grid {grid_import:.0f}W, stable 60s)"
        )

        if result and result.success:
            self.logger.success(
                f"Amperage recovered: {current_amps}A → {result.amperage}A (target {target_amps}A)"
            )
            self._recovery_tracker.reset()  # Reset for next recovery cycle
        elif result is not None:
            self.logger.error(f"Failed to recover amperage: {result.error_message}")

    # ========== SESSION COMPLETION ==========

    def _is_terminal_stop_reason(self, stop_reason: str) -> bool:
        """Return True when a stop reason should lock the day as completed."""
        terminal_reasons = {
            STOP_REASON_DEADLINE_OR_TARGET,
            STOP_REASON_HOME_BATTERY_MIN,
            STOP_REASON_EV_TARGET,
            STOP_REASON_CHARGER_NOT_CHARGING,
            STOP_REASON_GRID_FALLBACK_FAILED,
            STOP_REASON_GRID_IMPORT_CAR_NOT_READY,
            STOP_REASON_GRID_LOSS,  # v2.6.0 (issue #36)
        }
        non_terminal_reasons = {
            STOP_REASON_BOOST_PREEMPTED,
        }

        if stop_reason in terminal_reasons:
            return True
        if stop_reason in non_terminal_reasons:
            return False

        # Safety default: unknown reason is treated as terminal.
        self.logger.warning(f"Unknown stop reason '{stop_reason}' - defaulting to terminal completion")
        return True

    async def _complete_night_charge(self, stop_reason: str, terminal: bool | None = None) -> None:
        """Complete night charge and clean up session state."""
        if terminal is None:
            terminal = self._is_terminal_stop_reason(stop_reason)

        self.logger.separator()
        self.logger.info(f"{self.logger.SUCCESS} Completing night charge session")
        self.logger.info(f"   Stop reason: {stop_reason}")
        self.logger.info(f"   Terminal completion: {terminal}")
        await self._mobile_notifier.clear_ev_charging_live_activity()
        await self._emit_diagnostic(
            event="night_charge_completed",
            result="completed" if terminal else "reset",
            reason_code=stop_reason,
            reason_detail=stop_reason,
            raw_values={
                "terminal": terminal,
                "previous_mode": self._active_mode,
                "session_state": self._session_state,
            },
            severity="warning" if stop_reason in (STOP_REASON_HOME_BATTERY_MIN, STOP_REASON_GRID_IMPORT_CAR_NOT_READY, STOP_REASON_GRID_LOSS) else "info",
        )

        # Stop battery monitoring if active
        if self._battery_monitor_unsub:
            self._battery_monitor_unsub()
            self._battery_monitor_unsub = None
            self.logger.info("Battery monitoring stopped")

        # Stop grid monitoring if active (v1.3.17)
        if self._grid_monitor_unsub:
            self._grid_monitor_unsub()
            self._grid_monitor_unsub = None
            self.logger.info("Grid monitoring stopped")

        # v2.3.0 (issue #32): clear the PV-handoff debounce so a leftover
        # _stable_since can't make the next session's first check fire instantly.
        # Placed before the boost-preempt early return so both exit paths reset it.
        self._pv_handoff_tracker.reset()
        # v2.4.0 (issue #33): same hygiene for the home-battery masking debounce.
        self._grid_battery_masking_tracker.reset()
        # v2.6.0 (issue #36): same hygiene for the grid-loss debounce.
        self._grid_loss_tracker.reset()
        # v2.15.0 (issue #66): the waiting-for-grid pause ends with its session.
        self._waiting_for_grid = False
        self._grid_restore_tracker.reset()
        # v2.14.0 (issue #63): the session start anchors the car-ready deadline
        # and the PV-handoff hard-cap; never let it outlive its session.
        self._night_session_start = None
        # v2.17.0: per-session notification flags end with their session.
        self._home_override_notified = False
        self._deadline_risk_notified = False

        # Boost Charge can preempt Night Smart Charge while a monitor callback is already
        # running. In that race, this cleanup must not mark the night session as completed
        # or enable cooldown, otherwise Solar Surplus will be skipped after Boost ends.
        if self._boost_charge and self._boost_charge.is_active():
            previous_mode = self._active_mode
            self._night_charge_active = False
            self._active_mode = NIGHT_CHARGE_MODE_IDLE
            self._session_state = "ready"
            self._release_control(STOP_REASON_BOOST_PREEMPTED)
            self.logger.info("Boost Charge override detected during completion - clearing state without cooldown")
            self.logger.info(f"   Previous mode: {previous_mode}")
            self.logger.separator()
            return

        # Reset state flags
        previous_mode = self._active_mode
        self._night_charge_active = False
        self._active_mode = NIGHT_CHARGE_MODE_IDLE

        if terminal:
            # Track completion time for cooldown only on terminal stop reasons.
            self._last_completion_time = dt_util.now()
            self._last_completion_date = self._last_completion_time.date()
            self.logger.info(f"Completion time recorded: {self._last_completion_time.strftime('%H:%M:%S')}")

            self._session_state = "completed_today"
            self.logger.info(f"Session state: {self._session_state}")

            self.logger.success("Session completed (terminal)")
            self.logger.info(f"   Previous mode: {previous_mode}")
            self.logger.info(f"   Completion date: {self._last_completion_date}")
            self.logger.info("   1-hour cooldown period active")
            self.logger.info("   Will not re-activate today")
            self.logger.info("   Smart Blocker will resume normal operation")
        else:
            self._session_state = "ready"
            self._last_completion_time = None
            self._last_completion_date = None
            self.logger.success("Session completed (non-terminal)")
            self.logger.info(f"   Previous mode: {previous_mode}")
            self.logger.info("   State reset to ready (no daily lock)")
        self._release_control(stop_reason)
        self.logger.separator()

    async def _emergency_charge_with_defaults(self) -> None:
        """
        Emergency charging mode when car_ready=True and sensors unavailable (v1.4.10).

        Uses safe defaults and bypasses normal validation to GUARANTEE charging.

        This is triggered when:
        - car_ready=True (car needed for morning)
        - Critical sensors unavailable
        - We MUST charge regardless of sensor issues
        """
        self.logger.separator()
        self.logger.warning(f"{self.logger.ALERT} 🚨 EMERGENCY CHARGE MODE ACTIVATED 🚨")
        self.logger.warning("car_ready=True - Charging MUST proceed despite sensor issues")
        self.logger.separator()

        # Get amperage from config (with fallback)
        amperage = self._get_night_charge_amperage()
        if not amperage or amperage < 6:
            amperage = 16  # Safe default
            self.logger.warning(f"Using default amperage: {amperage}A")

        # Determine mode: prefer BATTERY if forecast good, else GRID
        pv_forecast = 0.0
        try:
            pv_forecast = await self._get_pv_forecast()
            solar_threshold = self._get_solar_threshold()

            # v1.7.0: BATTERY mode requires a configured home battery
            if (
                self._has_home_battery
                and pv_forecast
                and solar_threshold
                and pv_forecast >= solar_threshold
            ):
                self.logger.info(
                    f"PV forecast sufficient ({pv_forecast} >= {solar_threshold} kWh) - "
                    f"attempting BATTERY mode"
                )
                mode = NIGHT_CHARGE_MODE_BATTERY
            else:
                self.logger.info(
                    f"PV forecast insufficient or unavailable - using GRID mode"
                )
                mode = NIGHT_CHARGE_MODE_GRID
        except Exception as ex:
            self.logger.warning(f"Could not determine PV forecast: {ex} - defaulting to GRID mode")
            mode = NIGHT_CHARGE_MODE_GRID

        # Start charging with determined mode
        try:
            if mode == NIGHT_CHARGE_MODE_BATTERY:
                await self._start_battery_charge(pv_forecast)
            else:
                await self._start_grid_charge(pv_forecast)

            self.logger.success("Emergency charge started successfully")
        except Exception as ex:
            self.logger.error(f"Emergency charge failed: {ex}")
            # Try GRID mode as last resort if BATTERY failed
            if mode == NIGHT_CHARGE_MODE_BATTERY:
                self.logger.warning("Retrying with GRID mode as fallback")
                try:
                    await self._start_grid_charge(pv_forecast)
                    self.logger.success("Emergency charge started (GRID fallback)")
                except Exception as ex2:
                    self.logger.error(f"GRID fallback also failed: {ex2}")
                    raise

    # ========== HELPER METHODS ==========

    async def _start_charger_with_retry(self, amperage: int, reason: str):
        """
        Start charger with retry logic and exponential backoff (v1.6.1).

        Attempts to start the charger up to NIGHT_CHARGE_START_MAX_RETRIES
        times with increasing delays between attempts.

        Args:
            amperage: Target charging amperage
            reason: Reason string for logging

        Returns:
            OperationResult from the last attempt
        """
        result = None
        for attempt in range(NIGHT_CHARGE_START_MAX_RETRIES):
            result = await self.charger_controller.start_charger(
                amperage, reason
            )
            if result.success:
                if attempt > 0:
                    self.logger.success(
                        f"Charger started on attempt "
                        f"{attempt + 1}/{NIGHT_CHARGE_START_MAX_RETRIES}"
                    )
                return result

            # Last attempt failed - don't sleep, just return
            if attempt >= NIGHT_CHARGE_START_MAX_RETRIES - 1:
                break

            delay = NIGHT_CHARGE_START_RETRY_DELAYS[attempt]
            self.logger.warning(
                f"{self.logger.ALERT} Charger start attempt "
                f"{attempt + 1}/{NIGHT_CHARGE_START_MAX_RETRIES} failed: "
                f"{result.error_message} - Retrying in {delay}s"
            )
            await asyncio.sleep(delay)

        self.logger.error(
            f"All {NIGHT_CHARGE_START_MAX_RETRIES} charger start attempts "
            f"failed. Last error: {result.error_message if result else 'N/A'}"
        )
        return result

    async def _get_pv_forecast(self) -> float:
        """Get PV forecast value from configured entity."""
        if not self._pv_forecast_entity:
            self.logger.warning("No PV forecast entity configured - fallback to 0 kWh")
            return 0.0

        pv_state = state_helper.get_state(self.hass, self._pv_forecast_entity)

        if not pv_state or pv_state in ["unknown", "unavailable"]:
            self.logger.warning("PV forecast entity unavailable - fallback to 0 kWh")
            return 0.0

        try:
            value = float(pv_state)
            self.logger.debug(f"PV forecast retrieved: {value} kWh")
            return value
        except (ValueError, TypeError):
            self.logger.error(f"PV forecast invalid value: {pv_state} - fallback to 0 kWh")
            return 0.0

    def _get_solar_threshold(self) -> float:
        """Get solar forecast threshold."""
        return state_helper.get_float(
            self.hass,
            self._solar_forecast_threshold_entity,
            20.0
        )

    def _get_night_charge_amperage(self) -> int:
        """Get configured night charge amperage."""
        return state_helper.get_int(
            self.hass,
            self._night_charge_amperage_entity,
            16
        )

    def _get_night_charge_time(self) -> str:
        """Get configured night charge start time.

        Returns:
            Time string (HH:MM:SS format) or fallback message
        """
        if not self._night_charge_time_entity:
            return "Not configured"

        time_state = state_helper.get_state(self.hass, self._night_charge_time_entity)

        if not time_state or time_state in ("unknown", "unavailable"):
            return "Unavailable"

        return time_state

    def _is_preserve_home_battery_enabled(self) -> bool:
        """Return True when overnight charging should be skipped to protect the home battery."""
        # v1.7.0: no home battery → preserve flag is meaningless, always False
        if not self._has_home_battery:
            return False
        return state_helper.get_bool(
            self.hass,
            self._preserve_home_battery_entity,
            default=False,
        )

    def _get_home_battery_min_soc(self) -> float:
        """Get home battery minimum SOC."""
        # v1.7.0: in PV-only mode the helper entity does not exist; return 0.0
        # so that the diagnostic snapshot reads cleanly and any residual
        # `home_soc <= home_min_soc` check would still be False (sentinel 100 > 0).
        if not self._has_home_battery:
            return 0.0
        return state_helper.get_float(
            self.hass,
            self._home_battery_min_soc_entity,
            20.0
        )

    def _get_grid_import_threshold(self) -> float:
        """Get grid import threshold (v1.3.23)."""
        return state_helper.get_float(
            self.hass,
            self._grid_import_threshold_entity,
            50.0
        )

    def _get_night_pv_handoff_threshold(self) -> float:
        """Get the PV-production handoff threshold in watts (v2.3.0, issue #32).

        0 (default) disables the feature → legacy astronomical-sunrise stop.
        """
        return state_helper.get_float(
            self.hass,
            self._night_pv_handoff_threshold_entity,
            0.0
        )

    def _get_grid_import_delay(self) -> int:
        """Get grid import protection delay in seconds (v1.3.23)."""
        return state_helper.get_int(
            self.hass,
            self._grid_import_delay_entity,
            30
        )

    def _get_scheduled_time_for_today(self, now: datetime, time_str: str) -> datetime:
        """
        Get scheduled time for TODAY (not next occurrence).

        This is the correct function for window checks, which need to know
        if we're past the scheduled time TODAY, not when the next occurrence will be.

        Args:
            now: Current datetime
            time_str: Time string in "HH:MM:SS" format

        Returns:
            Datetime for TODAY at the scheduled time

        Example:
            At 01:00:33 with scheduled time "01:00:00":
            - Returns: 2025-11-20 01:00:00 (TODAY)
            - NOT: 2025-11-21 01:00:00 (tomorrow)
        """
        return TimeParsingService.time_string_to_datetime(time_str, now)

    def _resolve_night_window_start(self, now: datetime, time_str: str) -> datetime:
        """Return the scheduled start of the night window ``now`` belongs to (#66).

        Today's occurrence, unless ``now`` is before it and yesterday's
        occurrence still opens a night that has not reached its sunrise yet.
        A 01:00 window at 00:30 keeps today's 01:00 (yesterday's night already
        ended at yesterday's sunrise); a 23:15 window at 01:30 resolves to
        yesterday 23:15.
        """
        scheduled = self._get_scheduled_time_for_today(now, time_str)
        grace_start = scheduled - timedelta(minutes=ACTIVATION_GRACE_BEFORE_MINUTES)
        if now < grace_start:
            previous = scheduled - timedelta(days=1)
            sunrise = self._astral_service.get_next_sunrise_after(previous)
            if sunrise:
                # v2.17.0: car_ready ON keeps yesterday's night open until the
                # car-ready deadline (e.g. a 23:15 window at 08:00, deadline 09:30).
                sunrise = self._extend_window_end_for_car_ready(sunrise, previous)
            if sunrise and now < sunrise:
                return previous
        return scheduled

    def _completion_in_current_night(self, now: datetime) -> bool | None:
        """True when the last terminal stop happened in the night still running.

        Keeps the completed_today latch across midnight for evening windows
        (a 23:50 EV-target stop must not re-arm at 00:00) and releases it for
        the next night (a 06:50 deadline stop must not block tonight's 23:13
        window). Returns None when it cannot tell (no completion time, time
        entity unavailable) — the caller then falls back to the date rule.
        """
        if self._last_completion_time is None or not self._night_charge_time_entity:
            return None
        time_state = state_helper.get_state(self.hass, self._night_charge_time_entity)
        if not time_state or time_state in ("unknown", "unavailable"):
            return None
        try:
            start = self._resolve_night_window_start(now, time_state)
        except (ValueError, TypeError, IndexError):
            return None
        grace_start = start - timedelta(minutes=ACTIVATION_GRACE_BEFORE_MINUTES)
        return start <= now and self._last_completion_time >= grace_start

    def _cooldown_expired(self, now: datetime) -> bool:
        """
        Check if cooldown period has expired (v1.4.4).

        Args:
            now: Current datetime

        Returns:
            True if cooldown expired or not active
        """
        if not self._last_completion_time:
            return True

        elapsed = (now - self._last_completion_time).total_seconds()
        return elapsed >= NIGHT_CHARGE_COOLDOWN_SECONDS

    def _get_car_ready_for_today(self) -> bool:
        """
        Get car_ready flag for the session's TARGET day (v1.3.13+).

        v2.17.0: the target day is the day of the car-ready deadline
        (``_get_target_day``), not the calendar day of the evaluation: a
        window opening Saturday 23:00 prepares the car for Sunday, so Sunday's
        flag applies.

        Returns:
            True if car needs to be ready in the morning (use grid as fallback)
            False if car not needed urgently (battery-only overnight, no grid fallback)
        """
        # Use HA timezone-aware clock to avoid day mismatches around midnight.
        # This is critical when night charge starts shortly after 00:00.
        current_day = self._get_target_day().weekday()

        # Get entity for today
        entity_id = self._car_ready_entities.get(current_day)

        if not entity_id:
            # Fallback: weekday=True, weekend=False
            self.logger.warning(
                f"Car ready entity not found for day {current_day}, "
                f"using default (weekday=True, weekend=False)"
            )
            return current_day < 5  # Monday-Friday = True

        # Get switch state
        car_ready = state_helper.get_bool(self.hass, entity_id, default=True)

        day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        day_name = day_names[current_day]
        # v2.17.0: DEBUG, not INFO — the window check now reads the flag every
        # minute all day (issue #40 log-noise rule).
        self.logger.debug(
            f"{self.logger.CALENDAR} Car ready flag for target day {day_name}: {car_ready}"
        )

        return car_ready

    def _get_target_day(self, now: datetime | None = None):
        """Date of the day the car must be ready (v2.17.0).

        The day of the car-ready deadline of the night this check belongs to
        (anchored to the night window opening, midnight-safe since v2.14.0).
        With a 00:01 window evaluated at 01:30 it equals the calendar day; with
        a 23:00 window evaluated Saturday 23:30 it is Sunday.
        """
        return self._get_car_ready_time(now).date()

    def _get_session_ev_target(self) -> int:
        """EV target SOC of the session's target day (v2.17.0)."""
        day_name = _DAY_NAMES_LOWER[self._get_target_day().weekday()]
        return self.priority_balancer.get_ev_target_for_day(day_name)

    async def _is_session_ev_target_reached(self) -> bool:
        """True when the EV reached the TARGET day's EV target (v2.17.0)."""
        ev_soc = await self.priority_balancer.get_ev_current_soc()
        ev_target = self._get_session_ev_target()
        reached = ev_soc >= ev_target
        self.logger.info(
            f"{self.logger.EV} EV target check (target day): "
            f"{ev_soc}% >= {ev_target}% = {reached}"
        )
        return reached

    def _car_ready_deadline_after(self, anchor: datetime) -> datetime:
        """First occurrence of car_ready_time at or after ``anchor`` (v2.17.0)."""
        time_state = state_helper.get_state(self.hass, self._car_ready_time_entity)
        if not time_state or time_state in ("unknown", "unavailable"):
            time_state = DEFAULT_CAR_READY_TIME
        return TimeParsingService.time_string_to_next_occurrence(time_state, anchor)

    def _extend_window_end_for_car_ready(
        self, sunrise: datetime, anchor: datetime
    ) -> datetime:
        """Window end: sunrise, or max(sunrise, car-ready deadline) when car_ready ON.

        v2.17.0: with car_ready ON the EV MUST be ready by the deadline whatever
        time it was plugged in, so the window stays open past sunrise until the
        deadline computed from the same window anchor. car_ready OFF returns
        ``sunrise`` unchanged (v2.16.3 behaviour).
        """
        if not self._get_car_ready_for_today():
            return sunrise
        try:
            deadline = self._car_ready_deadline_after(anchor)
        except (ValueError, TypeError, IndexError):
            return sunrise
        return max(sunrise, deadline)

    def _get_car_ready_time(self, current_time: datetime | None = None) -> datetime:
        """
        Car-ready deadline for the night this check belongs to (v1.3.18+).

        v2.14.0 (issue #63): the deadline used to be built as "today at HH:MM"
        with no date rollover, so a car_ready=ON session evaluated in the
        evening (e.g. started 23:14, deadline 06:50) saw a deadline 16 hours
        in the past and was stopped on the first monitor tick. The deadline is
        now the first occurrence of car_ready_time at or after the opening of
        the night window (see ``_get_night_window_anchor``).
        """
        anchor = self._get_night_window_anchor(current_time or dt_util.now())
        return self._car_ready_deadline_after(anchor)

    def _get_night_window_anchor(self, current_time: datetime) -> datetime:
        """
        Opening time of the night window the given moment belongs to (v2.14.0).

        Reference point: the session start while a session is running (stable
        for its whole life, midnight-safe), otherwise ``current_time``. The
        anchor is the most recent ``night_charge_time`` at or before the
        reference, allowing the activation grace (a session armed at 00:58 for
        a 01:00 window belongs to the 01:00 window, not yesterday's).

        - window 23:13, now 23:14   → today 23:13   (deadline 06:50 = tomorrow)
        - window 23:13, now 07:30   → yesterday 23:13 (deadline 06:50 = today, passed)
        - window 01:00, now 07:30   → today 01:00   (deadline 08:00 = today, ahead)

        Falls back to the reference itself when the window time is unknown.
        """
        reference = current_time
        if self.is_active() and self._night_session_start:
            reference = self._night_session_start

        time_state = None
        if self._night_charge_time_entity:
            time_state = state_helper.get_state(
                self.hass, self._night_charge_time_entity
            )
        if not time_state or time_state in ("unknown", "unavailable"):
            return reference

        try:
            window_start = TimeParsingService.time_string_to_datetime(
                time_state, reference
            )
        except (ValueError, TypeError, IndexError):
            return reference

        grace = timedelta(minutes=ACTIVATION_GRACE_BEFORE_MINUTES)
        if window_start > reference + grace:
            window_start -= timedelta(days=1)
        return window_start

    def _get_pv_handoff_hardcap(self, current_time: datetime) -> datetime:
        """
        Absolute morning hard-cap for the PV-handoff stop (v2.3.0, issue #32).

        The first occurrence of car_ready_time at or after the opening of the
        night window (v2.14.0: shared with the car-ready deadline, issue #63).
        This is midnight-safe and stable for the whole morning:
        - window 01:00 → cap = today 08:00; ``current >= cap`` stays True for
          the rest of the morning (the cap genuinely bounds the draw).
        - window 23:15 → cap = tomorrow 08:00 (~9h away), not the deadline that
          already passed earlier today.

        Anchoring to current_time instead would only ever equal car_ready_time
        in the exact tick it occurs (next-occurrence rolls to tomorrow one second
        later), so the cap could be skipped between ticks.
        """
        return self._get_car_ready_time(current_time)

    async def _should_stop_for_deadline(self, current_time: datetime) -> tuple[bool, str]:
        """
        Check if charging should stop based on car ready configuration (v1.3.18+).

        Logic:
        - If car_ready=ON: Continue past sunrise until min(ev_target, deadline).
          UNCHANGED by v2.3.0 — the PV-handoff stop never runs on car_ready=ON days.
        - If car_ready=OFF: stop at astronomical sunrise (legacy), UNLESS the
          PV-handoff threshold is > 0 (v2.3.0, issue #32). When enabled, continue
          past sunrise and stop only once measured PV production stays >= the
          threshold for NIGHT_PV_HANDOFF_SUSTAIN_SECONDS, handing off to Solar
          Surplus. A hard-cap at the next car_ready_time bounds grid/battery draw
          on overcast days where PV never reaches the threshold.

        Args:
            current_time: Current datetime to check against

        Returns:
            (should_stop, reason) tuple
        """
        car_ready_today = self._get_car_ready_for_today()

        if car_ready_today:
            # Car needed - check deadline first
            car_ready_time = self._get_car_ready_time(current_time)

            if current_time >= car_ready_time:
                # Past deadline - stop immediately
                return True, f"Car ready deadline reached ({car_ready_time.strftime('%H:%M')})"

            # Before deadline - check EV target
            ev_target_reached = await self._is_session_ev_target_reached()
            if ev_target_reached:
                return True, "EV target reached"

            # Before deadline + target not reached - CONTINUE
            return False, ""

        # Car not needed today (car_ready=OFF).
        # v2.3.0 (issue #32): opt-in PV-production handoff replaces the
        # astronomical-sunrise stop when the threshold is > 0.
        pv_threshold = self._get_night_pv_handoff_threshold()
        if pv_threshold > 0:
            # Safety hard-cap: stop no later than the next car_ready_time, even
            # if PV never reaches the threshold (overcast day) so grid/battery
            # draw stays bounded.
            hardcap = self._get_pv_handoff_hardcap(current_time)
            if hardcap and current_time >= hardcap:
                self._pv_handoff_tracker.reset()
                return True, (
                    f"PV handoff hard-cap reached ({hardcap.strftime('%H:%M')})"
                )

            pv_watts = self._power_model.read_production(self.hass)
            if pv_watts >= pv_threshold:
                self._pv_handoff_tracker.start_tracking()
                if self._pv_handoff_tracker.is_stable(NIGHT_PV_HANDOFF_SUSTAIN_SECONDS):
                    self._pv_handoff_tracker.reset()
                    return True, (
                        f"PV available ({pv_watts:.0f}W >= {pv_threshold:.0f}W "
                        f"for {NIGHT_PV_HANDOFF_SUSTAIN_SECONDS // 60}min) - "
                        "handing off to Solar Surplus"
                    )
            else:
                # PV dropped back below threshold → restart the debounce.
                self._pv_handoff_tracker.reset()

            # Threshold enabled but not yet sustained → keep charging
            # (deliberately ignoring astronomical sunrise here).
            return False, ""

        # Legacy behavior (threshold = 0): stop at astronomical sunrise.
        # Use get_sunrise() (today's sunrise) not get_next_sunrise_after()
        # which would return tomorrow's sunrise if today's has already passed.
        sunrise = self._astral_service.get_sunrise(current_time)
        if sunrise and current_time >= sunrise:
            return True, "Sunrise reached (car not needed urgently)"

        return False, ""

    async def _calculate_and_save_energy_forecast(self, mode: str) -> None:
        """
        Calculate energy forecast and save to target sensor (v1.4.8+).

        Formula: Energy (kWh) = (Target SOC % - Current SOC %) × Battery Capacity (kWh) / 100

        Args:
            mode: Charging mode (BATTERY or GRID) for logging
        """
        # Check if the feature is configured
        battery_capacity = self.config.get(CONF_BATTERY_CAPACITY)
        energy_target_entity = self.config.get(CONF_ENERGY_FORECAST_TARGET)

        if not battery_capacity or not energy_target_entity:
            self.logger.debug(
                "Energy forecast not configured (battery_capacity or target sensor missing), skip"
            )
            return

        try:
            # Get current SOC and target
            current_soc = await self.priority_balancer.get_ev_current_soc()
            target_soc = self._get_session_ev_target()

            if current_soc is None:
                self.logger.warning(
                    "⚠️ Unable to calculate energy forecast: current EV SOC unavailable"
                )
                return

            if target_soc is None:
                self.logger.warning(
                    "⚠️ Unable to calculate energy forecast: target EV SOC unavailable"
                )
                return

            # Calculate required energy
            soc_delta = target_soc - current_soc

            # Handle edge cases
            if soc_delta <= 0:
                self.logger.info(
                    f"📊 Energy forecast: EV already at or above target "
                    f"(current={current_soc}%, target={target_soc}%), setting 0 kWh"
                )
                energy_required = 0.0
            else:
                energy_required = (soc_delta * battery_capacity) / 100.0

                # Sanity check: required energy must not exceed battery capacity
                if energy_required > battery_capacity:
                    self.logger.warning(
                        f"⚠️ Calculated energy ({energy_required:.2f} kWh) exceeds "
                        f"battery capacity ({battery_capacity} kWh), clamping to capacity"
                    )
                    energy_required = battery_capacity

            # Validate that the target sensor exists
            target_state = self.hass.states.get(energy_target_entity)
            if target_state is None:
                self.logger.warning(
                    f"⚠️ Target energy forecast sensor ({energy_target_entity}) "
                    f"not found, unable to save forecast"
                )
                return

            # v1.6.1: Clamp value to entity's min/max range to prevent
            # "Invalid value" errors when entity has a narrow range
            entity_min = target_state.attributes.get("min")
            entity_max = target_state.attributes.get("max")
            if entity_max is not None and energy_required > float(entity_max):
                self.logger.warning(
                    f"⚠️ Energy forecast {energy_required:.2f} kWh exceeds "
                    f"entity max ({entity_max} kWh) - clamping to max"
                )
                energy_required = float(entity_max)
            if entity_min is not None and energy_required < float(entity_min):
                energy_required = float(entity_min)

            adapter = CurrentControlAdapter(self.hass, energy_target_entity)
            await adapter.async_validate()
            service_domain, service_name, service_data = adapter.build_service_call(
                round(energy_required, 2)
            )
            await self.hass.services.async_call(
                service_domain,
                service_name,
                service_data,
                blocking=True,
            )

            # Log success
            self.logger.info(
                f"📊 Energy forecast calculated and saved: {energy_required:.2f} kWh "
                f"(current={current_soc}%, target={target_soc}%, capacity={battery_capacity} kWh)"
            )

        except Exception as ex:
            # Non-critical error, log warning but do not block charging
            self.logger.warning(
                f"⚠️ Error calculating energy forecast: {ex}. Charging will proceed normally."
            )

    def _log_configuration(self) -> None:
        """Log current configuration."""
        enabled = state_helper.get_bool(self.hass, self._night_charge_enabled_entity) if self._night_charge_enabled_entity else False
        preserve_home_battery = self._is_preserve_home_battery_enabled()
        scheduled_time = state_helper.get_state(self.hass, self._night_charge_time_entity) if self._night_charge_time_entity else "Not configured"
        threshold = self._get_solar_threshold()
        amperage = self._get_night_charge_amperage()

        self.logger.info("Configuration:")
        self.logger.info(f"   Enabled: {enabled}")
        self.logger.info(f"   Preserve Home Battery: {preserve_home_battery}")
        self.logger.info(f"   Scheduled Time: {scheduled_time}")
        self.logger.info(f"   Solar Forecast Threshold: {threshold} kWh")
        self.logger.info(f"   Night Charge Amperage: {amperage} A")
        self.logger.info(f"   PV Forecast Entity: {self._pv_forecast_entity or 'Not configured'}")
