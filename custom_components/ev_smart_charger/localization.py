"""Runtime localization helpers for EV Smart Charger."""
from __future__ import annotations

from homeassistant.core import HomeAssistant

DEFAULT_RUNTIME_LANGUAGE = "en"

RUNTIME_TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        "common.error_label": "Error",
        "common.not_available_short": "N/A",
        "common.reason_label": "Reason",
        "common.time_label": "Time",
        "mode.battery": "Home Battery",
        "mode.grid": "Grid",
        "priority.EV": "EV",
        "priority.EV_Free": "EV Free",
        "priority.Home": "Home",
        "mobile.smart_blocker.message": (
            "EV charging stopped because it is outside the configured charging window\n\n"
            "Reason: {reason}\n"
            "Time: {time}"
        ),
        "mobile.priority_change.message": (
            "Priority changed: {priority_label}\n\n"
            "EV: {ev_soc:.1f}% (target: {ev_target}%)\n"
            "Home: {home_soc:.1f}% (target: {home_target}%)\n\n"
            "Reason: {reason}"
        ),
        "mobile.night_charge.message_with_forecast": (
            "EV charging started via {mode_label}\n\n"
            "Tomorrow solar forecast: {forecast:.1f} kWh\n"
            "{reason}\n"
            "Amperage: {amperage}A\n"
            "Time: {time}"
        ),
        "mobile.night_charge.message_without_forecast": (
            "EV charging started via {mode_label}\n\n"
            "{reason}\n"
            "Amperage: {amperage}A\n"
            "Time: {time}"
        ),
        "mobile.night_charge_home_battery_override.message": (
            "Car ready by {time}: charging continues although the home battery "
            "is at {soc}% (below the {min}% minimum)."
        ),
        "mobile.night_charge_deadline_at_risk.message": (
            "EV may not reach {target}% by {time}: the remaining time at the "
            "current charging power is not enough."
        ),
        "mobile.night_charge_skipped.message": (
            "Night Smart Charge skipped\n\n"
            "{reason}\n"
            "Time: {time}"
        ),
        "night_charge.reason.preserve_home_battery": (
            "Preserve Home Battery is enabled and the car is not required by morning. "
            "Overnight charging is skipped to avoid unnecessary home battery cycles."
        ),
        "mobile.boost_started.message": (
            "EV boost charge started\n\n"
            "EV: {start_soc:.1f}%\n"
            "Boost target: {target_soc}%\n"
            "Amperage: {amperage}A\n"
            "Time: {time}"
        ),
        "mobile.boost_completed.message": (
            "EV boost charge completed\n\n"
            "Final EV: {end_soc_label}\n"
            "Boost target: {target_soc_label}\n"
            "Reason: {reason}\n"
            "Returning to automatic mode."
        ),
        "mobile.hybrid_mode_started.message": (
            "🧪 Hybrid Inverter Mode: probing for hidden solar headroom\n\n"
            "Your home battery looks full and grid import is low. Testing if "
            "the inverter is curtailing PV production by starting the charger "
            "at 6A and observing the grid.\n\n"
            "Time: {time}"
        ),
        "live_activity.title": "EV Charging",
        "live_activity.mode.boost": "Boost",
        "live_activity.mode.night_battery": "Night · Home Battery",
        "live_activity.mode.night_grid": "Night · Grid",
        "live_activity.mode.solar_surplus": "Solar Surplus",
        "live_activity.mode.force_charge": "Force Charge",
        "live_activity.mode.charging": "Charging",
        "live_activity.status.waiting": "Waiting",
        "live_activity.status.complete": "Complete",
        "live_activity.status.idle": "Idle",
        "live_activity.target": "Target {target}",
        "live_activity.speed_unknown": "Speed n/a",
        "live_activity.target_unknown": "No target",
        "boost.reason.manual_stop": "Boost manually disabled",
        "boost.reason.schedule_end_time": "Scheduled end time reached",
        "boost.reason.schedule_disabled": "Schedule Boost Charge disabled mid-session",
        "boost.reason.missing_configuration": "Unable to start Boost Charge: incomplete configuration.",
        "boost.reason.missing_soc": "Unable to start Boost Charge: EV SOC unavailable.",
        "boost.reason.not_started_target_reached": (
            "The configured SOC target has already been reached.\n\n"
            "Current SOC: {current_soc:.1f}%\n"
            "Boost target: {target_soc}%"
        ),
        "boost.reason.coordinator_denied": "Unable to start Boost Charge: {reason}",
        "boost.reason.start_failed": "Unable to start boost charging.",
        "boost.reason.command_rejected": (
            "Unable to start Boost Charge: the charger did not accept the command."
        ),
        "boost.reason.session_config_missing": (
            "Boost configuration became unavailable during the session."
        ),
        "boost.reason.session_soc_missing": "EV SOC unavailable for 60 seconds.",
        "boost.reason.home_battery_floor": "Home battery protection: home battery at {home_soc}% (minimum {home_min}%) while the grid was not supplying the charge.",
        "boost.reason.home_soc_missing": "Home battery protection: home battery SOC unavailable for 60 seconds.",
        "boost.reason.ev_soc_stale": "EV SOC has not changed for {minutes} minutes while charging (stuck at {soc}%).",
        "boost.reason.target_reached": "SOC target reached ({current_soc:.1f}% >= {target_soc}%)",
        "boost.title.not_started": "Boost Charge not started",
        "boost.title.completed": "Boost Charge completed",
        "boost.title.stopped": "Boost Charge stopped",
        "boost.message.completed": (
            "The Boost session completed successfully.\n\n"
            "Reason: {reason}\n"
            "Returning to automatic mode."
        ),
        "boost.message.stopped": (
            "The Boost session was interrupted.\n\n"
            "Reason: {reason}\n"
            "Returning to automatic mode."
        ),
        "smart_blocker.title.blocked": "Charging Blocked",
        "smart_blocker.message.blocked": (
            "Charging has been automatically blocked.\n\n"
            "To override this behavior, enable 'Force Charge' or disable 'Smart Charger Blocker'.\n\n"
            "**Continuous monitoring:** Any external attempt to re-enable charging will be immediately blocked."
        ),
        "smart_blocker.title.blocking_failed": "Blocking Failed",
        "smart_blocker.message.blocking_failed": (
            "Failed to block charging.\n\n"
            "Please check:\n"
            "- Charger switch entity is functioning\n"
            "- No conflicting automations\n"
            "- Charger hardware status"
        ),
        "smart_blocker.additional.reason": "Reason",
        "smart_blocker.additional.timestamp": "Timestamp",
        "priority_balancer.disabled.title": "Battery protection inactive",
        "priority_balancer.disabled.message": (
            "The Priority Balancer is **disabled**, but you have configured home "
            "battery SOC targets.\n\n"
            "While it is off, Solar Surplus charges the EV from solar **without** "
            "honouring those targets — your home battery is not protected and can "
            "be drained below the level you set.\n\n"
            "Enable **Priority Balancer** (Dashboard → Settings → Safety, or the "
            "`evsc_priority_balancer_enabled` switch) to restore battery protection."
        ),
    },
    "it": {
        "common.error_label": "Errore",
        "common.not_available_short": "N/D",
        "common.reason_label": "Motivo",
        "common.time_label": "Ora",
        "mode.battery": "Batteria domestica",
        "mode.grid": "Rete elettrica",
        "priority.EV": "EV",
        "priority.EV_Free": "EV Free",
        "priority.Home": "Casa",
        "mobile.smart_blocker.message": (
            "Ricarica EV interrotta perche' fuori dalla finestra di ricarica configurata\n\n"
            "Motivo: {reason}\n"
            "Ora: {time}"
        ),
        "mobile.priority_change.message": (
            "Priorita' cambiata: {priority_label}\n\n"
            "EV: {ev_soc:.1f}% (target: {ev_target}%)\n"
            "Casa: {home_soc:.1f}% (target: {home_target}%)\n\n"
            "Motivo: {reason}"
        ),
        "mobile.night_charge.message_with_forecast": (
            "Ricarica EV avviata tramite {mode_label}\n\n"
            "Previsione solare di domani: {forecast:.1f} kWh\n"
            "{reason}\n"
            "Amperaggio: {amperage}A\n"
            "Ora: {time}"
        ),
        "mobile.night_charge.message_without_forecast": (
            "Ricarica EV avviata tramite {mode_label}\n\n"
            "{reason}\n"
            "Amperaggio: {amperage}A\n"
            "Ora: {time}"
        ),
        "mobile.night_charge_home_battery_override.message": (
            "Auto pronta entro le {time}: la ricarica continua anche se la batteria "
            "di casa e' al {soc}% (sotto il minimo del {min}%)."
        ),
        "mobile.night_charge_deadline_at_risk.message": (
            "L'auto potrebbe non raggiungere il {target}% entro le {time}: il tempo "
            "rimasto alla potenza di ricarica attuale non basta."
        ),
        "mobile.night_charge_skipped.message": (
            "Night Smart Charge saltato\n\n"
            "{reason}\n"
            "Ora: {time}"
        ),
        "night_charge.reason.preserve_home_battery": (
            "Preserva batteria di casa e' attivo e l'auto non deve essere pronta al mattino. "
            "La ricarica notturna viene saltata per evitare cicli inutili della batteria domestica."
        ),
        "mobile.boost_started.message": (
            "Boost EV avviato\n\n"
            "EV: {start_soc:.1f}%\n"
            "Target Boost: {target_soc}%\n"
            "Amperaggio: {amperage}A\n"
            "Ora: {time}"
        ),
        "mobile.boost_completed.message": (
            "Boost EV completato\n\n"
            "EV finale: {end_soc_label}\n"
            "Target Boost: {target_soc_label}\n"
            "Motivo: {reason}\n"
            "Ritorno alla modalita' automatica in corso."
        ),
        "mobile.hybrid_mode_started.message": (
            "🧪 Hybrid Inverter Mode: cerco PV nascosto nell'inverter\n\n"
            "La batteria di casa sembra piena e l'import dalla rete e' basso. "
            "Testo se l'inverter sta limitando la produzione PV avviando il "
            "charger a 6A e osservando la rete.\n\n"
            "Ora: {time}"
        ),
        "live_activity.title": "Ricarica EV",
        "live_activity.mode.boost": "Boost",
        "live_activity.mode.night_battery": "Notte · Batteria casa",
        "live_activity.mode.night_grid": "Notte · Rete",
        "live_activity.mode.solar_surplus": "Surplus solare",
        "live_activity.mode.force_charge": "Forza ricarica",
        "live_activity.mode.charging": "In ricarica",
        "live_activity.status.waiting": "In attesa",
        "live_activity.status.complete": "Completata",
        "live_activity.status.idle": "Inattiva",
        "live_activity.target": "Obiettivo {target}",
        "live_activity.speed_unknown": "Potenza n/d",
        "live_activity.target_unknown": "Nessun obiettivo",
        "boost.reason.manual_stop": "Boost disattivato manualmente",
        "boost.reason.schedule_end_time": "Orario di fine schedulato raggiunto",
        "boost.reason.schedule_disabled": "Schedule Boost Charge disabilitato a sessione in corso",
        "boost.reason.missing_configuration": (
            "Impossibile avviare Boost Charge: configurazione incompleta."
        ),
        "boost.reason.missing_soc": "Impossibile avviare Boost Charge: SOC EV non disponibile.",
        "boost.reason.not_started_target_reached": (
            "Il target SOC configurato e' gia' stato raggiunto.\n\n"
            "SOC attuale: {current_soc:.1f}%\n"
            "Target Boost: {target_soc}%"
        ),
        "boost.reason.coordinator_denied": "Impossibile avviare Boost Charge: {reason}",
        "boost.reason.start_failed": "Impossibile avviare la ricarica Boost.",
        "boost.reason.command_rejected": (
            "Impossibile avviare Boost Charge: il charger non ha accettato il comando."
        ),
        "boost.reason.session_config_missing": (
            "Configurazione Boost non disponibile durante la sessione."
        ),
        "boost.reason.session_soc_missing": "SOC EV non disponibile per 60 secondi.",
        "boost.reason.home_battery_floor": "Protezione batteria casa: batteria al {home_soc}% (minimo {home_min}%) mentre la rete non alimentava la ricarica.",
        "boost.reason.home_soc_missing": "Protezione batteria casa: SOC della batteria di casa non disponibile per 60 secondi.",
        "boost.reason.ev_soc_stale": "Il SOC EV non è cambiato per {minutes} minuti durante la ricarica (fermo al {soc}%).",
        "boost.reason.target_reached": "Target SOC raggiunto ({current_soc:.1f}% >= {target_soc}%)",
        "boost.title.not_started": "Boost Charge non avviato",
        "boost.title.completed": "Boost Charge completato",
        "boost.title.stopped": "Boost Charge terminato",
        "boost.message.completed": (
            "La sessione Boost si e' conclusa correttamente.\n\n"
            "Motivo: {reason}\n"
            "Ritorno alla modalita' automatica in corso."
        ),
        "boost.message.stopped": (
            "La sessione Boost e' stata interrotta.\n\n"
            "Motivo: {reason}\n"
            "Ritorno alla modalita' automatica in corso."
        ),
        "smart_blocker.title.blocked": "Ricarica bloccata",
        "smart_blocker.message.blocked": (
            "La ricarica e' stata bloccata automaticamente.\n\n"
            "Per forzare questo comportamento, abilita 'Forza Ricarica' oppure disabilita 'Smart Charger Blocker'.\n\n"
            "**Monitoraggio continuo:** qualsiasi tentativo esterno di riattivare la ricarica verra' bloccato immediatamente."
        ),
        "smart_blocker.title.blocking_failed": "Blocco non riuscito",
        "smart_blocker.message.blocking_failed": (
            "Impossibile bloccare la ricarica.\n\n"
            "Controlla:\n"
            "- Il corretto funzionamento dello switch del charger\n"
            "- L'assenza di automazioni in conflitto\n"
            "- Lo stato hardware del charger"
        ),
        "smart_blocker.additional.reason": "Motivo",
        "smart_blocker.additional.timestamp": "Timestamp",
        "priority_balancer.disabled.title": "Protezione batteria inattiva",
        "priority_balancer.disabled.message": (
            "Il Priority Balancer è **disabilitato**, ma hai configurato dei target "
            "SOC per la batteria di casa.\n\n"
            "Mentre è spento, Solar Surplus carica l'EV dal solare **senza** "
            "rispettare quei target: la batteria di casa non è protetta e può essere "
            "scaricata sotto il livello che hai impostato.\n\n"
            "Abilita il **Priority Balancer** (Dashboard → Impostazioni → Safety, "
            "oppure lo switch `evsc_priority_balancer_enabled`) per ripristinare la "
            "protezione della batteria."
        ),
    },
    "nl": {
        "common.error_label": "Fout",
        "common.not_available_short": "n.v.t.",
        "common.reason_label": "Reden",
        "common.time_label": "Tijd",
        "mode.battery": "Thuisbatterij",
        "mode.grid": "Net",
        "priority.EV": "EV",
        "priority.EV_Free": "EV Free",
        "priority.Home": "Woning",
        "mobile.smart_blocker.message": (
            "EV-laden is gestopt omdat het buiten het ingestelde laadvenster valt\n\n"
            "Reden: {reason}\n"
            "Tijd: {time}"
        ),
        "mobile.priority_change.message": (
            "Prioriteit gewijzigd: {priority_label}\n\n"
            "EV: {ev_soc:.1f}% (doel: {ev_target}%)\n"
            "Woning: {home_soc:.1f}% (doel: {home_target}%)\n\n"
            "Reden: {reason}"
        ),
        "mobile.night_charge.message_with_forecast": (
            "EV-laden gestart via {mode_label}\n\n"
            "Zonneverwachting voor morgen: {forecast:.1f} kWh\n"
            "{reason}\n"
            "Stroomsterkte: {amperage}A\n"
            "Tijd: {time}"
        ),
        "mobile.night_charge.message_without_forecast": (
            "EV-laden gestart via {mode_label}\n\n"
            "{reason}\n"
            "Stroomsterkte: {amperage}A\n"
            "Tijd: {time}"
        ),
        "mobile.night_charge_home_battery_override.message": (
            "Auto klaar om {time}: het laden gaat door, ook al staat de thuisbatterij "
            "op {soc}% (onder het minimum van {min}%)."
        ),
        "mobile.night_charge_deadline_at_risk.message": (
            "De auto haalt mogelijk niet {target}% om {time}: de resterende tijd bij "
            "het huidige laadvermogen is niet genoeg."
        ),
        "mobile.night_charge_skipped.message": (
            "Slim nachtelijk laden overgeslagen\n\n"
            "{reason}\n"
            "Tijd: {time}"
        ),
        "night_charge.reason.preserve_home_battery": (
            "Thuisbatterij sparen is ingeschakeld en de auto hoeft 's ochtends niet klaar te zijn. "
            "Nachtelijk laden wordt overgeslagen om onnodige cycli van de thuisbatterij te voorkomen."
        ),
        "mobile.boost_started.message": (
            "EV-boostladen gestart\n\n"
            "EV: {start_soc:.1f}%\n"
            "Boostdoel: {target_soc}%\n"
            "Stroomsterkte: {amperage}A\n"
            "Tijd: {time}"
        ),
        "mobile.boost_completed.message": (
            "EV-boostladen voltooid\n\n"
            "Eind-EV: {end_soc_label}\n"
            "Boostdoel: {target_soc_label}\n"
            "Reden: {reason}\n"
            "Terugkeer naar automatische modus."
        ),
        "mobile.hybrid_mode_started.message": (
            "🧪 Hybrid Inverter Mode: zoekt verborgen zonne-overschot\n\n"
            "De thuisbatterij lijkt vol en netimport is laag. Testen of de "
            "omvormer PV-productie afknijpt door de lader op 6A te starten "
            "en het net te observeren.\n\n"
            "Tijd: {time}"
        ),
        "live_activity.title": "EV-laden",
        "live_activity.mode.boost": "Boost",
        "live_activity.mode.night_battery": "Nacht · Thuisbatterij",
        "live_activity.mode.night_grid": "Nacht · Net",
        "live_activity.mode.solar_surplus": "Zonne-overschot",
        "live_activity.mode.force_charge": "Laden forceren",
        "live_activity.mode.charging": "Laden",
        "live_activity.status.waiting": "Wachten",
        "live_activity.status.complete": "Voltooid",
        "live_activity.status.idle": "Inactief",
        "live_activity.target": "Doel {target}",
        "live_activity.speed_unknown": "Vermogen n.v.t.",
        "live_activity.target_unknown": "Geen doel",
        "boost.reason.manual_stop": "Boost handmatig uitgeschakeld",
        "boost.reason.schedule_end_time": "Gepland eindtijdstip bereikt",
        "boost.reason.schedule_disabled": "Schedule Boost Charge uitgeschakeld tijdens sessie",
        "boost.reason.missing_configuration": (
            "Boost Charge kan niet worden gestart: onvolledige configuratie."
        ),
        "boost.reason.missing_soc": "Boost Charge kan niet worden gestart: EV-SOC niet beschikbaar.",
        "boost.reason.not_started_target_reached": (
            "Het ingestelde SOC-doel is al bereikt.\n\n"
            "Huidige SOC: {current_soc:.1f}%\n"
            "Boostdoel: {target_soc}%"
        ),
        "boost.reason.coordinator_denied": "Boost Charge kan niet worden gestart: {reason}",
        "boost.reason.start_failed": "Boostladen kan niet worden gestart.",
        "boost.reason.command_rejected": (
            "Boost Charge kan niet worden gestart: de lader accepteerde de opdracht niet."
        ),
        "boost.reason.session_config_missing": (
            "De boostconfiguratie werd tijdens de sessie onbeschikbaar."
        ),
        "boost.reason.session_soc_missing": "EV-SOC 60 seconden niet beschikbaar.",
        "boost.reason.home_battery_floor": "Thuisbatterijbeveiliging: thuisbatterij op {home_soc}% (minimum {home_min}%) terwijl het net de lading niet leverde.",
        "boost.reason.home_soc_missing": "Thuisbatterijbeveiliging: SOC van de thuisbatterij 60 seconden niet beschikbaar.",
        "boost.reason.ev_soc_stale": "EV-SOC is {minutes} minuten niet veranderd tijdens het laden (vast op {soc}%).",
        "boost.reason.target_reached": "SOC-doel bereikt ({current_soc:.1f}% >= {target_soc}%)",
        "boost.title.not_started": "Boost Charge niet gestart",
        "boost.title.completed": "Boost Charge voltooid",
        "boost.title.stopped": "Boost Charge gestopt",
        "boost.message.completed": (
            "De boostsessie is succesvol afgerond.\n\n"
            "Reden: {reason}\n"
            "Terugkeer naar automatische modus."
        ),
        "boost.message.stopped": (
            "De boostsessie is onderbroken.\n\n"
            "Reden: {reason}\n"
            "Terugkeer naar automatische modus."
        ),
        "smart_blocker.title.blocked": "Laden geblokkeerd",
        "smart_blocker.message.blocked": (
            "Laden is automatisch geblokkeerd.\n\n"
            "Om dit gedrag te overrulen, schakel 'Force Charge' in of schakel 'Smart Charger Blocker' uit.\n\n"
            "**Continue bewaking:** elke externe poging om laden opnieuw in te schakelen wordt onmiddellijk geblokkeerd."
        ),
        "smart_blocker.title.blocking_failed": "Blokkeren mislukt",
        "smart_blocker.message.blocking_failed": (
            "Het laden kon niet worden geblokkeerd.\n\n"
            "Controleer:\n"
            "- Of de schakelaar van de lader werkt\n"
            "- Of er geen conflicterende automatiseringen zijn\n"
            "- De hardwarestatus van de lader"
        ),
        "smart_blocker.additional.reason": "Reden",
        "smart_blocker.additional.timestamp": "Tijdstip",
        "priority_balancer.disabled.title": "Batterijbescherming inactief",
        "priority_balancer.disabled.message": (
            "De Priority Balancer is **uitgeschakeld**, maar je hebt SOC-doelen voor "
            "de thuisbatterij ingesteld.\n\n"
            "Zolang hij uit staat laadt Solar Surplus de EV op zonne-energie "
            "**zonder** die doelen te respecteren — je thuisbatterij is niet "
            "beschermd en kan onder het ingestelde niveau worden ontladen.\n\n"
            "Schakel **Priority Balancer** in (Dashboard → Instellingen → Safety, of "
            "de schakelaar `evsc_priority_balancer_enabled`) om de batterijbescherming "
            "te herstellen."
        ),
    },
}


def get_runtime_language(hass: HomeAssistant) -> str:
    """Return the normalized Home Assistant language for runtime text."""
    raw_language = getattr(getattr(hass, "config", None), "language", None) or DEFAULT_RUNTIME_LANGUAGE
    normalized = raw_language.replace("_", "-").split("-", 1)[0].lower()
    if normalized in RUNTIME_TRANSLATIONS:
        return normalized
    return DEFAULT_RUNTIME_LANGUAGE


def translate_runtime(hass: HomeAssistant, key: str, **placeholders) -> str:
    """Translate runtime copy using Home Assistant language with English fallback."""
    language = get_runtime_language(hass)
    template = RUNTIME_TRANSLATIONS.get(language, {}).get(key)
    if template is None:
        template = RUNTIME_TRANSLATIONS[DEFAULT_RUNTIME_LANGUAGE].get(key)
    if template is None:
        return key
    return template.format(**placeholders)
