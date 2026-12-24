"""Live Activity notification payloads and update policy (v2.12.0)."""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from homeassistant.util import dt as dt_util

from custom_components.ev_smart_charger.const import (
    CONF_BATTERY_CAPACITY,
    CONF_EV_CHARGER_CURRENT,
    CONF_EV_CHARGER_STATUS,
    HELPER_CACHED_EV_SOC_SUFFIX,
    HELPER_LIVE_ACTIVITIES_ENABLED_SUFFIX,
    HELPER_TODAY_EV_TARGET_SUFFIX,
    LIVE_ACTIVITY_MIN_UPDATE_SECONDS,
    LIVE_ACTIVITY_MODE_BOOST,
    LIVE_ACTIVITY_MODE_NIGHT_GRID,
    LIVE_ACTIVITY_RESTART_COOLDOWN_SECONDS,
)
from custom_components.ev_smart_charger.runtime import (
    EVSCRuntimeData,
    LiveActivityState,
)
from custom_components.ev_smart_charger.utils.mobile_notification_service import (
    LIVE_ACTIVITY_TAG,
    LIVE_ACTIVITY_UPDATED,
    MobileNotificationService,
)


def _runtime_data(power: float | None = 7300.0) -> EVSCRuntimeData:
    runtime_data = EVSCRuntimeData(
        config={
            CONF_EV_CHARGER_CURRENT: "number.wallbox_current",
            CONF_EV_CHARGER_STATUS: "sensor.wallbox_status",
        },
        expected_entity_count=2,
    )
    runtime_data.register_entity(
        HELPER_CACHED_EV_SOC_SUFFIX,
        "sensor.evsc_cached_ev_soc",
        object(),
    )
    runtime_data.register_entity(
        HELPER_TODAY_EV_TARGET_SUFFIX,
        "sensor.evsc_today_ev_target",
        object(),
    )
    runtime_data.register_entity(
        HELPER_LIVE_ACTIVITIES_ENABLED_SUFFIX,
        "switch.evsc_live_activities_enabled",
        object(),
    )
    runtime_data.power_model = Mock(read_charging_power=Mock(return_value=power))
    return runtime_data


def _service(hass, runtime_data: EVSCRuntimeData) -> MobileNotificationService:
    return MobileNotificationService(
        hass,
        notify_services=["mobile_app_test_phone"],
        entry_id="entry_123",
        runtime_data=runtime_data,
    )


def _enable_live_activities(hass) -> None:
    hass.states.async_set("switch.evsc_live_activities_enabled", "on")


def _charging_states(hass, *, soc: str = "62.4", target: str = "80") -> None:
    hass.states.async_set("sensor.evsc_cached_ev_soc", soc)
    hass.states.async_set("sensor.evsc_today_ev_target", target)
    hass.states.async_set("number.wallbox_current", "16")
    hass.states.async_set("sensor.wallbox_status", "charger_charging")


async def test_ev_charging_live_activity_payload_uses_current_snapshot(hass) -> None:
    """Live Activity payload exposes SOC, target, speed, and tap URL."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    _enable_live_activities(hass)

    service = _service(hass, _runtime_data())
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    notify_call = hass.services.async_call.await_args
    payload = notify_call.args[2]
    data = payload["data"]
    assert notify_call.args[0] == "notify"
    assert notify_call.args[1] == "mobile_app_test_phone"
    assert payload["title"] == "EV Charging"
    # Status suffix is omitted while plainly charging (the mode already says it)
    assert payload["message"] == "Boost · 62% → 80% · 7.3 kW"
    assert data["tag"] == LIVE_ACTIVITY_TAG
    assert data["live_update"] is True
    assert data["critical_text"] == "62%"
    # v2.19.0: the bar fills towards the target, not towards 100%
    assert data["progress"] == 62
    assert data["progress_max"] == 80
    assert data["notification_icon"] == "mdi:ev-station"
    assert data["url"] == "/ev-smart-charger"
    # The first push starts the activity: audible-once, never "silent"
    assert data["alert_once"] is True
    assert "silent" not in data
    assert "push" not in data


async def test_non_charging_status_is_appended_to_the_message(hass) -> None:
    """A non-charging wallbox status still reaches the lock screen."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    hass.states.async_set("sensor.wallbox_status", "charger_wait")
    _enable_live_activities(hass)

    service = _service(hass, _runtime_data())
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    payload = hass.services.async_call.await_args.args[2]
    assert payload["message"] == "Boost · 62% → 80% · 7.3 kW · Waiting"


async def test_refresh_of_an_open_activity_is_marked_silent(hass) -> None:
    """Updates to an on-screen card use the low-priority silent path."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="60")
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    service = _service(hass, runtime_data)

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    # SOC step crossed and the min interval already elapsed
    runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(
        seconds=LIVE_ACTIVITY_MIN_UPDATE_SECONDS + 1
    )
    hass.states.async_set("sensor.evsc_cached_ev_soc", "66")
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    assert hass.services.async_call.call_count == 2
    data = hass.services.async_call.await_args.args[2]["data"]
    assert data["silent"] is True
    assert data["alert_once"] is True
    # v2.18.2: without an activity push token the relay delivers the update as
    # a regular alert and ignores `silent`; these keys keep that alert quiet.
    assert data["push"] == {"sound": "none", "interruption-level": "passive"}


async def test_clear_ev_charging_live_activity_uses_clear_notification(hass) -> None:
    """An open Live Activity is closed with the companion clear command."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    _enable_live_activities(hass)
    service = _service(hass, _runtime_data())

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    await service.clear_ev_charging_live_activity()

    notify_call = hass.services.async_call.await_args
    payload = notify_call.args[2]
    assert payload["message"] == "clear_notification"
    assert payload["data"]["tag"] == LIVE_ACTIVITY_TAG
    assert "live_update" not in payload["data"]


async def test_clear_is_a_no_op_when_no_activity_is_open(hass) -> None:
    """Repeated stop paths must not burn a push per call."""
    hass.services.async_call = AsyncMock()
    service = _service(hass, _runtime_data())

    await service.clear_ev_charging_live_activity()

    hass.services.async_call.assert_not_awaited()


async def test_display_only_changes_refresh_on_a_slow_floor(hass) -> None:
    """Display-only values never push immediately, but refresh slowly (#70).

    The Tuya safe-decrease sequence flaps the status on every amperage step and
    solar surplus moves the wattage continuously, so they must not push on
    their own (v2.12.0). Yet a card whose text never refreshed stayed stale for
    hours (v2.16.3): a changed message is pushed once the display floor elapsed.
    """
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="60")
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    service = _service(hass, runtime_data)

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 1

    # Inside the floor: churn every display-only value, no push.
    runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(seconds=60)
    for amps, watts, status in (
        ("13", 3000.0, "charger_wait"),
        ("10", 2300.0, "charger_charging"),
        ("20", 4600.0, "charger_wait"),
    ):
        hass.states.async_set("number.wallbox_current", amps)
        hass.states.async_set("sensor.wallbox_status", status)
        runtime_data.power_model.read_charging_power.return_value = watts
        await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 1

    # Floor elapsed with a changed display: exactly one refresh.
    runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(hours=1)
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 2

    # Same display again, even after the floor: nothing to refresh.
    runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(hours=1)
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 2


async def test_soc_update_needs_both_a_full_step_and_the_min_interval(hass) -> None:
    """SOC pushes honour a 1-point step and the 5-minute floor (v2.19.0)."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="60")
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    service = _service(hass, runtime_data)

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    # Step crossed but the interval has not elapsed → no push.
    hass.states.async_set("sensor.evsc_cached_ev_soc", "63")
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 1

    # Interval elapsed but the shown percentage is the same → still no push.
    runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(hours=1)
    hass.states.async_set("sensor.evsc_cached_ev_soc", "60.3")
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 1

    # Both conditions met: one point is enough.
    hass.states.async_set("sensor.evsc_cached_ev_soc", "61")
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 2
    payload = hass.services.async_call.await_args.args[2]
    assert payload["message"].startswith("Boost · 61% → 80%")


async def test_sub_percent_jitter_never_pushes(hass) -> None:
    """A reading that wobbles inside the shown percentage is not a change."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="49.2")
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    service = _service(hass, runtime_data)

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    for soc in ("49.4", "48.6", "49.3", "48.9"):
        runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(hours=1)
        hass.states.async_set("sensor.evsc_cached_ev_soc", soc)
        await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    assert hass.services.async_call.call_count == 1


async def test_countdown_to_target_runs_on_the_phone(hass) -> None:
    """The card carries a native timer to the EV target (v2.19.0)."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="62", target="80")
    _enable_live_activities(hass)
    service = _service(hass, _runtime_data(power=7200.0))

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    data = hass.services.async_call.await_args.args[2]["data"]
    # 18% of the default 50 kWh = 9 kWh at 7.2 kW x 0.9 → 5000 s
    assert data["chronometer"] is True
    assert data["when_relative"] is True
    assert data["when"] == 5000


async def test_countdown_falls_back_to_the_amperage_setpoint(hass) -> None:
    """Without a power sensor the estimate uses amps x effective voltage."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="62", target="80")
    _enable_live_activities(hass)
    runtime_data = _runtime_data(power=None)
    runtime_data.power_model.effective_voltage = 230
    runtime_data.config[CONF_BATTERY_CAPACITY] = 60
    service = _service(hass, runtime_data)

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    data = hass.services.async_call.await_args.args[2]["data"]
    # 10.8 kWh at 16 A x 230 V x 0.9 = 3.312 kW → 11739 s
    assert data["when"] == 11739


@pytest.mark.parametrize(
    ("soc", "power"),
    [("80", 7200.0), ("90", 7200.0), ("62", 0.0), ("62", 150.0)],
)
async def test_no_countdown_when_there_is_nothing_to_count(hass, soc, power) -> None:
    """Target met or car not drawing: no timer is sent."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc=soc, target="80")
    _enable_live_activities(hass)
    service = _service(hass, _runtime_data(power=power))

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    data = hass.services.async_call.await_args.args[2]["data"]
    assert "chronometer" not in data
    assert "when" not in data


async def test_bar_is_full_once_the_target_is_passed(hass) -> None:
    """Opportunistic charging above the target keeps the bar at 'ready'."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="91", target="80")
    _enable_live_activities(hass)
    service = _service(hass, _runtime_data())

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    payload = hass.services.async_call.await_args.args[2]
    assert payload["data"]["progress"] == 80
    assert payload["data"]["progress_max"] == 80
    assert payload["message"].startswith("Boost · 91% → 80%")


async def test_boost_start_does_not_alert_twice(hass) -> None:
    """A card that just started replaces the Boost start notification."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    _enable_live_activities(hass)
    service = _service(hass, _runtime_data())

    await service.send_boost_charge_started_notification(16, 62.0, 80)

    assert hass.services.async_call.call_count == 1
    data = hass.services.async_call.await_args.args[2]["data"]
    assert data["tag"] == LIVE_ACTIVITY_TAG


async def test_boost_start_still_notifies_when_the_card_was_already_open(hass) -> None:
    """Boosting a running session refreshes the card quietly, so it notifies."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    _enable_live_activities(hass)
    service = _service(hass, _runtime_data())
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_NIGHT_GRID)

    await service.send_boost_charge_started_notification(16, 62.0, 80)

    tags = [c.args[2]["data"]["tag"] for c in hass.services.async_call.await_args_list]
    assert tags == [LIVE_ACTIVITY_TAG, LIVE_ACTIVITY_TAG, "evsc_boost_charge"]


async def test_boost_start_notifies_when_live_activities_are_off(hass) -> None:
    """With the feature off the notification is the only start signal."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    hass.states.async_set("switch.evsc_live_activities_enabled", "off")
    service = _service(hass, _runtime_data())

    await service.send_boost_charge_started_notification(16, 62.0, 80)

    assert hass.services.async_call.call_count == 1
    data = hass.services.async_call.await_args.args[2]["data"]
    assert data["tag"] == "evsc_boost_charge"


async def test_open_activity_survives_a_restart(hass) -> None:
    """A restored state keeps the next push a quiet update (v2.19.0)."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="60")
    _enable_live_activities(hass)
    before = _runtime_data()
    before.live_activity_store = Mock()
    await _service(hass, before).send_ev_charging_live_activity(
        mode=LIVE_ACTIVITY_MODE_BOOST
    )
    save, delay = before.live_activity_store.async_delay_save.call_args.args
    stored = save()
    assert delay > 0

    after = _runtime_data()
    after.live_activity.restore(stored)
    assert after.live_activity.active is True
    assert after.live_activity.signature == before.live_activity.signature

    after.live_activity.last_update = dt_util.utcnow() - timedelta(hours=1)
    hass.states.async_set("sensor.evsc_cached_ev_soc", "64")
    outcome = await _service(hass, after).send_ev_charging_live_activity(
        mode=LIVE_ACTIVITY_MODE_BOOST
    )

    assert outcome == LIVE_ACTIVITY_UPDATED
    data = hass.services.async_call.await_args.args[2]["data"]
    assert data["silent"] is True


async def test_expired_or_corrupt_stored_state_is_restored_closed(hass) -> None:
    """Past Apple's 8-hour limit the card is gone; garbage is ignored."""
    state = LiveActivityState()
    state.restore(
        {
            "active": True,
            "last_update": (dt_util.utcnow() - timedelta(hours=9)).isoformat(),
            "signature": ["boost", 80],
        }
    )
    assert state.active is False

    for garbage in (None, "x", [], {"active": True}, {"active": True, "last_update": 5}):
        state = LiveActivityState()
        state.restore(garbage)
        assert state.active is False


async def test_mode_change_pushes_promptly(hass) -> None:
    """A real transition is worth an immediate refresh."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="60")
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    service = _service(hass, runtime_data)

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(minutes=1)
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_NIGHT_GRID)

    assert hass.services.async_call.call_count == 2
    assert hass.services.async_call.await_args.args[2]["message"].startswith(
        "Night · Grid ·"
    )


async def test_state_is_shared_across_notification_services(hass) -> None:
    """Boost, Night Charge and the monitor throttle against one shared clock."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="60")
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    boost_notifier = _service(hass, runtime_data)
    monitor_notifier = _service(hass, runtime_data)

    await boost_notifier.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    await monitor_notifier.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    assert hass.services.async_call.call_count == 1


async def test_restart_cooldown_protects_the_push_to_start_budget(hass) -> None:
    """A just-ended activity is not immediately restarted."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="60")
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    service = _service(hass, runtime_data)

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    await service.clear_ev_charging_live_activity()
    assert hass.services.async_call.call_count == 2

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 2

    runtime_data.live_activity.ended_at = dt_util.utcnow() - timedelta(
        seconds=LIVE_ACTIVITY_RESTART_COOLDOWN_SECONDS + 1
    )
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 3


async def test_owner_presence_gates_the_start_but_not_the_refresh(hass) -> None:
    """An open card must keep tracking the session even once the owner leaves."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass, soc="60")
    _enable_live_activities(hass)
    hass.states.async_set("person.owner", "home")
    runtime_data = _runtime_data()
    service = MobileNotificationService(
        hass,
        notify_services=["mobile_app_test_phone"],
        entry_id="entry_123",
        car_owner_entity="person.owner",
        runtime_data=runtime_data,
    )

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 1

    hass.states.async_set("person.owner", "not_home")
    runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(hours=1)
    hass.states.async_set("sensor.evsc_cached_ev_soc", "70")
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    assert hass.services.async_call.call_count == 2


async def test_start_is_suppressed_while_the_owner_is_away(hass) -> None:
    """No new card is opened for someone who is not home."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    _enable_live_activities(hass)
    hass.states.async_set("person.owner", "not_home")
    service = MobileNotificationService(
        hass,
        notify_services=["mobile_app_test_phone"],
        entry_id="entry_123",
        car_owner_entity="person.owner",
        runtime_data=_runtime_data(),
    )

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    hass.services.async_call.assert_not_awaited()


async def test_ev_charging_live_activity_respects_the_helper_switch(hass) -> None:
    """Live Activity payloads are suppressed while the helper switch is OFF."""
    hass.services.async_call = AsyncMock()
    hass.states.async_set("switch.evsc_live_activities_enabled", "off")
    service = _service(hass, _runtime_data())

    await service.send_ev_charging_live_activity(
        mode=LIVE_ACTIVITY_MODE_BOOST, force=True
    )

    hass.services.async_call.assert_not_awaited()


async def test_soc_recovery_after_an_unavailable_sensor_still_refreshes(hass) -> None:
    """An activity opened without a readable SOC must not freeze permanently."""
    hass.services.async_call = AsyncMock()
    hass.states.async_set("sensor.evsc_cached_ev_soc", "unavailable")
    hass.states.async_set("sensor.evsc_today_ev_target", "80")
    hass.states.async_set("number.wallbox_current", "16")
    hass.states.async_set("sensor.wallbox_status", "charger_charging")
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    service = _service(hass, runtime_data)

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)
    assert hass.services.async_call.call_count == 1
    assert runtime_data.live_activity.last_pushed_soc is None

    runtime_data.live_activity.last_update = dt_util.utcnow() - timedelta(hours=1)
    hass.states.async_set("sensor.evsc_cached_ev_soc", "61")
    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    assert hass.services.async_call.call_count == 2
    assert runtime_data.live_activity.last_pushed_soc == 61.0


async def test_no_notify_services_never_marks_an_activity_open(hass) -> None:
    """Without notify services nothing is dispatched, so nothing is 'open'."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    _enable_live_activities(hass)
    runtime_data = _runtime_data()
    service = MobileNotificationService(
        hass,
        notify_services=[],
        entry_id="entry_123",
        runtime_data=runtime_data,
    )

    await service.send_ev_charging_live_activity(mode=LIVE_ACTIVITY_MODE_BOOST)

    hass.services.async_call.assert_not_awaited()
    assert runtime_data.live_activity.active is False


@pytest.mark.parametrize(
    ("mode", "color"),
    [
        ("charging", "#34C759"),
        ("solar_surplus", "#34C759"),
        ("boost", "#FF3B30"),
        ("night_battery", "#AF52DE"),
        ("night_grid", "#AF52DE"),
        ("force_charge", "#FF9500"),
    ],
)
async def test_accent_color_follows_mode_on_translucent_card(
    hass, mode: str, color: str
) -> None:
    """Bar and icon take the mode color; no tint hides the system material."""
    hass.services.async_call = AsyncMock()
    _charging_states(hass)
    _enable_live_activities(hass)

    await _service(hass, _runtime_data()).send_ev_charging_live_activity(mode=mode)

    data = hass.services.async_call.await_args.args[2]["data"]
    assert data["progress_bar_color"] == color
    assert data["notification_icon_color"] == color
    assert data["color"] == color
    assert "background_color" not in data
    assert "text_color" not in data
