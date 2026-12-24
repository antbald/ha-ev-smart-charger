# Codebase Map

This file maps the active repository structure and points to the modules that own each concern.

## 1. Top-level layout

```text
custom_components/
  ev_smart_charger/
    __init__.py
    const.py
    config_flow.py
    runtime.py
    entity_base.py
    automation_coordinator.py
    diagnostic_manager.py
    charger_controller.py
    priority_balancer.py
    night_smart_charge.py
    boost_charge.py
    automations.py
    manual_stop.py
    solar_surplus.py
    live_activity_monitor.py
    ev_soc_monitor.py
    log_manager.py
    switch.py
    number.py
    select.py
    sensor.py
    time.py
    frontend/
    utils/
tests/
docs/
README.md
Makefile
```

## 2. Bootstrap and runtime

| File | Responsibility |
| --- | --- |
| `custom_components/ev_smart_charger/__init__.py` | Config-entry setup, runtime bootstrap, unload order, platform forwarding |
| `custom_components/ev_smart_charger/runtime.py` | Canonical `EVSCRuntimeData` dataclass and runtime access helpers |
| `custom_components/ev_smart_charger/entity_base.py` | Shared entity registration, metadata, and runtime-aware base behavior |
| `custom_components/ev_smart_charger/const.py` | Shared constants, helper suffixes, defaults, and automation priorities |
| `custom_components/ev_smart_charger/config_flow.py` | Initial setup flow, native reconfigure flow, compatibility options wrapper. v2.14.0: charger on/off is a switch OR a start/stop button pair (`_normalize_charger_input`, `_charger_control_id`) |
| `custom_components/ev_smart_charger/diagnostic_manager.py` | Unified diagnostics publisher for runtime events and coordinator snapshots |

## 3. Charger control and orchestration

| File | Responsibility | Notes |
| --- | --- | --- |
| `custom_components/ev_smart_charger/charger_controller.py` | Serialized charger start, stop, and current changes | Owns current-control adapter for `number`, `input_number`, `select`, `input_select`. v2.0.0: charger-model-aware levels + decrease sequence (tuya stop/set/start, generic live). v2.2.0: caches measured charging power for the operation diagnostic only — all control stays on the commanded switch echo / setpoint. v2.14.0: button mode (`uses_charger_buttons`) — start/stop press `button` entities via `_turn_on_charger_switch` / `_turn_off_charger_switch`; commanded state for 60 s after a press, then the measured / status reading |
| `custom_components/ev_smart_charger/power_model.py` | `ChargingModel`: phase mode (single/three) + charger model (tuya/generic) single source, **+ charging-state SSOT** (v2.2.0) | Built once in `__init__`, shared via `runtime_data.power_model`; sums per-phase power sensors, exposes effective voltage + amp levels. v2.2.0: `read_charging_power` / `is_charging` (drawing-now SSOT, kW→W normalized, tolerant status fallback) / `is_plugged_in` |
| `custom_components/ev_smart_charger/automation_coordinator.py` | Ownership arbitration across charger-driving automations | Single control plane for Boost, Blocker, Night, and Solar |
| `custom_components/ev_smart_charger/priority_balancer.py` | EV vs home battery decision logic | Decision-only, not a charger actuator; v2.17.0: `get_ev_target_for_day(day_name)` for Night Smart Charge's target day |
| `custom_components/ev_smart_charger/boost_charge.py` | Fixed-current override with SOC auto-stop; supports manual trigger and daily scheduled window | High-priority automation. v2.15.0: session protections — home-battery floor, grid-loss pause/resume, stale EV SOC guard |
| `custom_components/ev_smart_charger/automations.py` | Smart Charger Blocker | Can preempt lower-priority charging |
| `custom_components/ev_smart_charger/manual_stop.py` | Manual "Stop Charging" override (v2.10.0, issue #55) | Owns the behavioural half of `evsc_stop_charging`: immediate stop on toggle-on, 1-minute hold against externally-started charging, re-assert at setup. v2.10.2: two-way interlock with `evsc_forza_ricarica` — turning either ON turns the other OFF. v2.11.0: opt-in Force Charge auto-disarm on the EV unplug edge (`evsc_force_charge_auto_disarm`). The coordinator-side veto lives in `automation_coordinator._is_manual_stop_active` |
| `custom_components/ev_smart_charger/night_smart_charge.py` | Overnight charging workflow with battery or grid mode | Owns night-session logic and handoff paths; v2.17.0 car-ready guarantee: target day (`_get_target_day`, `_get_session_ev_target`, `_is_session_ev_target_reached`), window to `max(sunrise, deadline)` (`_extend_window_end_for_car_ready`), home-battery minimum ignored with car_ready ON (`_notify_home_battery_override`), no stop at the minimum amperage, deadline feasibility (`_estimate_hours_to_target`, `_check_deadline_feasibility`, `_escalate_to_grid_if_deadline_at_risk`); v2.16.3: `_grid_start_blocked` holds the grid start during/after an outage (#69); PV-production handoff stop (v2.3.0, issue #32) in `_should_stop_for_deadline`; grid-availability terminal stop (v2.6.0, issue #36) as grid-monitor Check 0.5. v2.15.0: grid loss pauses grid mode (`_handle_grid_availability`, `_resume_after_grid_restore`) instead of ending the night; midnight-safe window (`_resolve_night_window_start`, `_completion_in_current_night`); v2.18.1: no-draw stop shared by grid and battery monitors |
| `custom_components/ev_smart_charger/solar_surplus.py` | Daytime solar-surplus charging and dynamic current control | Owns daytime adaptive loop. v2.16.3: `get_effective_cap_amps` / `_clamp_to_caps_for_hybrid` enforce solar-max and off-grid caps while Hybrid Mode is in charge (#69). v2.15.0: off-grid zero-surplus stop in one action; disconnect-status glitch debounce (`_is_disconnect_glitch`); v2.18.1: sunset transition only for a charger it was running |
| `custom_components/ev_smart_charger/live_activity_monitor.py` | Normal charging Live Activity / Live Update monitor | Notification-only; gated by `evsc_live_activities_enabled` (default **ON** since v2.12.0), uses `power_model.is_charging()`, skips Boost/Night, v2.12.1: classifies the stop (`_stop_signal()`) and clears at 0 s / 60 s / 300 s depending on how unambiguous it is, with a classified signal outranking a stale power reading; event-driven on the discrete stop signals plus the 60 s poll; closes the activity on unload |

## 4. Supporting services

| File | Responsibility |
| --- | --- |
| `custom_components/ev_smart_charger/ev_soc_monitor.py` | Cached EV SOC layer for unreliable cloud sensors |
| `custom_components/ev_smart_charger/diagnostic_manager.py` | Unified diagnostic sensor state, recent event history, and trace toggle handling |
| `custom_components/ev_smart_charger/log_manager.py` | File logging toggle and log file path handling |
| `custom_components/ev_smart_charger/utils/amperage_helper.py` | Amperage math and surplus-control helpers |
| `custom_components/ev_smart_charger/utils/astral_time_service.py` | Sunrise and sunset window calculations; `is_nighttime()` accepts optional sunset/sunrise offsets (v2.6.0, issue #42) |
| `custom_components/ev_smart_charger/utils/time_parsing_service.py` | Parsing helper for time values |
| `custom_components/ev_smart_charger/utils/logging_helper.py` | Shared logging setup |
| `custom_components/ev_smart_charger/utils/notification_service.py` | Persistent notifications |
| `custom_components/ev_smart_charger/utils/mobile_notification_service.py` | Mobile-app notifications and EV charging Live Activity payloads; v2.19.1: no timer on the card; v2.19.0: bar towards the target, state persisted via `runtime.LiveActivityState`; v2.18.0: accent colour per mode, no background tint; v2.17.0: `send_night_charge_info_notification(message_key, **params)` (home-battery override / deadline-at-risk); v2.12.0 update policy (mode/target/5%-SOC trigger set, display-only power/amperage/status) throttled against the shared `runtime.LiveActivityState` |

Removed from active architecture:

- `custom_components/ev_smart_charger/helpers.py`
- `custom_components/ev_smart_charger/utils/entity_helper.py`
- `custom_components/ev_smart_charger/utils/entity_registry_service.py`

## 5. Entity platforms

| File | Platform | Main role |
| --- | --- | --- |
| `custom_components/ev_smart_charger/switch.py` | `switch` | Feature toggles, overrides, notification switches, day flags |
| `custom_components/ev_smart_charger/number.py` | `number` | Thresholds, amperage settings, SOC targets |
| `custom_components/ev_smart_charger/select.py` | `select` | Charging profile selector restricted to supported profiles |
| `custom_components/ev_smart_charger/sensor.py` | `sensor` | Diagnostics, cached EV SOC, target summaries, log path |
| `custom_components/ev_smart_charger/time.py` | `time` | Night-charge, car-ready, and boost-schedule time helpers |

## 6. Frontend

| File | Responsibility |
| --- | --- |
| `custom_components/ev_smart_charger/frontend/ev-smart-charger-dashboard.js` | Dashboard card served by the integration; filters profile chips to `manual` and `solar_surplus` |

## 7. Tests

Active suites are under `tests/` and cover:

- bootstrap and runtime data
- charger controller
- automation coordinator
- config and reconfigure flows
- platform entities
- EV SOC monitor and astral time service
- boost, blocker, night charge, solar surplus, and scenarios

Historical test artifacts are archived under `docs/historical/` and are not part of the active pytest contract.

## 8. Documentation

Canonical documents:

- `README.md`
- `docs/SSOT.md`
- `docs/CODEBASE_MAP.md`
- `docs/REFACTOR_PLAN.md`

Historical notes, bug analyses, and archived test-session material live under `docs/historical/`.
