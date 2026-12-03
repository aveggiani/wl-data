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
| 2026-12-03 | Lettura | `fetch.py` scarica solo ciò che serve: pioggia ai confini di giornata, massime e minime ogni 6 ore dove la finestra è di 6 ore (`every_h` nel registro fonti), vento ogni 3 ore. | ICON-EU scende da 161 a 137 MB per run pur con una variabile in più. |
| 2026-12-03 | Archivio | Si archiviano tutti i giorni UTC interi coperti dalla run (5 per una run delle 00, 4 per una delle 12). Valori in decimi (scala 10), -32768 = dato mancante. | L'orizzonte comune tra modelli lo sceglie l'edizione, non l'archivio. |
| 2026-12-03 | Archivio | Una run entra in archivio solo se completa; la cartella compare solo a scrittura finita; una run archiviata non si riscrive. | Archivio immutabile e rilanci sicuri. La gestione delle run in ritardo (stato delle fonti) è della settimana 3. |
| 2026-12-03 | Punti | La correzione di quota vale solo per le temperature; pioggia e vento sono presi dalla cella scelta, senza correzione. | Non esiste una correzione semplice e difendibile per pioggia e vento. |
| 2026-12-03 | Flusso | In fase di costruzione si scrive direttamente su `main`, senza rami di appoggio. | Il collegamento GitHub di Claude non può cancellare rami; il flusso a rami `ingest/*` arriva con i workflow. |
| 2026-12-03 | Archivio | Le griglie (`grids.i16.gz`) stanno in un bucket Cloudflare R2 privato, non in git; in git restano `run.json` e `points.json`. Scelta del proprietario tra tre opzioni (tutto in git, ICON-EU dimezzato, R2). | In git sarebbero circa 650 MB l'anno, quasi tutti di ICON-EU nativo; con R2 si tiene il dettaglio a 7 km e git cresce di circa 35 MB l'anno. Costo: un servizio e tre segreti in più. |
| 2026-12-03 | Archivio | Regole R2: caricamento prima che la run compaia in archivio; mai sostituire il file di una run archiviata; ogni scaricamento controllato contro l'impronta in `run.json`. Le tre run del 3 dicembre tengono la griglia anche in git. | R2 non ha cronologia: l'immutabilità la garantisce il codice. |
| 2026-12-03 | Sito | Il bucket resta privato: `publish` copierà nel sito solo le griglie dell'edizione corrente. | Nessuna esposizione pubblica del bucket, nessun dominio da configurare. Da confermare alla settimana 5. |
| 2026-12-03 | Dipendenze | `boto3` per R2 (protocollo S3). | Libreria standard per S3; firma delle richieste scritta a mano scartata perché non verificabile senza credenziali. Provato contro un server S3 simulato, non ancora contro R2 vero. |
| 2026-12-03 | Flusso | Workflow `fetch`: sei giri al giorno (05, 08, 11, 17, 20, 23 UTC al minuto 23), non uno ogni ora. | GitHub arrotonda ogni giro al minuto: 24 giri a vuoto al giorno costerebbero circa 700 minuti al mese. Gli orari seguono la pubblicazione delle run 00 e 12, ciascuno con un secondo tentativo. |
| 2026-12-03 | Flusso | Stato delle fonti in `wl-raw/state/sources.json`; soglie 24 e 36 ore; il giro fallisce (e GitHub avvisa) con una fonte oltre 36 ore o con un errore di archiviazione. Una run non ancora pubblicata non è un errore. | Zero interventi a regime: si viene avvisati solo quando serve. Il 3 dicembre il server DWD non aveva le cartelle delle run 06, 09 e 12: il giro è proseguito con la run delle 00. |

