# EV Smart Charger SSOT

This file is the single source of truth for the current architecture as of 2026-07-07 (v2.7.4).

If it conflicts with historical notes, release files, or old session summaries, this file wins for maintainer-facing architecture. `README.md` remains the user-facing guide.

## 1. Product scope

`ev_smart_charger` is a Home Assistant custom integration that orchestrates EV charging by driving existing Home Assistant entities:

- one switch to start or stop the charger
- one current-control entity
- one charger status sensor — **optional since v2.2.0** (fallback for charging
  detection + plug/idle/finished lifecycle; see §4)
- an **optional measured charging-power sensor** (v2.2.0; 1 in single-phase, 3
  summed in three-phase) — the source of truth for "is the EV charging?" (§4)
- SOC, solar, load, grid, and optional forecast sensors

Phase mode (v2.0.0) is an opt-in chosen in the config flow. In **single-phase**
(default) production / home-consumption / grid-import are one sensor each and the
watt→amp conversion uses 230 V — identical to pre-v2.0.0. In **three-phase** they
are three sensors each (summed) and the conversion uses 3 × 230 = 690 V, so per-phase
amperage thresholds and levels stay valid downstream. SOC sensors stay single. Charger
model (v2.0.0) is also opt-in: see §4.

The public charging profiles exposed in the UI are:

- `manual`
- `solar_surplus`

Legacy profiles `charge_target` and `cheapest` remain compatibility-only restore values. They are coerced away from the active UI and are not implemented features.

Night Smart Charge, Boost Charge, Smart Blocker, and Priority Balancer are runtime automations controlled through dedicated helper entities.

## 2. Runtime model

Bootstrap lives in `custom_components/ev_smart_charger/__init__.py`.

The setup sequence is:

1. Register the bundled frontend asset path.
2. Create `EVSCRuntimeData` and attach it to `ConfigEntry.runtime_data`.
3. Forward entity platforms: `switch`, `number`, `select`, `sensor`, `time`.
4. Wait on the helper-registration barrier exposed by `runtime_data.registration_event`.
5. Instantiate core services:
   - `ChargerController`
   - `EVSOCMonitor`
   - `AutomationCoordinator`
   - `DiagnosticManager`
   - `PriorityBalancer`
   - `NightSmartCharge`
   - `BoostCharge`
   - `SmartChargerBlocker`
   - `ManualStopControl`
   - `SolarSurplusAutomation`
   - `EVChargingLiveActivityMonitor`
   - `LogManager`
6. Store service references back into `runtime_data`.

If the helper barrier does not complete in time, setup raises `ConfigEntryNotReady`.

Unload runs in reverse dependency order and clears `entry.runtime_data`.

## 3. Runtime source of truth

`ConfigEntry.runtime_data` is the only runtime registry for integration-owned helper and diagnostic entities.

`EVSCRuntimeData` owns:

- helper entity IDs keyed by logical suffix
- live entity object references keyed by logical suffix
- service object references for the integration runtime
- the registration barrier used during setup

Active runtime paths must not scan `hass.states` globally to rediscover integration entities. Legacy `entity_helper` and `EntityRegistryService` fallbacks have been removed from production code.

## 4. Charger control contract

`custom_components/ev_smart_charger/charger_controller.py` is the single actuator for charger commands.

Current controller guarantees:

- serialized operations instead of externally visible queueing
- no public-method reentry while holding the same lock
- synchronous completion semantics for public `start`, `stop`, `set_amperage`, `adjust_for_grid_import`, and `recover_to_target` operations
- `OperationResult.queued` preserved only for compatibility and expected to remain `False`

The current-control adapter supports:

- `number.set_value`
- `input_number.set_value`
- `select.select_option`
- `input_select.select_option`

The same native-service approach is used for external energy forecast targets. Integration-owned entities are no longer updated through `hass.states.async_set(...)`.

Charger model (v2.0.0) governs two controller behaviours, read from the config entry
and shared via `runtime_data.power_model` (a `ChargingModel`):

- **Amperage levels**: `tuya` (default) uses discrete `CHARGER_AMP_LEVELS`
  `[6,8,10,13,16,20,24,32]`; `generic` uses 1 A steps `range(6, 33)`.
- **Decrease sequence**: `tuya` lowers amperage with the safe stop → set → start
  sequence (Tuya/`select` chargers misbehave on a live current change); `generic`
  sets the lower value live, without toggling the switch.

Charger on/off actuator (v2.14.0, issue #65) — resolved once from the config entry
by `const.uses_charger_buttons(config)`:

- **Switch mode** (default): `CONF_EV_CHARGER_SWITCH` mapped → `switch.turn_on` /
  `switch.turn_off`; the switch echo is the commanded state.
- **Button mode**: switch empty and BOTH `CONF_EV_CHARGER_START_BUTTON` and
  `CONF_EV_CHARGER_STOP_BUTTON` mapped → every start/stop (including the Tuya
  decrease sequence) is a `button.press` through `_turn_on_charger_switch()` /
  `_turn_off_charger_switch()`. A button has no state, so the controller records
  the last command (`_record_command`): for `CHARGER_BUTTON_STATE_SETTLE_SECONDS`
  (60 s) after a press `is_charging()` returns the commanded state; afterwards it
  follows `power_model.is_charging()` when a charging-power or status sensor is
  mapped, and the commanded state otherwise.
- A mapped switch always wins: the config flow (`_normalize_charger_input`) clears
  the buttons when a switch is present, and rejects an entry with neither a switch
  nor both buttons (`charger_control_required`).
- The Smart Charger Blocker subscribes to the switch only when one is mapped; in
  button mode it is triggered by the status sensor alone.

### 4.1 Charging-state SSOT (v2.2.0)

"Is the EV drawing current right now?" (`drawing_now`) has a single source of
truth: **measured phase charging power (W)**, surfaced on the shared
`ChargingModel` (`power_model.py`, on `runtime_data.power_model`):

- `read_charging_power(hass)` — summed watts. Three-phase is **all-or-nothing**
  (any unreadable mapped phase → `None`), clamped `max(0, …)` (a reversed-sign
  sensor reads a flat 0 W), and **unit-normalized kW→W** so a kW wallbox sensor
  agrees with the 200 W floor and the frontend. `None` when no power sensor is
  mapped.
- `is_charging(hass)` — stateless: `power > CHARGING_POWER_DRAWING_FLOOR_W (200)`
  → else a **tolerant status blocklist** (charging unless the status is an
  explicitly idle/done value — matches the frontend, so brand-specific charging
  strings register) → else `False`.
- `is_plugged_in(hass)` — lifecycle from the status string (measured 0 W cannot
  tell "paused" from "unplugged").

Three separate signals are kept distinct and never collapsed: **`drawing_now`**
(measured power → status fallback), **plug/lifecycle** (status string),
**commanded** (`charger_controller.is_charging()` = switch echo;
`get_current_amperage()` = setpoint). **All charger *control* decisions stay on
the commanded signal** (byte-for-byte v2.1.x); measured power is used for
charging *detection* (dashboard banner, night-charge no-draw stop, Hybrid Mode
probe verification) and *diagnostics* only. The controller caches measured power solely for its
operation diagnostic.

Backward compatible: with no power sensor mapped, `read_charging_power` returns
`None` and every consumer falls back to the status string / switch echo exactly
as v2.1.x. Constants: `CHARGING_POWER_DRAWING_FLOOR_W = 200`,
`CHARGING_POWER_GRACE_SECONDS = 15`, `CHARGING_POWER_WAIT_GRACE_SECONDS = 30`,
`NIGHT_GRID_DRAW_START_GRACE_SECONDS = 90`.

**No-draw stop (v2.18.1, issue #77).** With a readable power sensor, power is
authoritative and no status exempts a session:

- Night Charge, grid and battery: power at or below the floor for 15 s (30 s in
  `charger_wait`), after the 90 s start grace, switches the charger off and
  completes the session terminally. A failed stop keeps the session for a retry.
- Hybrid Mode: a probe without measured draw fails (`no EV draw`), and sustained
  0 W in RIDING_EDGE fails too. Both feed the cooldown escalation.
- An unmapped status sensor never ends a Night Charge session.

**Sunset transition (v2.18.1, issue #78).** At night Solar Surplus hands over or
stops only a charger it owns or was regulating at the last daytime tick
(`_sunset_transition_pending`). Night Charge sessions and chargers started by the
user are never touched.

### 4.1.1 EV charging Live Activity (v2.7.3, policy rewritten in v2.12.0)

The `evsc_ev_charging` tag is **one shared resource on the phone**. Its
lifecycle and throttle therefore live on the config entry
(`runtime.LiveActivityState`, reached via
`MobileNotificationService._live_activity_state`), not on the individual
notification-service instances: Boost (15 s monitor), Night Smart Charge (15 s
monitors) and the normal-charging monitor (60 s) each build their own
`MobileNotificationService`, and before v2.12.0 each throttled against its own
clock.

**Appearance.** Icon and progress bar take the mode color
(`LIVE_ACTIVITY_MODE_COLORS`, default green). The payload deliberately omits
`background_color` and `text_color`: the iOS app then applies a clear tint, so
the Lock Screen's translucent material shows through.

**Update policy — discrete state changes only.** The Companion App docs state
that iOS throttles and silently drops frequent updates, and that repeated
start/end cycles exhaust a separate push-to-start budget whose exhaustion is
invisible (the service call succeeds, nothing is logged, the device is silent).
`_build_live_activity_snapshot` therefore splits the payload in two:

- **trigger set** (`snapshot["signature"]` + `snapshot["soc"]`): charging mode
  and today's EV target, plus the EV SOC compared with
  `LIVE_ACTIVITY_SOC_STEP_PERCENT` (1 since v2.19.0, 5 before) hysteresis *against the last pushed
  value* — not a fixed bucket, so an oscillating reading cannot flap;
- **display-only**: charging power, amperage and wallbox status. They are
  rendered into the message but never schedule a push. This is the v2.12.0 fix:
  solar surplus moves the wattage continuously and the Tuya safe-decrease
  sequence flaps `charger_charging → charger_wait → charger_charging` on every
  amperage step, so with them in the trigger set the tag was pushed roughly
  once a minute for the whole session.

Floors: `LIVE_ACTIVITY_MIN_TRANSITION_SECONDS` (30 s) for mode/target changes,
`LIVE_ACTIVITY_MIN_UPDATE_SECONDS` (300 s) for SOC-driven refreshes.

**Lifecycle (grace tiers rewritten in v2.12.1).** Ending the activity is driven
by `live_activity_monitor._stop_signal()`, which classifies *why* charging is
not happening and picks a confirmation window to match — because the single
300 s grace was calibrated for one specific ambiguity (the Tuya
stop → set → start decrease makes measured power read zero for a few seconds)
and was being charged to signals that no amperage step can produce:

| Signal | Source | Grace |
|---|---|:---:|
| `manual_stop` / `unplugged` / `charge_complete` | `evsc_stop_charging` ON, `is_disconnected_status()`, `is_charge_complete_status()` | `LIVE_ACTIVITY_DEFINITIVE_STOP_GRACE_SECONDS` = 0 s |
| `charger_off` | `CONF_EV_CHARGER_SWITCH` OFF | `LIVE_ACTIVITY_STOP_GRACE_SECONDS` = 60 s |
| *(none)* | power fell away, charger still on | `LIVE_ACTIVITY_CLEAR_GRACE_SECONDS` = 300 s |

**A classified stop signal outranks `power_model.is_charging()`**
(`charging = stop_signal is None and self._is_charging()`). This is the v2.12.1
fix: many wallbox integrations freeze the charging-power sensor at its last
value once the charger is switched off, so `is_charging()` answered True
indefinitely and the clear path was never reached at all — the card stayed on
"charging" until Apple's 8-hour expiry. A definitive signal also overrides the
Boost/Night stand-down branch, so a session object lingering `active` after the
cable came out cannot pin a stale card; an ambiguous gap still leaves the tag to
its owner. Boost's clear lives in `_complete_boost` (every stop path), not
inside the notification method, so notification toggles and owner presence can
no longer keep an activity open.

After a clear, `LIVE_ACTIVITY_RESTART_COOLDOWN_SECONDS` (120 s) must pass before
a new activity may start. `clear_ev_charging_live_activity()` is a no-op when no activity is
believed open (pass `force=True` for defensive teardown), so repeated stop paths
cannot spam clears. `async_remove()` closes the activity on unload rather than
leaving it frozen for Apple's 8-hour expiry.

**Card content (v2.19.0).** Message: `mode · SOC% → target% · speed[ · status]`.
`progress` / `progress_max` = SOC clamped to the target / the target (0–100
when no target is known). A native countdown (`chronometer`, `when` in seconds,
`when_relative`) runs to the target: (target − SOC)% × battery capacity /
(power × 0.9), with measured power or amperage × effective voltage. It is
omitted at or below `CHARGING_POWER_DRAWING_FLOOR_W`, when the target is met,
or above 24 h, and never schedules a push.

**Persistence (v2.19.0).** `LiveActivityState` is saved per entry in a `Store`
(`ev_smart_charger.<entry_id>.live_activity`) after each push or clear and
restored at setup, so the first push after a restart is a quiet update. A
stored activity older than 8 h is restored closed.

**Boost start (v2.19.0).** `send_boost_charge_started_notification()` pushes the
card first and skips the notification when the card just started.

**Payload.** The first push starts the activity; every later refresh carries
`silent: true` (push priority 5), `alert_once: true` and (v2.18.2)
`push: {sound: none, interruption-level: passive}`, so a card already on
screen never re-alerts. `silent` only acts on the native activity push; the
`push` keys cover the relay's regular-alert fallback (no activity push token),
which otherwise uses the default sound. Mode labels are keys (`LIVE_ACTIVITY_MODE_*`) localized
at render time via `localization.py` (EN/IT/NL); the status suffix is omitted
while plainly charging, since the mode label already says so.

**Presence gate.** `_is_car_owner_home()` gates *starting* an activity only.
Refreshes of an already-open card are always allowed — freezing it on stale data
for up to 8 hours because the owner drove away is worse than keeping it current.

`live_activity_monitor.py` owns the normal-charging half: it runs every 60 s,
once at setup, and (v2.12.1) on every state change of the discrete stop signals
— charger switch, wallbox status, `evsc_stop_charging`, `evsc_forza_ricarica`,
`evsc_live_activities_enabled`. The continuously-moving power sensors are
deliberately NOT subscribed: they would fire dozens of events per minute for a
decision the interval tick already covers, and they are the ambiguous tier by
definition. It opens/updates the tag when
`runtime_data.power_model.is_charging(hass)` is true, skips entirely while Boost
or Night Smart Charge is active (they own the tag then), and labels the mode as
`force_charge`, `solar_surplus`, or fallback `charging` from runtime
helper/coordinator state. It is a notification monitor, not a charger actuator,
and adds no config-flow fields or control-plane ownership.

The feature is gated by the helper switch `evsc_live_activities_enabled`, which
is **default ON since v2.12.0** (was OFF). When the helper is OFF or
unavailable, no live-update payload is sent; turning it OFF after it was enabled
makes the monitor send a single `clear_notification` for `evsc_ev_charging`.
The new default is re-applied to existing installs exactly once through
`EVSCSwitch`'s `default_generation` stamp (see §7).

### 4.2 Night Smart Charge stop conditions (v2.3.0, issue #32)

`night_smart_charge._should_stop_for_deadline()` is the single decision point
for ending an overnight session, called from the periodic check (60 s) and both
mode monitors (15 s).

- **`car_ready` ON** day: stop at EV target or `evsc_car_ready_time` deadline.
  The PV-handoff path never runs here. Since v2.14.0 (issue #63) the deadline is
  the first occurrence of `evsc_car_ready_time` after the night window opens
  (`_get_night_window_anchor()`: the session start when one is running, otherwise
  the window opening minus the activation grace), so a window that opens before
  midnight (e.g. 23:13 → deadline 06:50) targets the next morning instead of a
  deadline already in the past.
  Since v2.17.0 the car_ready flag and the EV target are those of the **target
  day** (`_get_target_day()` = date of the deadline, so a Saturday 23:00 window
  uses Sunday's flag and target; `_get_session_ev_target()` /
  `_is_session_ev_target_reached()`), and the window itself stays open until
  `max(sunrise, deadline)` (see §4.2.3).
- **`car_ready` OFF** day: stop at **astronomical sunrise** (legacy) UNLESS
  `evsc_night_pv_handoff_threshold > 0` (opt-in). When enabled, the sunrise stop
  is **replaced** by a PV-production handoff: continue past sunrise and stop once
  `power_model.read_production()` stays ≥ the threshold for
  `NIGHT_PV_HANDOFF_SUSTAIN_SECONDS` (300 s, debounced via a `StabilityTracker`),
  handing off to Solar Surplus. A hard-cap at the next `evsc_car_ready_time`
  (anchored to the session start so it is midnight-safe) bounds grid/battery draw
  on overcast days. Default threshold `0` = legacy sunrise behavior, byte-for-byte.

No new terminal stop-reason is introduced: the dynamic reason string is logged,
and the diagnostic terminal code stays `STOP_REASON_DEADLINE_OR_TARGET`. The PV
reading is detection-only and never changes the commanded-control contract (§4.1).

#### 4.2.1 Grid-mode home-battery masking protection (v2.4.0, issue #33)

In **grid mode** the GRID monitor (15 s) adds a home-battery protection that
makes `evsc_home_battery_min_soc` an effective floor — mirroring battery mode,
which already stops at `home_soc <= home_min`. On hybrid "Battery First"
inverters the EV charge silently drains the home battery (`grid_import ≈ 0`)
instead of the grid until the inverter hits its own internal min SOC, bypassing
the configured floor.

The session stops (terminal) when, **sustained for `evsc_grid_import_delay`**
(default 30 s, debounced via a `StabilityTracker`):

```
read_battery_discharge() > evsc_grid_import_threshold   # battery discharging meaningfully
AND read_grid_import()   < evsc_grid_import_threshold   # EV energy NOT really from the grid
AND home_soc            <= evsc_home_battery_min_soc     # battery at/below its protection floor
```

- **Opt-in / additive**: gated on a mapped `battery_power` sensor
  (`read_battery_discharge()` returns `None` when unconfigured → no-op,
  byte-for-byte). **v2.17.0: the stop applies to `car_ready` OFF days only.** With
  `car_ready` ON for the target day the check never stops the session (it resets
  its tracker, notifies once and keeps charging — §4.2.3); on OFF days the stop is
  terminal, consistent with battery mode's home-min stop.
- **Fail-safe**: `get_home_current_soc()` returns the sentinel `100.0` on an
  unavailable SOC sensor / PV-only mode → the condition is False → no spurious stop.
- **No new stop-reason** (same convention as §4.2): the descriptive reason is
  logged, the diagnostic terminal code reuses `STOP_REASON_HOME_BATTERY_MIN`
  (the floor *was* reached) → telemetry schema untouched. Detection-only; the
  commanded-control contract (§4.1) is unchanged.
- **Known interaction**: on `car_ready=OFF` days with PV-handoff (§4.2) enabled
  and a high `evsc_home_battery_min_soc`, an overnight drop below the floor can
  stop the session before the handoff window — this is still correct protection.
  Set the floor below the expected overnight drain to avoid it.

#### 4.2.3 Car-ready guarantee (v2.17.0)

Incident 2026-12-05 → 06: a car_ready=ON grid session was stopped terminally 50 s
after start by §4.2.1 (discharge 5708 W, grid 0 W, home SOC 19 % ≤ 30 %) and the EV
was left at ~43 % vs a 70 % target. Rule: when car_ready is ON for the **target
day**, the EV MUST reach that day's target by `evsc_car_ready_time`, whatever time
it was plugged in, and **`evsc_home_battery_min_soc` is irrelevant** (the battery
may be drained to the inverter's own floor). car_ready OFF is unchanged.

- **Home-battery minimum ignored**: battery pre-check starts battery mode (no skip,
  no grid fallback); battery monitor Check 1 neither stops nor switches to grid;
  grid monitor Check 1.5 never stops. One informational notification per session
  (`mobile.night_charge_home_battery_override.message`, diagnostic
  `night_charge_home_battery_override`).
- **Window**: `_is_in_active_window`, `_is_in_active_window_for_handover` and
  `_resolve_night_window_start` end the window at `max(sunrise, car-ready deadline)`
  (`_extend_window_end_for_car_ready`), so a morning plug-in before the deadline
  starts a session. car_ready OFF → sunrise.
- **Grid-import protection**: `_handle_dynamic_amperage` never calls
  `adjust_for_grid_import()` at the minimum amperage (it would stop the charger).
- **Feasibility**: `_estimate_hours_to_target(amps)` = (target − SOC)% × battery
  capacity / (amps × effective voltage × 0.9). Battery monitor: estimate at the
  current (reduced) amperage > hours left → switch to grid mode
  (`_escalate_to_grid_if_deadline_at_risk`); a failed switch completes
  non-terminally (`STOP_REASON_GRID_FALLBACK_FAILED`, `terminal=False`). Once per
  session, if the estimate at the night amperage > hours left: notification
  `mobile.night_charge_deadline_at_risk.message` + diagnostic
  `night_charge_deadline_at_risk` (never blocks charging).
- A car_ready=ON session ends terminally only for: EV target reached, deadline
  passed, unplugged / charge complete, measured-power blind spot, Stop Charging /
  Forza Ricarica / Boost. Detection-only otherwise; the commanded-control contract
  (§4.1) is unchanged.

#### 4.2.2 Grid-availability stop (v2.6.0, issue #36)

In **grid mode** the GRID monitor (15 s) adds a **Check 0.5** that stops the
session (terminal) on a grid outage. On hybrid "Battery First"/UPS inverters a
grid loss is invisible to the integration — every power sensor keeps reporting —
so grid mode would keep drawing from the home battery during the outage.

Driven by an optional user-mapped `grid_available` binary_sensor read through
`ChargingModel.is_grid_available(hass)`:

- **Fail-safe tri-state**: returns `None` when the sensor is unmapped OR its
  state is `unavailable`/`unknown`/`None`; `True`/`False` only on a real on/off.
  The monitor stops **only** when the reader is `False` — never on `None`. This
  prevents a boot-time / inverter-restart `unavailable` from spuriously ending a
  session (the bug avoided vs a naive `get_bool(default=False)`).
- **Debounced**: requires OFF sustained for `evsc_grid_import_delay` (default
  30 s) via a `StabilityTracker`, reset on grid-present/None, on grid-session
  start and in `_complete_night_charge`.
- **Pause, not terminal** (v2.15.0, issue #66): the charger is stopped, the
  session stays active with coordinator ownership kept (`_waiting_for_grid`),
  and Check 0 (deadline / sunrise / target) keeps running. Charging resumes when
  `is_grid_available()` reads `True` continuously for
  `GRID_RESTORE_STABLE_SECONDS` (180 s); an OFF or `None` reading restarts that
  window. Before v2.15.0 the stop was terminal and forfeited the whole night.
- **Midnight-safe window** (v2.15.0): `_resolve_night_window_start()` maps a
  moment after midnight to yesterday's scheduled start while that night has not
  reached its sunrise, and the `completed_today` latch follows the night the
  stop belongs to (`_completion_in_current_night()`), not the calendar date.
- **Scope**: only Night Smart Charge grid mode. Solar Surplus and Hybrid Mode
  key off PV surplus and need no change. Unmapped → byte-for-byte legacy.

#### 4.2.2b Grid-start hold after an outage (v2.16.3, issue #69)

`_grid_start_blocked()` holds the Night Charge grid-mode start while `grid_available`
is OFF and, once it returns, until it has read ON for `GRID_RESTORE_STABLE_SECONDS`
(180 s). Unmapped / unavailable sensors never block. Hybrid Inverter Mode and Solar
Surplus share `get_effective_cap_amps()` (solar-max cap min off-grid cap); a running
charger above it is clamped immediately. Live Activity display text refreshes at most
every `LIVE_ACTIVITY_MIN_DISPLAY_REFRESH_SECONDS` (300 s) when only display values changed.

#### 4.2.3 Boost Charge protections (v2.15.0, issue #68)

Evaluated by the Boost monitor (15 s) before the amperage sync, each behind its
own switch:

- `evsc_boost_stop_on_grid_loss` (default OFF): `grid_available` OFF sustained
  for `evsc_grid_import_delay` → charger stopped, session armed
  (`_waiting_for_grid`); resume after `GRID_RESTORE_STABLE_SECONDS` of ON.
- `evsc_boost_home_battery_protection` (default ON, battery-only helper): home
  SOC <= `evsc_home_battery_min_soc` with grid import below
  `evsc_grid_import_threshold` and (if mapped) battery discharge above it,
  sustained for `evsc_grid_import_delay` → Boost completes (no auto-restart).
  Home SOC unreadable for `BOOST_MAX_SOC_READ_FAILURES` ticks → Boost completes.
- `evsc_boost_stale_soc_guard` (default OFF): EV SOC unchanged for
  `evsc_boost_stale_soc_minutes` while `charger_controller.is_charging()` →
  Boost completes.

#### 4.2.4 Solar Surplus off-grid stop and status glitch (v2.15.0, issue #67)

- With `grid_available` explicitly OFF and target 0 A, once the surplus drop
  delay elapses the charger is stopped in one action (no level-by-level ramp).
- A "disconnected" status while the charger is still ON is ignored for
  `SOLAR_DISCONNECT_RELEASE_SECONDS` (90 s): ownership is kept and the tick
  continues. An OFF charger with a disconnected status is released at once.

### 4.3 Consumption-spike fast response (v2.8.0)

Solar Surplus reacts to **household demand spikes** (washing machine, hob)
with an event-driven fast path, distinct from the cloud-tuned periodic
grid-import protection:

- **Listener** on every mapped grid-import sensor (L1+L2/L3). First
  over-threshold event arms a debounce; the verification fires exactly
  `evsc_spike_response_delay` seconds later via `async_call_later`
  (default 10 s, `0` = disabled → legacy byte-for-byte).
- **Cause attribution**: fast path fires only when PV production is stable vs
  the per-tick baseline (`>= baseline − max(300 W, 15%)`). A production drop
  (cloud) always defers to the legacy conservative path.
- **One-shot step-down** to the highest amp level ≤
  `current − (import + 100 W)/effective_voltage`; floor still importing →
  stop. Every action re-verifies live state: Solar Surplus ownership
  (`_has_control()`), Hybrid Mode IDLE, charger charging, import still above
  `evsc_grid_import_threshold`, production still stable.
- **Ramp-up unchanged** (60 s stability, one level per tick); after a fast
  action `_surplus_stable_since` and `_last_grid_import_high` are cleared.
  Max one action per `SPIKE_MIN_ACTION_INTERVAL` (30 s).

## 5. Ownership and arbitration

`custom_components/ev_smart_charger/automation_coordinator.py` is the canonical ownership plane for any automation that may start, stop, or adjust the charger.

The enforced model is:

- `Forza Ricarica` remains the top *force-on* manual override.
- **Manual stop (v2.10.0, issue #55).** `evsc_stop_charging` is the mirror image
  of `Forza Ricarica` and sits **above** it. `AutomationCoordinator._is_manual_stop_active()`
  is evaluated before the Forza Ricarica branch in `request_charger_action`:
  while it is ON, every `turn_on` is denied and every `turn_off` is allowed.
  `ManualStopControl` (`manual_stop.py`) owns the behavioural half — an
  immediate stop on the ON transition, a `MANUAL_STOP_RECHECK_INTERVAL_SECONDS`
  hold that re-stops charging started *outside* the integration, and a
  re-assert at setup when the switch is restored ON.
- **Override interlock (v2.10.2).** `evsc_stop_charging` and `evsc_forza_ricarica`
  are semantic opposites and may never be ON simultaneously. `ManualStopControl`
  enforces a two-way interlock: turning either ON turns the other OFF
  (`switch.turn_off`, `blocking=True`), and a both-ON state restored from before
  the interlock existed resolves in favour of the manual stop at setup, matching
  the coordinator precedence above. Only ON transitions act, so the interlock
  cannot loop; `_turn_off_other()` is a no-op when the target is already OFF.
  Each action emits a `manual_stop_interlock` diagnostic event. The coordinator
  ordering is retained as a safety net for the in-flight window.
- **Force Charge auto-disarm (v2.11.0, opt-in).** With
  `evsc_force_charge_auto_disarm` ON, `ManualStopControl` turns
  `evsc_forza_ricarica` OFF on the plug-out **edge** of `CONF_EV_CHARGER_STATUS`
  (`is_disconnected_status()` false → true), emitting a
  `force_charge_auto_disarm` diagnostic event. Edge-only, so turning Force
  Charge ON with the cable already out is never cancelled; unknown /
  unavailable statuses classify as *connected*, so a sensor glitch cannot
  silently disarm a Force Charge the user relies on. Inert when no status
  sensor is mapped (measured power alone cannot distinguish "paused" from
  "unplugged" — see §4.1).
- `BoostCharge`, `SmartChargerBlocker`, `NightSmartCharge`, and `SolarSurplusAutomation` acquire coordinator ownership before controlling the charger.
- Only the current owner may keep adjusting amperage inside an active session.
- A higher-priority automation may preempt a lower-priority owner.
- An automation that loses ownership must stop its active monitor loops and return to an idle state.
- `PriorityBalancer` stays decision-only. It does not directly actuate the charger.
- **Disabled-balancer visibility (v2.5.0, issue #35):** when `evsc_priority_balancer_enabled`
  is OFF **and** at least one daily home SOC target is > 0% (`PriorityBalancer.has_active_home_soc_target()`),
  the home-battery protection is silently bypassed in Solar Surplus fallback mode. While charging in
  that state (profile `solar_surplus`, charger plugged in), `SolarSurplusAutomation` raises a WARNING
  and a persistent notification with the fixed id `evsc_priority_balancer_disabled`, throttled once per
  day; it auto-dismisses the notification when the balancer is re-enabled. Detection-only — it never
  touches the control contract (§4) and adds no entity (§7). No-op in PV-only mode or with no home
  target configured.

## 6. Config and reconfiguration

`custom_components/ev_smart_charger/config_flow.py` exposes (v2.0.0 +
v2.1.0 hybrid step):

- a **10-step** initial setup flow: name → **phase_mode** → **charger_model** →
  entities → sensors (phase-aware) → **hybrid_inverter** → pv_forecast →
  notifications → external_connectors → dashboard
- a **9-step** native `async_step_reconfigure` path (entry point is phase_mode;
  charger entities moved to `async_step_reconfigure_entities`) so existing entries
  can opt in
- a matching **9-step** compatibility `OptionsFlow` wrapper that reuses the same
  validation

v2.2.0 config changes (additive, no migration, `ConfigFlow.VERSION` stays 1, step
counts unchanged):

- `CONF_EV_CHARGER_STATUS` changed **Required → Optional** (kept forever as the
  charging-detection fallback / plug-lifecycle source; never locked).
- `CONF_CHARGING_POWER` / `_L2` / `_L3` added as **Optional** to the phase-aware
  sensors step (the measured charging-power SSOT; 1 single-phase, 3 three-phase).

Missing `phase_mode` / `charger_model` / charging-power / status keys resolve to
their defaults via `.get`, so existing config entries are byte-for-byte unchanged
with no migration.

The canonical unique ID is the charger control entity: `ev_charger_switch`, or `ev_charger_start_button` in button mode (v2.14.0, `config_flow._charger_control_id`). Duplicate charger mappings abort immediately.

v2.14.0 config changes (additive, no migration, step counts unchanged): `CONF_EV_CHARGER_SWITCH` changed **Required → Optional**; `CONF_EV_CHARGER_START_BUTTON` / `CONF_EV_CHARGER_STOP_BUTTON` added as Optional `button` selectors to the entities step of all three flows. The step description explains the switch-or-buttons choice.

Helper tuning values remain helper entities. They are not migrated into `entry.options`.

## 7. Entity layer

The entity platforms share a common runtime-aware base and register themselves into `runtime_data`.

Entity layer guarantees:

- deterministic entity registration per config entry
- no cross-entry helper lookup
- Home Assistant metadata applied consistently for config and diagnostic helpers
- frontend profile selector filtered to the supported profiles `manual` and `solar_surplus`

### 7.1 Changing a shipped default (v2.12.0)

`RestoreEntity` makes a restored state win over the shipped default forever, so
changing a default only ever reaches fresh installs. `EVSCSwitch` closes that
gap with a **generation stamp**: it writes `{"default_generation": N}` into its
restore extra data, and on restore re-applies the shipped default exactly once
when the stored generation is lower than the one it ships with.

- generation `0` (every switch except the one being re-defaulted) keeps the
  pre-v2.12.0 behaviour: restored state always wins;
- a user who toggles the switch after the re-default writes the current
  generation, so that choice survives every later upgrade;
- a missing or unparseable stamp counts as "older", never as an error.

The map lives in `switch.async_setup_entry._DEFAULT_GENERATIONS`. Bump the
generation constant in `const.py` only when a default genuinely changes and the
change must reach existing installs; adding a switch never needs it.

## 8. Canonical modules

Core runtime modules:

- `__init__.py`
- `runtime.py`
- `power_model.py` (`ChargingModel`: phase mode + charger model single source, v2.0.0; **+ charging-state SSOT** `read_charging_power` / `is_charging` / `is_plugged_in`, v2.2.0 — see §4.1)
- `entity_base.py`
- `charger_controller.py`
- `automation_coordinator.py`
- `diagnostic_manager.py`
- `priority_balancer.py`
- `night_smart_charge.py`
- `boost_charge.py`
- `automations.py`
- `manual_stop.py`
- `solar_surplus.py`
- `ev_soc_monitor.py`
- `log_manager.py`

Canonical maintainer docs:

- `docs/SSOT.md`
- `docs/CODEBASE_MAP.md`
- `docs/REFACTOR_PLAN.md`
- `README.md`

## 9. Quality baseline

Final validation run on 2026-03-11:

```bash
make test
```

Observed result:

- `130 passed`
- `2 warnings` from `pytest_cov`
- total coverage `69%`

v2.0.0 adds `tests/test_power_model_and_charger_model.py` (ChargingModel, const
helpers, parametrized `AmperageCalculator`, charger-model-gated decrease) and updates
the config-flow tests for the new step sequences.

v2.19.0 adds 12 tests there (countdown, bar towards the target, 1-point SOC
step, single Boost start alert, state restored after a restart).

v2.18.2 extends `tests/test_live_activity_notifications.py` (updates carry the
quiet `push` keys, the start does not).

v2.18.1 adds `tests/test_v2181_fixes.py` (no-draw stop in both night modes, Hybrid
probe verification, sunset transition ownership).

v2.2.0 extends `tests/test_power_model_and_charger_model.py` (charging-power reader
incl. kW→W normalization + all-or-nothing three-phase, stateless `is_charging`
with tolerant status fallback, the `test_is_charging_no_power_sensor_uses_switch_echo`
backward-compat guard), `tests/test_night_smart_charge.py` (grid-monitor blind-spot
stop, startup-ramp grace, stale-clock clear, legacy fallback), and the config-flow
tests (optional status, optional charging-power, unchanged 66/52 entity counts). On
the pinned HA 2023.1.7 test venv the suite is green except 19 pre-existing
environment-only baseline failures (identical on clean master).

Release bar now met:

- full `pytest` suite green
- coverage maintained above `65%`
- no active runtime fallback to global helper discovery
- no user-facing reference to unsupported charging profiles
