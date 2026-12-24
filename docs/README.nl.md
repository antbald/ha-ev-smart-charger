# EV Smart Charger handleiding (Nederlands)

Deze gids is de Nederlandstalige instappagina voor installatie, configuratie en dagelijks gebruik van EV Smart Charger.

## Installatie

### HACS

1. Open **HACS** in Home Assistant.
2. Ga naar **Integrations**.
3. Voeg `https://github.com/antbald/ha-ev-smart-charger` toe als custom repository.
4. Kies categorie **Integration**.
5. Zoek naar **EV Smart Charger** en installeer de integratie.
6. Herstart Home Assistant.

### Handmatige installatie

1. Download de laatste release van GitHub.
2. Pak de map `custom_components/ev_smart_charger` uit.
3. Kopieer die naar `/config/custom_components/ev_smart_charger/`.
4. Herstart Home Assistant.

## Configuratie

De configuratiewizard bestaat uit 6 stappen:

1. Geef de integratie een herkenbare naam.
2. Koppel de entiteiten van de lader: aan/uit-bediening en stroomregeling. De statussensor is optioneel, maar sterk aanbevolen bij gebruik van start- / stopknoppen. De aan/uit-bediening is óf een schakelaar óf (sinds v2.14.0) een paar start- / stopknoppen, bijvoorbeeld bij een Growatt THOR: laat dan de schakelaar leeg en koppel beide knoppen.
3. Koppel de energiesensoren: EV-SOC, thuisbatterij-SOC, zonneproductie, woningverbruik en netafname.
4. Voeg optioneel een sensor voor de zonneverwachting toe voor Night Smart Charge.
5. Kies optioneel mobiele notify-services en de persoonsentiteit van de auto-eigenaar.
6. Stel optioneel EV-batterijcapaciteit en een helper voor het energieverwachtingsdoel in.

Na de installatie maakt de integratie automatisch helper-entiteiten aan voor schakelaars, getallen, tijden, selecties en diagnostische sensoren.

## Belangrijkste entiteiten

- `switch.evsc_forza_ricarica`: handmatige override om laden direct toe te staan.
- `switch.evsc_boost_charge_enabled`: start een boostsessie met vaste stroom en automatisch stopdoel.
- `switch.evsc_night_smart_charge_enabled`: schakelt nachtelijk slim laden in.
- `select.evsc_charging_profile`: kies tussen `manual` en `solar_surplus`.
- `number.evsc_grid_import_threshold`: drempel voor netafname in Solar Surplus.
- `number.evsc_home_battery_min_soc`: minimale SOC van de thuisbatterij.
- `time.evsc_night_charge_time`: starttijd van Night Smart Charge.
- `sensor.evsc_priority_daily_state`: huidige prioriteit tussen EV en woning.

## Dashboardgebruik

De meegeleverde Lovelace-card bundelt de belangrijkste bediening:

- hoofdschakelaars voor Force Charge, Boost Charge en Night Smart Charge
- directe aanpassing van laadstroom, drempels en vertragingen
- live metrics voor EV, thuisbatterij, netafname en zonnevermogen
- diagnostische tegels voor automatiseringen en Solar Surplus

Gebruik `entity_prefix` om de card aan de juiste config entry te koppelen. Extra live metrics zoals laadvermogen of EV-SOC kunnen optioneel via aparte entity-id's worden gekoppeld.

## Laadmodi en automatiseringen

### Manual

Geen automatisering. Je regelt laden volledig zelf.

### Solar Surplus

Laadt alleen met overtollige zonne-energie en verlaagt of stopt laden wanneer netafname optreedt. Zonder net (`grid_available` uit) en zonder overschot stopt de lader sinds v2.15.0 in één keer.

### Night Smart Charge

Controleert op het ingestelde tijdstip de zonneverwachting voor de volgende dag en kiest dan:

- **Home Battery** als de verwachting hoog genoeg is
- **Grid** als de verwachting te laag is

Car Ready-flags per weekdag bepalen of de auto de volgende ochtend echt klaar moet zijn.

Sinds v2.18.1 beëindigt Night Smart Charge (net- en batterijmodus) de sessie en schakelt de lader uit wanneer de gemeten laadstroom op nul blijft, ook bij status `charger_wait` (vereist een laadvermogensensor). Hybrid-modus keurt een test zonder ladende auto niet meer goed, en Solar Surplus herhaalt de overdracht bij zonsondergang niet meer elke minuut.

Sinds v2.19.1 toont de iOS Live Activity geen afteltimer meer (die verving de tekst met doel en laadsnelheid). Sinds v2.19.0 wordt het percentage per punt bijgewerkt (hooguit elke 5 minuten) en vult de balk zich richting het doel van de dag (vol = auto klaar). Boost starten geeft nog maar één melding en na een herstart van Home Assistant blijft de open kaart stil bijwerken.

Sinds v2.18.2 maken updates van de iOS Live Activity geen geluid meer en wekken ze het scherm niet wanneer de telefoon ze als gewone melding ontvangt; alleen de start van de kaart kan een melding geven.

Sinds v2.18.0 gebruikt de iOS Live Activity het doorschijnende systeemmateriaal (Liquid Glass) en krijgen pictogram en voortgangsbalk de kleur van de laadmodus: groen (zonne-overschot/normaal), rood (Boost), paars (Night Smart Charge), oranje (geforceerd laden).

Sinds v2.17.0 geldt de car-ready-garantie: met Car Ready AAN voor de doeldag (de dag van de car-ready-deadline) wordt het minimum van de thuisbatterij genegeerd en blijft het laden doorgaan (met één informatieve melding), blijft het nachtvenster open tot de car-ready-tijd, volgen Car Ready-vlag en EV-doel de doeldag in plaats van de kalenderdag, stopt de netafnamebeveiliging de lader nooit en schakelt de sessie van batterij naar net (of waarschuwt) als de deadline in gevaar is. Met Car Ready UIT verandert er niets. Sinds v2.16.3 start Grid-modus niet zolang het net ontbreekt en wacht het na terugkeer 3 minuten stabiel net; Hybrid-modus respecteert de maximale ampèrage-limieten. Sinds v2.15.0 beëindigt een korte netuitval de nacht niet meer: in Grid-modus pauzeert het laden en het hervat zodra het net 3 minuten stabiel is.

### Boost Charge

Start een handmatige laadsessie met vaste stroom en stopt automatisch zodra het ingestelde EV-SOC is bereikt.

Sinds v2.15.0 heeft Boost drie beveiligingen, elk met een eigen schakelaar: thuisbatterijbeveiliging (standaard aan, stopt op de minimum-SOC als het net de lading niet levert), pauzeren bij netuitval (standaard uit) en bewaking van een vastgelopen EV-SOC (standaard uit).

### Smart Charger Blocker

Blokkeert nachtelijk laden buiten het toegestane venster en kan meldingen sturen wanneer laden automatisch wordt gestopt.

## Eenvoudige probleemoplossing

- Controleer of de gekoppelde lader-entiteiten handmatig werken in Home Assistant.
- Controleer of de statussensor exact `charger_charging`, `charger_free`, `charger_end` of `charger_wait` rapporteert.
- Controleer of netafname en zonneproductie de juiste eenheden gebruiken.
- Controleer of mobiele `notify.mobile_app_*`-services beschikbaar zijn als meldingen niet aankomen.
- Gebruik de diagnostische sensoren en logpad-sensor om runtimegedrag te controleren.

## Verdere documentatie

- Voor Engelstalige installatie- en productdocumentatie: [README](../README.md)
- Voor interne architectuur en onderhoud: [Documentation index](README.md)
