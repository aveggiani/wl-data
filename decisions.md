# WeatherLedger — registro delle decisioni

Leggere prima di ogni modifica strutturale. Non riaprire una decisione registrata senza un motivo concreto.

| Data | Tema | Decisione | Motivo / note |
|---|---|---|---|
| 2026-12-02 | Avvio | Non si parte dal prototipo: da zero, dal modello dati. | Scelta del proprietario. |
| 2026-12-02 | Architettura | MartechLedger come modello: tre repository, rami `ingest/*`, `claude-code-action` con token dell'abbonamento. | Schema già collaudato. |
| 2026-12-02 | Perimetro | Mappe e punti progettati insieme. | Scelta del proprietario. |
| 2026-12-02 | Fonti | GRIB diretti come unica fonte; Open-Meteo non usato. | Una sola fonte di verità, nessun intermediario; l'API gratuita ha rifiutato 4 richieste su 6 da un IP condiviso durante la prova. |
| 2026-12-02 | Fonti | Tre modelli al via: ECMWF IFS, NOAA GFS, DWD ICON-EU. | Senza account. ARPEGE e ICON-2I dopo G1 o come margine. |
| 2026-12-03 | Punti | Correzione di quota dall'inizio; per ogni punto si archiviano valore grezzo e corretto, con versione del metodo (`point_method.version` = 1). | La prova mostra che la correzione aiuta sulle coste e peggiora nelle valli di montagna: decide la verifica in Fase 2. |
| 2026-12-03 | Tempo | Giorno 00–24 UTC. | Passi a 3 ore e finestre a 6 ore non permettono il giorno italiano esatto. |
| 2026-12-03 | Variabili | Minima, massima, pioggia, vento medio a 10 m. Raffiche fuori dal confronto. | Le raffiche hanno definizioni diverse nei tre modelli. Raffiche del solo ICON-EU in backlog. |
| 2026-12-03 | Gate | Criterio di stop per G1: 16 settimane dall'avvio (25 marzo 2027). | 8 di costruzione, 30 giorni di osservazione, un mese di margine. |
| 2026-12-03 | Repository | `wl-raw`, `wl-data`, `wl-site`, privati. | Coerenza con MartechLedger. |
| 2026-12-03 | Punti | Elenco = capoluoghi di provincia da GeoNames (codici PPLC, PPLA, PPLA2): 112 punti. Quota dal campo `elevation`; per Verbania, che non lo ha, dal modello digitale `dem`. Esclusa una voce con popolazione 0 ("Via Monti Lessini", errore del dato). | Fonte unica con coordinate, quota e licenza CC BY 4.0. Include i capoluoghi delle vecchie province sarde e i tre di Barletta-Andria-Trani. |
| 2026-12-03 | Aree | Cinque macro-aree: ripartizioni ISTAT (Nord-Ovest, Nord-Est, Centro, Sud, Isole). | Standard riconosciuto; rivedibile se il commento risulta troppo grossolano. |
| 2026-12-03 | Run | Impostazione iniziale: run 00 e 12 UTC per tutti i modelli, passi a 3 ore fino a +120 h. | Contenere minuti di Actions e volume; da rivedere dopo la prima settimana di misure. |
| 2026-12-03 | Dipendenze | `eccodes`, `numpy` per la pipeline; `jsonschema` per la validazione. | Come `mtl-data` per la validazione. |
| 2026-12-03 | Archivio | Formato delle griglie in `wl-raw`: interi a 16 bit little-endian compressi con gzip, righe da sud a nord, più un file JSON con griglia, scala e impronta SHA-256. Margine di 0,5° intorno al riquadro. | Compatto, leggibile senza librerie GRIB (anche dal sito), verificabile. Compressione deterministica: un secondo giro identico non produce differenze. |
| 2026-12-03 | Punti | Campi statici (quota del modello, maschera terra/mare) in `wl-raw/static/<fonte>/`, scaricati una volta da `scripts/fetch_static.py`. | Servono alla correzione di quota; non cambiano da una run all'altra. |
