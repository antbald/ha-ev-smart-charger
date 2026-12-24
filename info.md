**EV Smart Charger — MVP**  
Sensore di stato + select per la modalità. Base per strategie di ricarica.

**v2.19.1** — Correzione Live Activity iOS: rimosso il conto alla rovescia, che su iOS prendeva il posto del testo con obiettivo e velocità di ricarica. La card torna a mostrare modalità, livello → obiettivo e velocità.

**v2.19.0** — Live Activity iOS: percentuale aggiornata a ogni punto (al massimo ogni 5 minuti), barra che si riempie verso l'obiettivo del giorno e testo con il livello (es. `62% → 80%`). L'avvio di Boost non genera più due avvisi e dopo un riavvio di Home Assistant la card aperta continua ad aggiornarsi in silenzio.

**v2.18.2** — Correzione Live Activity iOS: gli aggiornamenti della card (percentuale, modalità, potenza) non fanno più suonare il telefono né accendono lo schermo quando vengono consegnati come notifica normale. Solo l'avvio della card può emettere un avviso.

**v2.18.1** — Correzioni (issue #77, #78). Con un sensore di potenza di ricarica mappato, Night Smart Charge (rete e batteria) termina la sessione e spegne il caricatore se l'auto non assorbe energia, anche con stato `charger_wait`; Hybrid Inverter Mode non considera più riuscito un probe senza auto in carica. Solar Surplus non ripete più ogni minuto il passaggio al tramonto e di notte non tocca un caricatore che non gestisce.

**v2.18.0** — Live Activity iOS: card sulla Lock Screen con il materiale traslucido di sistema (Liquid Glass), icona e barra colorate in base alla modalità (verde normale/surplus solare, rossa Boost, viola Night Charge, arancione Forza Ricarica). La Dynamic Island mantiene lo stile di sistema.

**v2.17.0** — Garanzia "auto pronta" per Night Smart Charge (incidente notte 2026-12-05 → 06: sessione fermata dopo 50 s e auto a ~43% invece del 70%). Con *Car Ready* attivo per il giorno target la soglia minima della batteria di casa viene ignorata: la ricarica continua (con una notifica informativa), la finestra notturna resta aperta fino all'orario car-ready, il giorno target (flag e target EV) segue la scadenza e non il giorno di calendario, la protezione da import di rete non ferma mai il caricatore e, se la scadenza è a rischio, la sessione passa da batteria a rete o avvisa. Con Car Ready disattivato non cambia nulla.

**v2.16.3** — Correzioni (issue #69, #70). Hybrid Inverter Mode rispetta ora i limiti di amperaggio massimo solare e off-grid. Night Smart Charge in modalità rete non parte senza rete e, al ritorno della rete, attende 3 minuti di stabilità. Il testo della Live Activity (potenza, amperaggio, stato) si aggiorna ogni 5 minuti al massimo.

**v2.16.1** — Nessuna modifica al codice (release rigenerata dopo la validazione CI).

**v2.16.0** — La telemetria anonima è ora solo opt-in e disattivata di default (si abilita nel wizard o in Configura). Nessun altro cambiamento.

**v2.15.0** — Protezioni per blackout e batteria di casa (issue #66, #67, #68). Night Smart Charge non perde più l'intera notte per un breve blackout: in modalità rete si mette in pausa e riprende quando la rete è stabile da 3 minuti, e una finestra serale (es. 23:15) resta valida dopo mezzanotte. Solar Surplus senza rete e senza surplus ferma il charger in un colpo solo. Boost Charge ha tre protezioni con switch dedicati: soglia minima della batteria di casa (attiva di default), pausa opzionale senza rete e controllo opzionale del SOC EV bloccato.

**v2.14.0** — Supporto nativo per le wallbox comandate da **pulsanti Start / Stop** invece che da uno switch (es. Growatt THOR, issue #65): nel wizard lascia vuoto lo switch del charger e mappa entrambi i pulsanti. Si consiglia di mappare anche il sensore di potenza o di stato, così l'integrazione sa se il charger sta davvero caricando. Corretto anche il calcolo della scadenza "auto pronta" quando la finestra notturna inizia prima di mezzanotte (issue #63).

**v2.3.0** — Night Smart Charge: nuovo stop **opt-in** basato sulla **produzione FV reale** (issue #32). Ad alte latitudini l'alba astronomica può precedere di ore la produzione solare utilizzabile, lasciando l'auto ferma. Imposta `evsc_night_pv_handoff_threshold` sopra 0 W (consigliato ~200 W) per far proseguire la ricarica notturna oltre l'alba nei giorni in cui l'auto non è "pronta", fermandola e passando a Solar Surplus solo quando il FV supera la soglia per 5 minuti (con cap di sicurezza all'orario "Auto pronta"). Default 0 = comportamento invariato.

**v2.2.0** — La **potenza di ricarica misurata** (W) diventa la fonte di verità per "l'auto sta caricando?", con il sensore di stato come fallback (ora **opzionale**). Risolve il banner verde "EV in ricarica" della dashboard (prima falliva su wallbox che non riportano esattamente `charger_charging`) e i casi di wallbox bloccato su "charging" a 0 W. Mappa il sensore di potenza (1 in monofase, 3 in trifase) da Riconfigura. Senza sensore di potenza il comportamento è identico a v2.1.x.

**v2.0.0** — Supporto opt-in **trifase** (tre sensori per produzione/consumo/prelievo, velocità bilanciata sulle tre fasi) e selettore **modello wallbox** Tuya / generica (generica = scatti da 1 A + riduzione corrente al volo). I default mantengono monofase + Tuya invariati.
