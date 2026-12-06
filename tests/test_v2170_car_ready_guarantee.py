"""Tests for v2.17.0 - car-ready guarantee for Night Smart Charge.

Incident (night 2026-12-05 -> 06): a grid-mode session started 01:22:18 and was
stopped terminally 50 s later by the v2.4.0 home-battery masking check (discharge
5708 W, grid 0 W, home SOC 19% <= 30%); the EV was left at ~43% vs a 70% target
although car_ready was ON. With car_ready ON the home battery minimum is now
irrelevant, the target day follows the car-ready deadline, the window stays open
until the deadline, grid-import protection never stops the charger, and a
deadline feasibility check escalates / warns.
"""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.util import dt as dt_util

from custom_components.ev_smart_charger.const import (
    CONF_BATTERY_CAPACITY,
    CHARGER_AMP_LEVELS,
    NIGHT_CHARGE_MODE_BATTERY,
    NIGHT_CHARGE_MODE_GRID,
)
from custom_components.ev_smart_charger.night_smart_charge import (
    STOP_REASON_GRID_FALLBACK_FAILED,
)
from custom_components.ev_smart_charger.priority_balancer import PriorityBalancer

# Reuse the fixtures / helpers of the Night Smart Charge suite.
from tests.test_night_smart_charge import (  # noqa: F401
    _prime_grid_masking,
    night_charge,
)

_NOW_PATH = "custom_components.ev_smart_charger.night_smart_charge.dt_util.now"
_OVERRIDE_KEY = "mobile.night_charge_home_battery_override.message"
_RISK_KEY = "mobile.night_charge_deadline_at_risk.message"


def _at(year, month, day, hour, minute):
    return datetime(year, month, day, hour, minute, tzinfo=dt_util.DEFAULT_TIME_ZONE)


def _mock_notifier(night_charge):
    notifier = MagicMock()
    notifier.send_ev_charging_live_activity = AsyncMock()
    notifier.clear_ev_charging_live_activity = AsyncMock()
    notifier.send_night_charge_info_notification = AsyncMock()
    notifier.send_night_charge_notification = AsyncMock()
    night_charge._mobile_notifier = notifier
    return notifier


def _set_car_ready(night_charge, value: bool):
    night_charge._get_car_ready_for_today = MagicMock(return_value=value)


# ---------------------------------------------------------------------------
# 1 / 2 - grid masking check (Check 1.5)
# ---------------------------------------------------------------------------

async def test_masking_with_car_ready_on_does_not_stop_and_notifies_once(hass, night_charge):
    """The 2026-12-05 incident: masking with car_ready ON must keep charging."""
    _set_car_ready(night_charge, True)
    notifier = _mock_notifier(night_charge)
    await _prime_grid_masking(hass, night_charge, discharge=5708, grid_import=0, home_soc=19)
    night_charge._stop_charger_with_control = AsyncMock(return_value=True)

    for _ in range(2):
        night_charge._grid_battery_masking_tracker._stable_since = (
            dt_util.now() - timedelta(seconds=35)
        )
        await night_charge._async_monitor_grid_charge(None)

    night_charge._complete_night_charge.assert_not_awaited()
    night_charge._stop_charger_with_control.assert_not_awaited()
    notifier.send_night_charge_info_notification.assert_awaited_once()
    assert notifier.send_night_charge_info_notification.await_args.args[0] == _OVERRIDE_KEY


async def test_masking_with_car_ready_off_still_stops(hass, night_charge):
    """car_ready OFF keeps the v2.4.0 protection."""
    _set_car_ready(night_charge, False)
    _mock_notifier(night_charge)
    await _prime_grid_masking(hass, night_charge, discharge=5708, grid_import=0, home_soc=19)
    night_charge._stop_charger_with_control = AsyncMock(return_value=True)
    night_charge._grid_battery_masking_tracker._stable_since = (
        dt_util.now() - timedelta(seconds=35)
    )

    await night_charge._async_monitor_grid_charge(None)

    night_charge._complete_night_charge.assert_awaited_once()
    assert night_charge._complete_night_charge.await_args.kwargs["terminal"] is True


# ---------------------------------------------------------------------------
# 3 - battery pre-check
# ---------------------------------------------------------------------------

async def test_battery_precheck_car_ready_on_starts_battery_mode(hass, night_charge):
    """Home SOC <= min with car_ready ON: no skip, no grid switch, battery mode starts."""
    _set_car_ready(night_charge, True)
    _mock_notifier(night_charge)
    hass.states.async_set("number.test_evsc_home_battery_min_soc", "30")
    night_charge.priority_balancer.get_home_current_soc = AsyncMock(return_value=19)
    night_charge.priority_balancer.get_ev_current_soc = AsyncMock(return_value=40)
    night_charge.priority_balancer.get_ev_target_for_today = MagicMock(return_value=70)
    night_charge._start_grid_charge = AsyncMock()

    await night_charge._start_battery_charge(20.0)

    night_charge._start_grid_charge.assert_not_awaited()
    night_charge.charger_controller.start_charger.assert_called()
    assert night_charge.get_active_mode() == NIGHT_CHARGE_MODE_BATTERY
    assert night_charge._home_override_notified is True
    if night_charge._battery_monitor_unsub:
        night_charge._battery_monitor_unsub()
        night_charge._battery_monitor_unsub = None


# ---------------------------------------------------------------------------
# 4 - battery monitor Check 1
# ---------------------------------------------------------------------------

async def test_battery_monitor_below_min_car_ready_on_keeps_charging(hass, night_charge):
    _set_car_ready(night_charge, True)
    notifier = _mock_notifier(night_charge)
    night_charge._night_charge_active = True
    night_charge._active_mode = NIGHT_CHARGE_MODE_BATTERY
    night_charge._session_state = "active"
    night_charge._ensure_control = AsyncMock(return_value=True)
    night_charge._should_stop_for_deadline = AsyncMock(return_value=(False, ""))
    night_charge._handle_dynamic_amperage = AsyncMock()
    night_charge._complete_night_charge = AsyncMock()
    night_charge._escalate_to_grid_if_deadline_at_risk = AsyncMock(return_value=False)
    night_charge.priority_balancer.get_home_current_soc = AsyncMock(return_value=10)
    night_charge.priority_balancer.get_ev_current_soc = AsyncMock(return_value=40)
    night_charge.priority_balancer.get_ev_target_for_today = MagicMock(return_value=70)
    night_charge.priority_balancer.is_ev_target_reached = AsyncMock(return_value=False)

    await night_charge._async_monitor_battery_charge(None)
    await night_charge._async_monitor_battery_charge(None)

    night_charge._complete_night_charge.assert_not_awaited()
    night_charge.charger_controller.stop_charger.assert_not_awaited()
    night_charge._handle_dynamic_amperage.assert_awaited()
    notifier.send_night_charge_info_notification.assert_awaited_once()


# ---------------------------------------------------------------------------
# 5 - grid-import protection at the minimum level
# ---------------------------------------------------------------------------

def _prime_dynamic_amperage(night_charge, current_amps):
    power_model = MagicMock()
    power_model.read_grid_import = MagicMock(return_value=500.0)
    power_model.amp_levels = list(CHARGER_AMP_LEVELS)
    night_charge._power_model = power_model
    night_charge._ensure_control = AsyncMock(return_value=True)
    night_charge.charger_controller.get_current_amperage = AsyncMock(return_value=current_amps)
    night_charge.charger_controller.adjust_for_grid_import = AsyncMock()
    night_charge._grid_import_trigger_time = dt_util.now() - timedelta(seconds=120)


async def test_grid_import_at_min_amperage_car_ready_on_never_stops(hass, night_charge):
    _set_car_ready(night_charge, True)
    _prime_dynamic_amperage(night_charge, CHARGER_AMP_LEVELS[0])

    await night_charge._handle_dynamic_amperage()

    night_charge.charger_controller.adjust_for_grid_import.assert_not_awaited()
    night_charge.charger_controller.stop_charger.assert_not_awaited()


async def test_grid_import_above_min_amperage_car_ready_on_still_reduces(hass, night_charge):
    _set_car_ready(night_charge, True)
    _prime_dynamic_amperage(night_charge, 16)
    night_charge.charger_controller.adjust_for_grid_import = AsyncMock(
        return_value=MagicMock(success=True, amperage=13)
    )

    await night_charge._handle_dynamic_amperage()

    night_charge.charger_controller.adjust_for_grid_import.assert_awaited_once()


# ---------------------------------------------------------------------------
# 6 - target day
# ---------------------------------------------------------------------------

def _use_real_session_helpers(night_charge):
    # The suite fixture bridges these to the balancer's today-based mocks.
    del night_charge._get_session_ev_target
    del night_charge._is_session_ev_target_reached


async def test_target_day_evening_window_reads_next_day(hass, night_charge):
    """Window 23:00, Saturday 23:30 -> Sunday's car_ready flag and EV target."""
    _use_real_session_helpers(night_charge)
    hass.states.async_set("input_datetime.test_evsc_night_charge_time", "23:00:00")
    hass.states.async_set("input_datetime.test_evsc_car_ready_time", "08:00:00")
    hass.states.async_set("input_boolean.test_evsc_car_ready_saturday", "off")
    hass.states.async_set("input_boolean.test_evsc_car_ready_sunday", "on")
    targets = {"saturday": 55, "sunday": 70}
    night_charge.priority_balancer.get_ev_target_for_day = MagicMock(
        side_effect=lambda day: targets[day]
    )

    with patch(_NOW_PATH, return_value=_at(2026, 12, 5, 23, 30)):  # Saturday
        assert night_charge._get_target_day().weekday() == 6
        assert night_charge._get_car_ready_for_today() is True
        assert night_charge._get_session_ev_target() == 70
    night_charge.priority_balancer.get_ev_target_for_day.assert_called_with("sunday")


async def test_target_day_after_midnight_window_is_calendar_day(hass, night_charge):
    """Window 00:01 evaluated at 01:30 Sunday -> Sunday."""
    _use_real_session_helpers(night_charge)
    hass.states.async_set("input_datetime.test_evsc_night_charge_time", "00:01:00")
    hass.states.async_set("input_datetime.test_evsc_car_ready_time", "09:30:00")
    hass.states.async_set("input_boolean.test_evsc_car_ready_saturday", "off")
    hass.states.async_set("input_boolean.test_evsc_car_ready_sunday", "on")
    targets = {"saturday": 55, "sunday": 70}
    night_charge.priority_balancer.get_ev_target_for_day = MagicMock(
        side_effect=lambda day: targets[day]
    )

    with patch(_NOW_PATH, return_value=_at(2026, 12, 6, 1, 30)):  # Sunday
        assert night_charge._get_target_day().weekday() == 6
        assert night_charge._get_car_ready_for_today() is True
        assert night_charge._get_session_ev_target() == 70


async def test_session_ev_target_reached_uses_target_day(hass, night_charge):
    _use_real_session_helpers(night_charge)
    hass.states.async_set("input_datetime.test_evsc_night_charge_time", "23:00:00")
    night_charge.priority_balancer.get_ev_current_soc = AsyncMock(return_value=60)
    night_charge.priority_balancer.get_ev_target_for_day = MagicMock(
        side_effect=lambda day: 70 if day == "sunday" else 50
    )

    with patch(_NOW_PATH, return_value=_at(2026, 12, 5, 23, 30)):
        # 60% >= Saturday's 50% would be "reached"; Sunday's 70% is not.
        assert await night_charge._is_session_ev_target_reached() is False


async def test_priority_balancer_get_ev_target_for_day(hass):
    balancer = PriorityBalancer(hass, "test_entry", {})
    balancer._ev_min_soc_entities = {
        "saturday": "number.ev_sat",
        "sunday": "number.ev_sun",
    }
    hass.states.async_set("number.ev_sat", "55")
    hass.states.async_set("number.ev_sun", "70")

    assert balancer.get_ev_target_for_day("sunday") == 70
    assert balancer.get_ev_target_for_day("Saturday") == 55
    # Unmapped day falls back to the weekday / weekend default.
    assert balancer.get_ev_target_for_day("monday") == 50


# ---------------------------------------------------------------------------
# 7 / 8 - window extension and late arrival
# ---------------------------------------------------------------------------

def _prime_morning_window(hass, night_charge):
    hass.states.async_set("input_datetime.test_evsc_night_charge_time", "00:01:00")
    hass.states.async_set("input_datetime.test_evsc_car_ready_time", "09:30:00")
    night_charge._session_state = "ready"
    night_charge._astral_service.get_next_sunrise_after = MagicMock(
        return_value=_at(2026, 12, 6, 7, 30)
    )


async def test_window_extends_to_deadline_when_car_ready_on(hass, night_charge):
    _prime_morning_window(hass, night_charge)
    _set_car_ready(night_charge, True)
    now = _at(2026, 12, 6, 8, 0)  # after sunrise, before the 09:30 deadline

    assert await night_charge._is_in_active_window(now) is True


async def test_window_ends_at_sunrise_when_car_ready_off(hass, night_charge):
    _prime_morning_window(hass, night_charge)
    _set_car_ready(night_charge, False)
    now = _at(2026, 12, 6, 8, 0)

    assert await night_charge._is_in_active_window(now) is False


async def test_window_closed_after_deadline_when_car_ready_on(hass, night_charge):
    _prime_morning_window(hass, night_charge)
    _set_car_ready(night_charge, True)
    now = _at(2026, 12, 6, 9, 45)

    assert await night_charge._is_in_active_window(now) is False


async def test_evening_window_stays_open_to_deadline_after_sunrise(hass, night_charge):
    """A 23:15 window resolves to yesterday at 08:00 while car_ready keeps it open."""
    hass.states.async_set("input_datetime.test_evsc_night_charge_time", "23:15:00")
    hass.states.async_set("input_datetime.test_evsc_car_ready_time", "09:30:00")
    night_charge._astral_service.get_next_sunrise_after = MagicMock(
        return_value=_at(2026, 12, 6, 7, 30)
    )
    now = _at(2026, 12, 6, 8, 0)

    _set_car_ready(night_charge, True)
    assert night_charge._resolve_night_window_start(now, "23:15:00").day == 5
    _set_car_ready(night_charge, False)
    assert night_charge._resolve_night_window_start(now, "23:15:00").day == 6


async def test_late_arrival_at_deadline_morning_triggers_evaluation(hass, night_charge):
    _prime_morning_window(hass, night_charge)
    night_charge._boost_charge = None
    night_charge._evaluate_and_charge = AsyncMock()
    event = MagicMock()
    event.data = {
        "old_state": MagicMock(state="available"),
        "new_state": MagicMock(state="charging"),
    }

    _set_car_ready(night_charge, True)
    with patch(_NOW_PATH, return_value=_at(2026, 12, 6, 8, 0)):
        await night_charge._async_charger_status_changed(event)
    night_charge._evaluate_and_charge.assert_awaited_once()

    # car_ready OFF: past sunrise -> no session (v2.16.3 behaviour).
    night_charge._evaluate_and_charge.reset_mock()
    night_charge._session_state = "ready"
    _set_car_ready(night_charge, False)
    with patch(_NOW_PATH, return_value=_at(2026, 12, 6, 8, 0)):
        await night_charge._async_charger_status_changed(event)
    night_charge._evaluate_and_charge.assert_not_awaited()


# ---------------------------------------------------------------------------
# 9 / 10 - deadline feasibility
# ---------------------------------------------------------------------------

def _prime_feasibility(hass, night_charge, *, night_amps="16", capacity=60):
    _set_car_ready(night_charge, True)
    hass.states.async_set("input_datetime.test_evsc_night_charge_time", "01:00:00")
    hass.states.async_set("input_datetime.test_evsc_car_ready_time", "08:00:00")
    hass.states.async_set("number.test_evsc_night_charge_amperage", night_amps)
    night_charge.config[CONF_BATTERY_CAPACITY] = capacity
    night_charge._power_model = MagicMock(effective_voltage=230.0)
    night_charge._power_model.is_grid_available = MagicMock(return_value=None)
    night_charge.priority_balancer.get_ev_current_soc = AsyncMock(return_value=40)
    night_charge.priority_balancer.get_ev_target_for_today = MagicMock(return_value=80)
    return _mock_notifier(night_charge)


async def test_estimate_hours_to_target(hass, night_charge):
    _prime_feasibility(hass, night_charge)
    # 40% of 60 kWh = 24 kWh at 16 A * 230 V * 0.9 = 3.312 kW
    hours = await night_charge._estimate_hours_to_target(16)
    assert abs(hours - 24 / 3.312) < 0.01

    night_charge.priority_balancer.get_ev_current_soc = AsyncMock(return_value=None)
    assert await night_charge._estimate_hours_to_target(16) is None


async def test_battery_mode_escalates_to_grid_when_deadline_at_risk(hass, night_charge):
    _prime_feasibility(hass, night_charge)
    night_charge._night_charge_active = True
    night_charge._active_mode = NIGHT_CHARGE_MODE_BATTERY
    night_charge._battery_monitor_unsub = MagicMock()
    night_charge.charger_controller.get_current_amperage = AsyncMock(return_value=6)
    night_charge._get_pv_forecast = AsyncMock(return_value=25.0)

    async def _fake_grid_start(_forecast):
        night_charge._active_mode = NIGHT_CHARGE_MODE_GRID

    night_charge._start_grid_charge = AsyncMock(side_effect=_fake_grid_start)
    night_charge._complete_night_charge = AsyncMock()

    # 24 kWh at 6 A needs ~19 h, only 6 h left until 08:00.
    switched = await night_charge._escalate_to_grid_if_deadline_at_risk(_at(2026, 12, 6, 2, 0))

    assert switched is True
    night_charge.charger_controller.stop_charger.assert_awaited_once()
    night_charge._start_grid_charge.assert_awaited_once_with(25.0)
    night_charge._complete_night_charge.assert_not_awaited()
    assert night_charge.get_active_mode() == NIGHT_CHARGE_MODE_GRID


async def test_escalation_failure_is_not_terminal(hass, night_charge):
    _prime_feasibility(hass, night_charge)
    night_charge._night_charge_active = True
    night_charge._active_mode = NIGHT_CHARGE_MODE_BATTERY
    night_charge.charger_controller.get_current_amperage = AsyncMock(return_value=6)
    night_charge._get_pv_forecast = AsyncMock(return_value=25.0)
    night_charge._start_grid_charge = AsyncMock(side_effect=RuntimeError("boom"))
    night_charge._complete_night_charge = AsyncMock()

    switched = await night_charge._escalate_to_grid_if_deadline_at_risk(_at(2026, 12, 6, 2, 0))

    assert switched is True
    night_charge._complete_night_charge.assert_awaited_once()
    args = night_charge._complete_night_charge.await_args
    assert args.args[0] == STOP_REASON_GRID_FALLBACK_FAILED
    assert args.kwargs["terminal"] is False


async def test_no_escalation_at_night_amperage_or_with_time_to_spare(hass, night_charge):
    _prime_feasibility(hass, night_charge)
    night_charge._night_charge_active = True
    night_charge._active_mode = NIGHT_CHARGE_MODE_BATTERY
    night_charge._start_grid_charge = AsyncMock()

    # Already at the configured night amperage: nothing more to gain from grid.
    night_charge.charger_controller.get_current_amperage = AsyncMock(return_value=16)
    assert await night_charge._escalate_to_grid_if_deadline_at_risk(_at(2026, 12, 6, 2, 0)) is False

    # Reduced amperage but plenty of time (tiny battery) -> stay in battery mode.
    night_charge.config[CONF_BATTERY_CAPACITY] = 5
    night_charge.charger_controller.get_current_amperage = AsyncMock(return_value=6)
    assert await night_charge._escalate_to_grid_if_deadline_at_risk(_at(2026, 12, 6, 2, 0)) is False
    night_charge._start_grid_charge.assert_not_awaited()


async def test_deadline_risk_warning_sent_once(hass, night_charge):
    notifier = _prime_feasibility(hass, night_charge)

    with patch(_NOW_PATH, return_value=_at(2026, 12, 6, 2, 0)):
        # 24 kWh at 16 A needs ~7.2 h, only 6 h left until 08:00.
        await night_charge._check_deadline_feasibility(16)
        await night_charge._check_deadline_feasibility(16)

    notifier.send_night_charge_info_notification.assert_awaited_once()
    assert notifier.send_night_charge_info_notification.await_args.args[0] == _RISK_KEY


async def test_deadline_risk_warning_not_sent_when_feasible(hass, night_charge):
    notifier = _prime_feasibility(hass, night_charge, capacity=20)

    with patch(_NOW_PATH, return_value=_at(2026, 12, 6, 2, 0)):
        await night_charge._check_deadline_feasibility(16)

    notifier.send_night_charge_info_notification.assert_not_awaited()


async def test_deadline_risk_warning_skipped_when_car_ready_off(hass, night_charge):
    notifier = _prime_feasibility(hass, night_charge)
    _set_car_ready(night_charge, False)

    with patch(_NOW_PATH, return_value=_at(2026, 12, 6, 2, 0)):
        await night_charge._check_deadline_feasibility(16)

    notifier.send_night_charge_info_notification.assert_not_awaited()
