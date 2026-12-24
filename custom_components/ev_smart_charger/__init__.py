"""The EV Smart Charger integration."""
from __future__ import annotations
import asyncio
import logging
from datetime import timedelta
from pathlib import Path

try:
    # HA 2024.8+ API
    from homeassistant.components.http import StaticPathConfig
except ImportError:  # pragma: no cover - compatibility branch for older HA cores
    StaticPathConfig = None
from homeassistant.core import HomeAssistant, callback
from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import (
    async_call_later,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DASHBOARD_BUILD_REQUESTED,
    CONF_TELEMETRY_ENABLED,
    DEFAULT_TELEMETRY_ENABLED,
    DEFAULT_NAME,
    DOMAIN,
    FRONTEND_CARD_FILENAME,
    FRONTEND_URL_BASE,
    LIVE_ACTIVITY_STORAGE_VERSION,
    PLATFORMS,
    TELEMETRY_PING_INTERVAL_HOURS,
    TOTAL_INTEGRATION_ENTITIES,
    TOTAL_INTEGRATION_ENTITIES_NO_BATTERY,
    VERSION,
    has_home_battery,
)
from .dashboard_manager import (
    async_ensure_resource,
    async_offer_dashboard_builder,
    async_prepare_dashboard_builder,
    async_remove_dashboard_builder,
)
from .automation_coordinator import AutomationCoordinator
from .charger_controller import ChargerController
from .ev_soc_monitor import EVSOCMonitor
from .priority_balancer import PriorityBalancer
from .night_smart_charge import NightSmartCharge
from .boost_charge import BoostCharge
from .automations import SmartChargerBlocker
from .hybrid_inverter_mode import HybridInverterMode
from .manual_stop import ManualStopControl
from .live_activity_monitor import EVChargingLiveActivityMonitor
from .power_model import ChargingModel
from .solar_surplus import SolarSurplusAutomation
from .log_manager import LogManager
from .diagnostic_manager import DiagnosticManager
from .runtime import EVSCRuntimeData, get_runtime_data
from .telemetry import send_telemetry_ping, telemetry_logger

_LOGGER = logging.getLogger(__name__)
FRONTEND_DIR = Path(__file__).parent / "frontend"


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Expose the bundled dashboard frontend as a static module."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("_frontend_registered"):
        return

    if StaticPathConfig is not None and hasattr(hass.http, "async_register_static_paths"):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(FRONTEND_URL_BASE, str(FRONTEND_DIR), cache_headers=True)]
        )
    else:
        # Compatibility for HA cores exposing only register_static_path.
        await hass.async_add_executor_job(
            hass.http.register_static_path,
            FRONTEND_URL_BASE,
            str(FRONTEND_DIR),
            True,
        )

    domain_data["_frontend_registered"] = True

    _LOGGER.info(
        "🌐 EV Smart Charger dashboard frontend available at %s/%s",
        FRONTEND_URL_BASE,
        FRONTEND_CARD_FILENAME,
    )


async def _async_cleanup_partial_setup(runtime_data: EVSCRuntimeData) -> None:
    """Clean up partially initialized runtime services after setup failures."""
    cleanup_order = [
        ("live_activity_monitor", "Live Activity Monitor"),
        ("solar_surplus", "Solar Surplus automation"),
        ("hybrid_mode", "Hybrid Inverter Mode"),
        ("smart_blocker", "Smart Charger Blocker"),
        ("manual_stop", "Manual Stop control"),
        ("boost_charge", "Boost Charge"),
        ("night_smart_charge", "Night Smart Charge"),
        ("priority_balancer", "Priority Balancer"),
        ("diagnostic_manager", "Diagnostic Manager"),
        ("log_manager", "Log Manager"),
        ("ev_soc_monitor", "EV SOC Monitor"),
    ]

    for attr_name, label in cleanup_order:
        component = getattr(runtime_data, attr_name, None)
        if component is None or not hasattr(component, "async_remove"):
            continue
        try:
            _LOGGER.info("🧹 Partial setup cleanup: removing %s", label)
            await component.async_remove()
        except Exception:
            _LOGGER.exception("Failed partial setup cleanup for %s", label)


DISABLED_HELPERS_ISSUE_PREFIX = "disabled_helpers"


def _entity_key_from_unique_id(unique_id: str, entry_id: str) -> str | None:
    """Extract the logical helper key from an EVSC entity unique_id.

    Format is ``{DOMAIN}_{entry_id}_{key}`` — see entity_base.py:31.
    Returns None if the unique_id does not match the EVSC pattern (e.g. it
    belongs to a different integration sharing the registry, or a different
    EVSC config entry).
    """
    prefix = f"{DOMAIN}_{entry_id}_"
    if not unique_id.startswith(prefix):
        return None
    return unique_id[len(prefix):]


def _collect_disabled_helper_keys(hass: HomeAssistant, entry_id: str) -> list[str]:
    """Return logical keys of EVSC helper entities disabled in the registry.

    "Disabled" here means ``disabled_by is not None`` for any reason
    (USER, INTEGRATION, HASS, CONFIG_ENTRY). Home Assistant skips
    ``async_added_to_hass`` for all of these, so they all break the
    registration barrier in the same way.
    """
    ent_reg = er.async_get(hass)
    disabled_keys: list[str] = []
    for registry_entry in ent_reg.entities.values():
        if registry_entry.config_entry_id != entry_id:
            continue
        if registry_entry.disabled_by is None:
            continue
        key = _entity_key_from_unique_id(registry_entry.unique_id, entry_id)
        if key is not None:
            disabled_keys.append(key)
    return disabled_keys


@callback
def _refresh_disabled_helpers_issue(
    hass: HomeAssistant, entry: ConfigEntry, disabled_keys: list[str]
) -> None:
    """Create or clear the Repairs entry for user-disabled helper entities."""
    issue_id = f"{DISABLED_HELPERS_ISSUE_PREFIX}_{entry.entry_id}"
    if not disabled_keys:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return

    preview_limit = 8
    sorted_keys = sorted(disabled_keys)
    preview = ", ".join(sorted_keys[:preview_limit])
    if len(sorted_keys) > preview_limit:
        preview = f"{preview}, …"

    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="disabled_helpers",
        translation_placeholders={
            "count": str(len(disabled_keys)),
            "entities": preview,
            "entry_title": entry.title or DEFAULT_NAME,
        },
        learn_more_url="https://github.com/antbald/ha-ev-smart-charger/issues/22",
    )


async def _async_wait_for_helper_registration(
    hass: HomeAssistant, entry: ConfigEntry, runtime_data: EVSCRuntimeData
) -> None:
    """Wait for helper entities to register; tolerate user-disabled ones.

    Behaviour (issue #22 — reported by xion2000):
      * Normal case — all helpers register within the timeout → return and
        clear any stale Repairs entry left from a previous boot.
      * User disabled some helpers — they never call ``async_added_to_hass``
        (entity_base.py:51), so the barrier never fires by itself. Once the
        timeout elapses, count ``disabled_by != None`` entities via the entity
        registry: if ``registered + disabled >= expected`` the user
        consciously turned them off, so log a warning, surface a Repairs
        issue, and proceed in degraded mode (state_helper already defaults
        safely on None/unknown/unavailable).
      * Genuinely missing helpers (platform failure, programming error) →
        raise ``ConfigEntryNotReady`` so HA retries setup later.

    NOTE: the disabled-helper tolerance assumes ``expected_entity_count``
    (TOTAL_INTEGRATION_ENTITIES / _NO_BATTERY in const.py) matches the actual
    number of entities created when nothing is disabled. If that constant
    drifts above reality (cf. the v1.6.20 regression), a single disabled
    entity would silently tip ``registered + disabled`` below ``expected`` and
    turn this tolerant path back into a hard ConfigEntryNotReady.
    """
    try:
        await asyncio.wait_for(
            runtime_data.registration_event.wait(), timeout=10
        )
        # Clean state — drop any stale Repairs entry left from a previous run.
        _refresh_disabled_helpers_issue(hass, entry, [])
        return
    except TimeoutError as err:
        disabled_keys = _collect_disabled_helper_keys(hass, entry.entry_id)
        registered = runtime_data.registered_entity_count
        expected = runtime_data.expected_entity_count
        accounted = registered + len(disabled_keys)

        if accounted >= expected:
            _LOGGER.warning(
                "⚠️  %d helper entit%s disabled by the user (registered=%d, "
                "disabled=%d, expected=%d) — proceeding in degraded mode. "
                "Disabled: %s",
                len(disabled_keys),
                "y" if len(disabled_keys) == 1 else "ies",
                registered,
                len(disabled_keys),
                expected,
                ", ".join(sorted(disabled_keys)),
            )
            _refresh_disabled_helpers_issue(hass, entry, disabled_keys)
            return

        missing = expected - accounted
        _LOGGER.error(
            "❌ %d EV Smart Charger helper entit%s never registered "
            "(registered=%d, disabled=%d, expected=%d). This is not a "
            "user-disabled-entity situation — retrying setup.",
            missing,
            "y" if missing == 1 else "ies",
            registered,
            len(disabled_keys),
            expected,
        )
        await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        entry.runtime_data = None
        raise ConfigEntryNotReady(
            "Timed out while waiting for EV Smart Charger helper entities "
            "registration"
        ) from err


async def _async_restore_live_activity_state(
    hass: HomeAssistant, entry: ConfigEntry, runtime_data: EVSCRuntimeData
) -> None:
    """Restore the open Live Activity across a restart (v2.19.0).

    Without it the first push after a restart is treated as a new activity and
    alerts, although the card is still on the Lock Screen. Never blocks setup.
    """
    try:
        store = Store(
            hass,
            LIVE_ACTIVITY_STORAGE_VERSION,
            f"{DOMAIN}.{entry.entry_id}.live_activity",
        )
        runtime_data.live_activity.restore(await store.async_load())
        runtime_data.live_activity_store = store
    except Exception as err:  # noqa: BLE001 - storage must never block setup
        _LOGGER.warning("Could not restore the Live Activity state: %s", err)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up EV Smart Charger from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    await _async_register_frontend(hass)
    # v1.7.0: PV-only mode uses a smaller entity count (no home battery helpers).
    battery_configured = has_home_battery(entry.data)
    expected_entities = (
        TOTAL_INTEGRATION_ENTITIES
        if battery_configured
        else TOTAL_INTEGRATION_ENTITIES_NO_BATTERY
    )
    runtime_data = EVSCRuntimeData(
        config=dict(entry.data),
        expected_entity_count=expected_entities,
    )
    # v2.0.0: build the single source of truth for phase mode + charger model
    # once, and share it across all runtime components via runtime_data.
    runtime_data.power_model = ChargingModel.from_config(entry.data)
    entry.runtime_data = runtime_data
    await _async_restore_live_activity_state(hass, entry, runtime_data)

    _LOGGER.info("=" * 64)
    _LOGGER.info(f"🚗 EV Smart Charger v{VERSION} - Starting setup")
    _LOGGER.info(
        "🔋 Home battery: %s",
        "configured" if battery_configured else "NOT configured (PV-only mode)",
    )
    _LOGGER.info(
        "⚡ Phase mode: %s (%.0f V) · Charger model: %s",
        "three-phase" if runtime_data.power_model.phase_count == 3 else "single-phase",
        runtime_data.power_model.effective_voltage,
        runtime_data.power_model.charger_model,
    )
    _LOGGER.info("=" * 64)

    # ========== PHASE 1: SETUP PLATFORMS (Helper Entities) ==========
    _LOGGER.info("📦 Phase 1: Setting up platforms (helper entities)")
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _LOGGER.info(f"✅ Platforms registered: {', '.join(PLATFORMS)}")

    # Wait for entity registration barrier (tolerates user-disabled helpers,
    # issue #22). Raises ConfigEntryNotReady on a genuine shortfall.
    await _async_wait_for_helper_registration(hass, entry, runtime_data)

    _LOGGER.info(
        "✅ %s helper entities registered",
        runtime_data.registered_entity_count,
    )

    try:
        # ========== PHASE 2: CREATE CHARGER CONTROLLER (Centralized Charger Control) ==========
        _LOGGER.info("🔌 Phase 2: Creating Charger Controller")
        charger_controller = ChargerController(
            hass, entry.entry_id, entry.data, runtime_data=runtime_data
        )
        try:
            await charger_controller.async_setup()
            _LOGGER.info("✅ Charger Controller setup complete")
            runtime_data.charger_controller = charger_controller
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Charger Controller: {e}")
            _LOGGER.exception("Charger Controller setup error details:")
            raise

        # ========== PHASE 2.5: CREATE EV SOC MONITOR (Cache Reliability Layer) ==========
        _LOGGER.info("⏳ Phase 2.5: Creating EV SOC Monitor (cache reliability)")
        ev_soc_monitor = EVSOCMonitor(hass, entry.entry_id, entry.data, runtime_data=runtime_data)
        runtime_data.ev_soc_monitor = ev_soc_monitor
        try:
            await ev_soc_monitor.async_setup()
            _LOGGER.info("✅ EV SOC Monitor setup complete")
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up EV SOC Monitor: {e}")
            _LOGGER.exception("EV SOC Monitor setup error details:")
            raise

        # ========== PHASE 3: CREATE AUTOMATION COORDINATOR ==========
        _LOGGER.info("🔧 Phase 3: Creating Automation Coordinator")
        coordinator = AutomationCoordinator(hass, entry.entry_id, runtime_data=runtime_data)
        _LOGGER.info("✅ Automation Coordinator created")
        runtime_data.coordinator = coordinator

        # ========== PHASE 3.5: CREATE DIAGNOSTIC MANAGER ==========
        _LOGGER.info("🩺 Phase 3.5: Creating Diagnostic Manager")
        diagnostic_manager = DiagnosticManager(hass, entry.entry_id, runtime_data)
        runtime_data.diagnostic_manager = diagnostic_manager
        await diagnostic_manager.async_setup()
        _LOGGER.info("✅ Diagnostic Manager setup complete")

        # ========== PHASE 4: CREATE PRIORITY BALANCER (Independent Component) ==========
        _LOGGER.info("⚖️  Phase 4: Creating Priority Balancer")
        priority_balancer = PriorityBalancer(
            hass, entry.entry_id, entry.data, runtime_data=runtime_data
        )
        runtime_data.priority_balancer = priority_balancer
        try:
            await priority_balancer.async_setup()
            _LOGGER.info("✅ Priority Balancer setup complete")
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Priority Balancer: {e}")
            _LOGGER.exception("Priority Balancer setup error details:")
            raise

        # ========== PHASE 5: CREATE NIGHT SMART CHARGE (depends on Priority Balancer & Charger Controller) ==========
        _LOGGER.info("🌙 Phase 5: Creating Night Smart Charge")
        night_smart_charge = NightSmartCharge(
            hass,
            entry.entry_id,
            entry.data,
            priority_balancer,
            charger_controller,
            runtime_data=runtime_data,
            coordinator=coordinator,
        )
        try:
            await night_smart_charge.async_setup()
            _LOGGER.info("✅ Night Smart Charge setup complete")
            runtime_data.night_smart_charge = night_smart_charge
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Night Smart Charge: {e}")
            _LOGGER.exception("Night Smart Charge setup error details:")
            night_smart_charge = None

        # ========== PHASE 5.5: CREATE BOOST CHARGE ==========
        _LOGGER.info("⚡ Phase 5.5: Creating Boost Charge")
        boost_charge = BoostCharge(
            hass,
            entry.entry_id,
            entry.data,
            priority_balancer,
            charger_controller,
            runtime_data=runtime_data,
            coordinator=coordinator,
            night_smart_charge=night_smart_charge,
        )
        try:
            await boost_charge.async_setup()
            _LOGGER.info("✅ Boost Charge setup complete")
            runtime_data.boost_charge = boost_charge
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Boost Charge: {e}")
            _LOGGER.exception("Boost Charge setup error details:")
            boost_charge = None

        # ========== PHASE 6: CREATE SMART BLOCKER (depends on Night Smart Charge & Charger Controller) ==========
        _LOGGER.info("🚫 Phase 6: Creating Smart Charger Blocker")
        smart_blocker = SmartChargerBlocker(
            hass,
            entry.entry_id,
            entry.data,
            night_smart_charge,
            charger_controller,
            runtime_data=runtime_data,
            coordinator=coordinator,
            boost_charge=boost_charge,
        )
        try:
            await smart_blocker.async_setup()
            _LOGGER.info("✅ Smart Charger Blocker setup complete")
            runtime_data.smart_blocker = smart_blocker
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Smart Charger Blocker: {e}")
            _LOGGER.exception("Smart Blocker setup error details:")
            smart_blocker = None

        # ========== PHASE 6.25: CREATE MANUAL STOP CONTROL (v2.10.0 — issue #55) ==========
        # Owns the behavioural half of switch.evsc_stop_charging: instant stop on
        # toggle-on plus a periodic hold. The coordinator veto that denies every
        # automation turn_on lives in AutomationCoordinator and needs no wiring.
        _LOGGER.info("⛔ Phase 6.25: Creating Manual Stop control")
        manual_stop = ManualStopControl(
            hass,
            entry.entry_id,
            entry.data,
            charger_controller,
            runtime_data=runtime_data,
            coordinator=coordinator,
        )
        runtime_data.manual_stop = manual_stop
        try:
            await manual_stop.async_setup()
            _LOGGER.info("✅ Manual Stop control setup complete")
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Manual Stop control: {e}")
            _LOGGER.exception("Manual Stop setup error details:")
            manual_stop = None
            runtime_data.manual_stop = None

        # ========== PHASE 6.5: CREATE HYBRID INVERTER MODE (v1.8.0 — issue #20) ==========
        # Curtailment discovery sub-module driven by Solar Surplus ticks. Must be
        # created BEFORE SolarSurplusAutomation so we can pass the reference in,
        # then injected with a back-reference to Solar Surplus immediately after.
        _LOGGER.info("🧪 Phase 6.5: Creating Hybrid Inverter Mode")
        hybrid_mode = HybridInverterMode(
            hass,
            entry.entry_id,
            entry.data,
            charger_controller=charger_controller,
            priority_balancer=priority_balancer,
            runtime_data=runtime_data,
            coordinator=coordinator,
        )
        try:
            await hybrid_mode.async_setup()
            _LOGGER.info("✅ Hybrid Inverter Mode setup complete")
            runtime_data.hybrid_mode = hybrid_mode
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Hybrid Inverter Mode: {e}")
            _LOGGER.exception("Hybrid Inverter Mode setup error details:")
            hybrid_mode = None

        # ========== PHASE 7: CREATE SOLAR SURPLUS (depends on Priority Balancer & Charger Controller) ==========
        _LOGGER.info("☀️  Phase 7: Creating Solar Surplus automation")
        solar_surplus = SolarSurplusAutomation(
            hass,
            entry.entry_id,
            entry.data,
            priority_balancer,
            charger_controller,
            runtime_data=runtime_data,
            night_smart_charge=night_smart_charge,
            coordinator=coordinator,
            boost_charge=boost_charge,
            hybrid_mode=hybrid_mode,
        )
        try:
            await solar_surplus.async_setup()
            _LOGGER.info("✅ Solar Surplus automation setup complete")
            runtime_data.solar_surplus = solar_surplus
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Solar Surplus: {e}")
            _LOGGER.exception("Solar Surplus setup error details:")
            solar_surplus = None

        # Inject back-reference into Hybrid Mode (needed for _acquire_control)
        if hybrid_mode is not None and solar_surplus is not None:
            hybrid_mode.set_solar_surplus_owner(solar_surplus)

        if boost_charge:
            boost_charge.set_related_automations(
                night_smart_charge=night_smart_charge,
                solar_surplus=solar_surplus,
            )

        # ========== PHASE 7.25: CREATE LIVE ACTIVITY MONITOR ==========
        _LOGGER.info("📱 Phase 7.25: Creating Live Activity monitor")
        live_activity_monitor = EVChargingLiveActivityMonitor(
            hass,
            entry.entry_id,
            entry.data,
            runtime_data,
        )
        try:
            await live_activity_monitor.async_setup()
            _LOGGER.info("✅ Live Activity monitor setup complete")
            runtime_data.live_activity_monitor = live_activity_monitor
        except Exception as e:
            _LOGGER.error(f"❌ Failed to set up Live Activity monitor: {e}")
            _LOGGER.exception("Live Activity monitor setup error details:")
            live_activity_monitor = None

        # ========== PHASE 7.5: SETUP FILE LOGGING (v1.3.25) ==========
        _LOGGER.info("📝 Phase 7.5: Setting up file logging manager")

        # Collect all EVSCLogger instances from components
        evsc_loggers = [
            charger_controller.logger,
            priority_balancer.logger,
        ]

        if night_smart_charge:
            evsc_loggers.append(night_smart_charge.logger)
        if smart_blocker:
            evsc_loggers.append(smart_blocker.logger)
        if solar_surplus:
            evsc_loggers.append(solar_surplus.logger)
        if boost_charge:
            evsc_loggers.append(boost_charge.logger)
        if hybrid_mode:
            evsc_loggers.append(hybrid_mode.logger)
        if live_activity_monitor:
            evsc_loggers.append(live_activity_monitor.logger)
        evsc_loggers.append(telemetry_logger)

        # Setup log manager with toggle listener
        log_manager = LogManager(hass, entry.entry_id, runtime_data=runtime_data)
        runtime_data.log_manager = log_manager
        await log_manager.async_setup(evsc_loggers)
        await diagnostic_manager.async_refresh()
    except Exception:
        await _async_cleanup_partial_setup(runtime_data)
        entry.runtime_data = None
        raise

    _LOGGER.info(f"✅ Log manager setup complete ({len(evsc_loggers)} loggers)")

    # ========== PHASE 8: STORE REFERENCES ==========
    _LOGGER.info("💾 Phase 8: Storing component references")
    runtime_data.charger_controller = charger_controller
    runtime_data.ev_soc_monitor = ev_soc_monitor
    runtime_data.coordinator = coordinator
    runtime_data.priority_balancer = priority_balancer
    runtime_data.night_smart_charge = night_smart_charge
    runtime_data.boost_charge = boost_charge
    runtime_data.smart_blocker = smart_blocker
    runtime_data.manual_stop = manual_stop
    runtime_data.solar_surplus = solar_surplus
    runtime_data.hybrid_mode = hybrid_mode
    runtime_data.live_activity_monitor = live_activity_monitor
    runtime_data.log_manager = log_manager
    runtime_data.diagnostic_manager = diagnostic_manager

    # The resource allows manual card installation even without a dashboard.
    # Prepare a hidden builder for the button, without creating a dashboard.
    try:
        await async_ensure_resource(hass)
        if await async_prepare_dashboard_builder(hass, entry):
            if entry.data.get(CONF_DASHBOARD_BUILD_REQUESTED) is True:
                async_offer_dashboard_builder(hass, entry)
    except Exception:
        _LOGGER.exception("Could not prepare the optional dashboard builder")

    # An explicit setup request is only an invitation to open the builder, not
    # authorization to impersonate an administrator or recreate on restart.
    if CONF_DASHBOARD_BUILD_REQUESTED in entry.data:
        data = dict(entry.data)
        data.pop(CONF_DASHBOARD_BUILD_REQUESTED)
        hass.config_entries.async_update_entry(entry, data=data)

    entry.async_on_unload(entry.add_update_listener(_reload_on_update))

    # ========== PHASE 9: ANONYMOUS TELEMETRY ==========
    # Previous attempts (v1.6.10/v1.6.11) tried to defer the first ping until HA
    # reached CoreState.running via async_at_start(), but on some installations
    # EVENT_HOMEASSISTANT_STARTED is never emitted during the integration's
    # lifetime (log confirms hass.state=NOT_RUNNING at setup and the callback
    # never fires even though the event loop is clearly active).
    #
    # New strategy — no state gating, just fire-and-forget with two layers:
    #   1. Schedule the first ping ~30s after setup via async_call_later. This
    #      gives HA time to finish bootstrapping network components without
    #      depending on any core-state transition.
    #   2. telemetry.py has 5 retries × 60s delay, so even if the network isn't
    #      ready at t=30s the ping survives up to ~5 minutes.
    #   3. Daily timer runs every TELEMETRY_PING_INTERVAL_HOURS regardless.
    if not entry.data.get(CONF_TELEMETRY_ENABLED, DEFAULT_TELEMETRY_ENABLED):
        _LOGGER.info(
            "📊 Phase 9: Telemetry disabled (opt-in, default off) — nothing is sent"
        )
        _LOGGER.info("=" * 64)
        _LOGGER.info(f"✅ EV Smart Charger v{VERSION} - Setup completed successfully!")
        _LOGGER.info("=" * 64)
        return True

    _LOGGER.info("📊 Phase 9: Scheduling telemetry ping")
    telemetry_logger.info(f"📊 Phase 9 reached — hass.state={hass.state}")

    @callback
    def _fire_startup_ping(_now=None) -> None:
        """Fire telemetry ping (called ~30s after setup by async_call_later)."""
        telemetry_logger.info(
            f"📊 Startup ping timer fired at {dt_util.now().isoformat()} — "
            "creating telemetry task"
        )
        try:
            hass.async_create_task(send_telemetry_ping(hass))
            telemetry_logger.info("📊 Telemetry task created successfully")
        except Exception as err:
            telemetry_logger.info(f"📊 ❌ Failed to create telemetry task: {err}")
            _LOGGER.exception("Failed to schedule telemetry ping")

    try:
        cancel_startup = async_call_later(hass, 30, _fire_startup_ping)
        entry.async_on_unload(cancel_startup)
        telemetry_logger.info(
            "📊 Startup ping scheduled via async_call_later (30s delay)"
        )
    except Exception as err:
        telemetry_logger.info(f"📊 ❌ async_call_later failed: {err}")
        _LOGGER.exception("Failed to schedule startup telemetry ping")

    @callback
    def _schedule_daily_ping(_now=None) -> None:
        telemetry_logger.info("📊 Daily ping timer fired")
        hass.async_create_task(send_telemetry_ping(hass))

    entry.async_on_unload(
        async_track_time_interval(
            hass,
            _schedule_daily_ping,
            timedelta(hours=TELEMETRY_PING_INTERVAL_HOURS),
        )
    )
    telemetry_logger.info(
        f"📊 Daily ping timer registered ({TELEMETRY_PING_INTERVAL_HOURS}h interval)"
    )

    _LOGGER.info("=" * 64)
    _LOGGER.info(f"✅ EV Smart Charger v{VERSION} - Setup completed successfully!")
    _LOGGER.info("=" * 64)

    return True


async def _reload_on_update(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the integration when config entry is updated."""
    _LOGGER.info("🔄 Configuration updated - reloading integration")
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the stored Live Activity state with the entry (v2.19.0)."""
    try:
        await Store(
            hass,
            LIVE_ACTIVITY_STORAGE_VERSION,
            f"{DOMAIN}.{entry.entry_id}.live_activity",
        ).async_remove()
    except Exception as err:  # noqa: BLE001 - best-effort cleanup
        _LOGGER.debug("Could not delete the Live Activity state: %s", err)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    _LOGGER.info("=" * 64)
    _LOGGER.info("🔄 EV Smart Charger - Starting unload")
    _LOGGER.info("=" * 64)

    runtime_data = get_runtime_data(entry)

    # Remove automations in reverse order (opposite of setup)
    live_activity_monitor = runtime_data.live_activity_monitor
    if live_activity_monitor:
        _LOGGER.info("🗑️  Removing Live Activity monitor")
        await live_activity_monitor.async_remove()

    solar_surplus = runtime_data.solar_surplus
    if solar_surplus:
        _LOGGER.info("🗑️  Removing Solar Surplus automation")
        await solar_surplus.async_remove()

    hybrid_mode = runtime_data.hybrid_mode
    if hybrid_mode:
        _LOGGER.info("🗑️  Removing Hybrid Inverter Mode")
        await hybrid_mode.async_remove()

    smart_blocker = runtime_data.smart_blocker
    if smart_blocker:
        _LOGGER.info("🗑️  Removing Smart Charger Blocker")
        await smart_blocker.async_remove()

    manual_stop = runtime_data.manual_stop
    if manual_stop:
        _LOGGER.info("🗑️  Removing Manual Stop control")
        await manual_stop.async_remove()

    boost_charge = runtime_data.boost_charge
    if boost_charge:
        _LOGGER.info("🗑️  Removing Boost Charge")
        await boost_charge.async_remove()

    night_smart_charge = runtime_data.night_smart_charge
    if night_smart_charge:
        _LOGGER.info("🗑️  Removing Night Smart Charge")
        await night_smart_charge.async_remove()

    priority_balancer = runtime_data.priority_balancer
    if priority_balancer:
        _LOGGER.info("🗑️  Removing Priority Balancer")
        await priority_balancer.async_remove()

    diagnostic_manager = runtime_data.diagnostic_manager
    if diagnostic_manager:
        _LOGGER.info("🗑️  Removing Diagnostic Manager")
        await diagnostic_manager.async_remove()

    log_manager = runtime_data.log_manager
    if log_manager:
        _LOGGER.info("🗑️  Removing Log Manager")
        await log_manager.async_remove()

    ev_soc_monitor = runtime_data.ev_soc_monitor
    if ev_soc_monitor:
        _LOGGER.info("🗑️  Removing EV SOC Monitor")
        await ev_soc_monitor.async_remove()

    charger_controller = runtime_data.charger_controller
    if charger_controller:
        _LOGGER.info("🗑️  Removing Charger Controller")
        # ChargerController doesn't need explicit cleanup, just logging

    # Unload platforms
    _LOGGER.info("🗑️  Unloading platforms")
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    # Leave all real dashboards and their resource alone. Only release our
    # temporary, separately named builder panel and its notification.
    if unload_ok:
        async_remove_dashboard_builder(hass, entry)
        entry.runtime_data = None
        _LOGGER.info("=" * 64)
        _LOGGER.info("✅ EV Smart Charger - Unloaded successfully")
        _LOGGER.info("=" * 64)
    else:
        _LOGGER.error("❌ Failed to unload some platforms")

    return unload_ok
