"""Tests for v2.18.1 — no-car sessions (#77) and repeated sunset handover (#78)."""
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.util import dt as dt_util

from custom_components.ev_smart_charger.automation_coordinator import (
    AutomationCoordinator,
)
from custom_components.ev_smart_charger.const import (
    CHARGER_STATUS_CHARGING,
    CHARGER_STATUS_END,
    CHARGER_STATUS_WAIT,
    CONF_CHARGING_POWER,
    HYBRID_STATE_COOLDOWN_SHORT,
    HYBRID_STATE_PROBING,
    HYBRID_STATE_RIDING_EDGE,
    NIGHT_CHARGE_MODE_BATTERY,
    NIGHT_CHARGE_MODE_GRID,
    PRIORITY_NIGHT_CHARGE,
    PRIORITY_SOLAR_SURPLUS,
)
from custom_components.ev_smart_charger.night_smart_charge import (
    STOP_REASON_CHARGER_NOT_CHARGING,
)
from custom_components.ev_smart_charger.power_model import ChargingModel

from .test_night_smart_charge import _prime_grid_monitor, night_charge  # noqa: F401
from .test_solar_surplus import automation  # noqa: F401
from .test_v2133_hybrid_adoption import _build

# ----- #77: Night Smart Charge -----


async def _prime(hass, night, mode, *, status, measured):
    await _prime_grid_monitor(hass, night, status=status, measured=measured)
    night._active_mode = mode
    night.priority_balancer.get_home_current_soc = AsyncMock(return_value=90)
    night._handle_dynamic_amperage = AsyncMock()
    night._escalate_to_grid_if_deadline_at_risk = AsyncMock(return_value=False)
    night._grid_session_start = dt_util.now() - timedelta(seconds=300)
    night.charger_controller.stop_charger.reset_mock()
    return (
        night._async_monitor_grid_charge
        if mode == NIGHT_CHARGE_MODE_GRID
        else night._async_monitor_battery_charge
    )


BOTH_MODES = pytest.mark.parametrize(
    "mode", [NIGHT_CHARGE_MODE_GRID, NIGHT_CHARGE_MODE_BATTERY]
)


@BOTH_MODES
async def test_no_draw_in_wait_status_ends_session(hass, night_charge, mode):  # noqa: F811
    monitor = await _prime(
        hass, night_charge, mode, status=CHARGER_STATUS_WAIT, measured=0.0
    )
    night_charge._grid_drawing_low_since = dt_util.now() - timedelta(seconds=31)
    await monitor(None)
    night_charge.charger_controller.stop_charger.assert_awaited_once()
    night_charge._complete_night_charge.assert_awaited_once_with(
        STOP_REASON_CHARGER_NOT_CHARGING, terminal=True
    )


@BOTH_MODES
async def test_wait_status_gets_transitional_allowance(hass, night_charge, mode):  # noqa: F811
    monitor = await _prime(
        hass, night_charge, mode, status=CHARGER_STATUS_WAIT, measured=0.0
    )
    night_charge._grid_drawing_low_since = dt_util.now() - timedelta(seconds=20)
    await monitor(None)
    night_charge._complete_night_charge.assert_not_awaited()


@BOTH_MODES
async def test_startup_grace_protects_slow_ev(hass, night_charge, mode):  # noqa: F811
    monitor = await _prime(
        hass, night_charge, mode, status=CHARGER_STATUS_WAIT, measured=0.0
    )
    night_charge._grid_session_start = dt_util.now() - timedelta(seconds=60)
    night_charge._grid_drawing_low_since = dt_util.now() - timedelta(seconds=60)
    await monitor(None)
    night_charge._complete_night_charge.assert_not_awaited()


@pytest.mark.parametrize(
    "status,measured",
    [(CHARGER_STATUS_WAIT, None), (CHARGER_STATUS_CHARGING, 3000.0)],
)
async def test_battery_mode_continues_without_low_draw_evidence(
    hass, night_charge, status, measured  # noqa: F811
):
    monitor = await _prime(
        hass, night_charge, NIGHT_CHARGE_MODE_BATTERY, status=status, measured=measured
    )
    night_charge._grid_drawing_low_since = dt_util.now() - timedelta(seconds=60)
    await monitor(None)
    night_charge._complete_night_charge.assert_not_awaited()
    assert night_charge._grid_drawing_low_since is None


async def test_failed_stop_keeps_session_for_retry(hass, night_charge):  # noqa: F811
    monitor = await _prime(
        hass, night_charge, NIGHT_CHARGE_MODE_GRID, status=CHARGER_STATUS_END, measured=0.0
    )
    night_charge._stop_charger_with_control = AsyncMock(return_value=False)
    await monitor(None)
    night_charge._complete_night_charge.assert_not_awaited()


async def test_unmapped_status_never_ends_grid_session(hass, night_charge):  # noqa: F811
    monitor = await _prime(
        hass, night_charge, NIGHT_CHARGE_MODE_GRID, status=None, measured=None
    )
    await monitor(None)
    night_charge._complete_night_charge.assert_not_awaited()


@pytest.mark.parametrize("has_drawn", [True, False])
async def test_amperage_decrease_renews_grace_only_after_real_draw(
    hass, night_charge, has_drawn  # noqa: F811
):
    start = dt_util.now() - timedelta(seconds=600)
    night_charge._grid_session_start = start
    night_charge._session_has_drawn = has_drawn
    night_charge._ensure_control = AsyncMock(return_value=True)
    night_charge._get_car_ready_for_today = MagicMock(return_value=True)
    night_charge.charger_controller.get_current_amperage = AsyncMock(return_value=10)
    night_charge._adjust_for_grid_import_with_control = AsyncMock(
        return_value=MagicMock(success=True, amperage=8)
    )
    night_charge._grid_import_trigger_time = dt_util.now() - timedelta(seconds=60)
    hass.states.async_set("sensor.grid_import", "500")
    await night_charge._handle_dynamic_amperage()
    night_charge._adjust_for_grid_import_with_control.assert_awaited_once()
    assert (night_charge._grid_session_start > start) is has_drawn


# ----- #77: Hybrid Inverter Mode -----


async def _run_hybrid(hass, *, ev_power, charger_on=False, ticks=6, amps=6):
    """Drive the real tick; ev_power(charger, tick) -> W, None = no sensor."""
    surplus, hybrid, charger = _build(hass, charger_on=charger_on, amps=amps)
    hass.states.async_set("sensor.charger_status", CHARGER_STATUS_WAIT)
    hybrid._power_model = ChargingModel.from_config(
        {**hybrid.config, CONF_CHARGING_POWER: "sensor.ev_power"}
    )
    clock = [dt_util.now()]
    history = []
    with patch("homeassistant.util.dt.now", side_effect=lambda *a, **k: clock[0]):
        for tick in range(ticks):
            hass.states.async_set("sensor.ev_power", str(ev_power(charger, tick)))
            hass.states.async_set("sensor.pv", "400")
            hass.states.async_set("sensor.consumption", "400")
            hass.states.async_set("sensor.grid", "0")
            await surplus._async_periodic_check(ignore_rate_limit=True)
            history.append(hybrid._state)
            clock[0] += timedelta(seconds=60)
    return hybrid, charger, history


async def test_probe_on_empty_wallbox_fails(hass):
    hybrid, charger, history = await _run_hybrid(
        hass, ev_power=lambda c, t: 0.0, ticks=5
    )
    assert HYBRID_STATE_PROBING in history
    assert HYBRID_STATE_RIDING_EDGE not in history
    assert hybrid._state == HYBRID_STATE_COOLDOWN_SHORT
    assert len(hybrid._failed_probes_window) == 1
    assert charger["on"] is False


async def test_probe_succeeds_when_ev_draws(hass):
    _, charger, history = await _run_hybrid(
        hass, ev_power=lambda c, t: c["amps"] * 230 if c["on"] else 0.0
    )
    assert history[-1] == HYBRID_STATE_RIDING_EDGE
    assert charger["on"] is True


async def test_riding_edge_stops_when_ev_stops_drawing(hass):
    hybrid, charger, history = await _run_hybrid(
        hass,
        ev_power=lambda c, t: 1380.0 if t < 5 else 0.0,
        ticks=8,
    )
    assert HYBRID_STATE_RIDING_EDGE in history
    assert charger["on"] is False
    assert len(hybrid._failed_probes_window) == 1


# ----- #78: sunset transition -----


@pytest.fixture
def night_tick(hass, automation):  # noqa: F811
    """Solar Surplus at night, charger ON, with a real coordinator."""
    hass.states.async_set("switch.force", "off")
    hass.states.async_set("select.profile", "solar_surplus")
    hass.states.async_set("sensor.charger_status", CHARGER_STATUS_CHARGING)
    automation._coordinator = AutomationCoordinator(hass, "test_entry")
    automation._astral_service.is_nighttime.return_value = True
    automation.charger_controller.is_charging = AsyncMock(return_value=True)
    night = MagicMock()
    night.is_active.return_value = False
    night._last_completion_time = None
    night.async_try_handover_from_solar_surplus = AsyncMock(return_value=False)
    automation._night_smart_charge = night
    return automation


async def _tick(auto):
    await auto._async_periodic_check(ignore_rate_limit=True)


async def _own(auto, name, priority):
    await auto._coordinator.request_charger_action(name, "turn_on", "test", priority)


async def test_active_night_session_is_not_a_transition(night_tick, caplog):
    await _own(night_tick, "Night Smart Charge", PRIORITY_NIGHT_CHARGE)
    night_tick._night_smart_charge.is_active.return_value = True
    for _ in range(3):
        await _tick(night_tick)
    night_tick._night_smart_charge.async_try_handover_from_solar_surplus.assert_not_awaited()
    night_tick.charger_controller.stop_charger.assert_not_called()
    assert "Sunset transition" not in caplog.text


async def test_charger_not_owned_is_left_alone(night_tick):
    await _tick(night_tick)
    night_tick._night_smart_charge.async_try_handover_from_solar_surplus.assert_not_awaited()
    night_tick.charger_controller.stop_charger.assert_not_called()


async def test_accepted_handover_runs_once(night_tick):
    await _own(night_tick, night_tick._automation_name, PRIORITY_SOLAR_SURPLUS)
    handover = night_tick._night_smart_charge.async_try_handover_from_solar_surplus
    handover.return_value = True
    for _ in range(3):
        await _tick(night_tick)
    handover.assert_awaited_once()
    night_tick.charger_controller.stop_charger.assert_not_called()


async def test_rejected_handover_stops_once_then_leaves_user_start_alone(night_tick):
    await _own(night_tick, night_tick._automation_name, PRIORITY_SOLAR_SURPLUS)
    await _tick(night_tick)
    night_tick.charger_controller.stop_charger.assert_awaited_once()
    night_tick.charger_controller.is_charging.return_value = False
    await _tick(night_tick)
    night_tick.charger_controller.is_charging.return_value = True  # user starts it
    await _tick(night_tick)
    night_tick.charger_controller.stop_charger.assert_awaited_once()


async def test_failed_safe_stop_is_retried(night_tick):
    await _own(night_tick, night_tick._automation_name, PRIORITY_SOLAR_SURPLUS)
    await _tick(night_tick)
    await _tick(night_tick)  # charger still reads ON
    assert night_tick.charger_controller.stop_charger.await_count == 2


async def test_unowned_daytime_session_still_stops_at_sunset(night_tick):
    """A session that survived a restart is regulated without formal ownership."""
    night_tick._astral_service.is_nighttime.return_value = False
    await _tick(night_tick)
    assert night_tick._sunset_transition_pending is True
    night_tick.charger_controller.stop_charger.reset_mock()
    night_tick._coordinator.release_control(night_tick._automation_name)
    night_tick._astral_service.is_nighttime.return_value = True
    await _tick(night_tick)
    night_tick.charger_controller.stop_charger.assert_awaited_once()
