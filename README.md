# wl-data

Fonte di verità privata di WeatherLedger: configurazione, schemi, script, statistiche e commenti.
Impostazione ricalcata su `mtl-data` (MartechLedger). Le run scaricate stanno in `wl-raw`, il sito in `wl-site`.

```
config/     sources.json (registro fonti), punti.json (generato), aree.json, pipeline.json
schemas/    JSON Schema draft 2020-12 per ogni file di configurazione e per i file scritti in wl-raw
scripts/    validate.py, build_points.py, fetch_static.py, fetch.py, store.py, verify_raw.py, aggregate.py, native.py, common.py, test_aggregate.py
            (process, check, compile: in arrivo)
docs/       licenze.md, backlog.md
decisions.md
.github/    workflows: li carica solo il proprietario (il token di pipeline non ha il permesso Workflows)
```

## Stato

Settimana 3 della Fase 1: lettori, archivio su R2 e stato delle fonti pronti. Il workflow `fetch` è attivo: lo avvia cron-job.org sei volte al giorno (05, 08, 11, 17, 20, 23 UTC al minuto 23); il cron di GitHub fa da rete di sicurezza due volte al giorno.

## Validazione (`scripts/validate.py`)

Livello 1: JSON Schema per ogni file di configurazione. Livello 2: regole che lo schema non esprime:

- id unici per fonti, punti e aree; ogni regione in una sola area; ogni area con almeno un punto
- ogni punto dentro il riquadro geografico, con area coerente con la regione
- una fonte attiva deve avere licenza verificata, URL dei termini e attribuzione (vincolo 4)
- una fonte attiva deve fornire tutti i campi richiesti dalle variabili di `pipeline.json`: si confronta solo ciò che tutti i modelli forniscono
- i passi di una fonte attiva coprono l'orizzonte dichiarato
- commento attivabile solo con un modello indicato

```
pip install -r scripts/requirements.txt
python scripts/validate.py
```

## Punti

`config/punti.json` è generato, non si modifica a mano:

```
python scripts/build_points.py <percorso di IT.txt di GeoNames> --date AAAA-MM-GG
```

112 capoluoghi di provincia da GeoNames (CC BY 4.0). Il campo `station` è vuoto finché non si abbina la stazione di osservazione (necessaria in Fase 2).

## Campi statici

Quota del modello e maschera terra/mare, per la correzione di quota dei punti. Si scaricano una volta e si riscaricano solo se un modello cambia griglia:

```
python scripts/fetch_static.py --raw <percorso di wl-raw>
python scripts/fetch_static.py --raw <percorso di wl-raw> --check    # rilegge i file e stampa la cella di alcune città
```

Scrive in `wl-raw/static/<fonte>/`. Per i modelli su griglia nativa (ICON-EU, vedi sotto) scrive anche `native.npz`: le celle del nostro riquadro e la mappa di ricampionamento sulla griglia regolare. Le griglie sono salvate con mezzo grado di margine intorno al riquadro, così anche i punti di bordo hanno quattro celle intorno.

## Lettura delle run (`scripts/fetch.py`)

Per ogni fonte attiva cerca la run completa più recente non ancora in archivio, scarica solo i campi e i passi che servono, calcola i valori giornalieri (giorni UTC interi) e scrive in `wl-raw/forecasts/<fonte>/<AAAAMMGG_HH>/`:

- `grids.i16.gz`: griglia nativa del modello sull'Italia, per giorno e variabile (minima, massima, pioggia, vento e, dalle run scaricate dopo il 9 dicembre 2026, copertura nuvolosa media del giorno). **Non va in git: viene caricata nel bucket R2**, stesso percorso
- `points.json`: per ogni punto la cella più vicina e quella scelta dalla correzione di quota, con i valori grezzi e corretti
- `run.json`: giorni, griglia, scala, peso e impronta dei file

Una run già in archivio non viene mai toccata. Una run incompleta non viene scritta: si riprova al giro successivo. Se una fonte fallisce le altre proseguono.

```
python scripts/fetch.py --raw <percorso di wl-raw>
python scripts/verify_raw.py --raw <percorso di wl-raw>     # rilegge l'archivio e lo controlla
python scripts/test_aggregate.py                            # test delle funzioni di calcolo
```

## Modelli su griglia nativa (`scripts/native.py`)

Dal dicembre 2026 il DWD pubblica ICON-EU solo sulla sua griglia nativa: un elenco di celle triangolari, ciascuna con il suo centro, invece di righe e colonne. Per questi modelli:

- i **punti** sono calcolati sulle celle native (cella più vicina; per la correzione, tra le 4 più vicine quella di terra con quota più simile);
- la **griglia archiviata** è un ricampionamento su griglia regolare (ogni nodo prende la cella più vicina), così archivio, R2 e sito restano uguali per tutti i modelli; `run.json` lo dichiara in `resampled_from`;
- se il modello cambia griglia (l'identificativo nei file non coincide più) la lettura si ferma e va rilanciato `fetch_static.py`.

## Stato delle fonti

A fine giro `fetch.py` aggiorna `wl-raw/state/sources.json`: ultima run archiviata e salute di ogni fonte (`ok` fino a 24 ore dall'ultima run, `late` fino a 36, `stale` oltre). Il file cambia solo quando arriva una run nuova o cambia la salute, così i giri a vuoto non producono commit. Il giro termina in errore, e GitHub avvisa il proprietario, solo la prima volta che una fonte diventa `stale`, non a ogni giro successivo.

## Griglie su Cloudflare R2 (`scripts/store.py`)

Le griglie sono la parte pesante dell'archivio (circa 0,9 MB per ciclo) e stanno in un bucket R2 privato. In git restano `run.json` e `points.json`; l'impronta SHA-256 in `run.json` è il riferimento per ogni caricamento e scaricamento.

- `fetch.py` carica la griglia **prima** che la run compaia in archivio: senza credenziali R2 non archivia nulla.
- Un file già presente nel bucket per una run archiviata non viene mai sostituito.
- Le prime tre run (3 dicembre 2026) hanno la griglia anche in git: restano lì.

Variabili d'ambiente (segreti del repository): `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`; facoltativa `R2_ENDPOINT`.

```
python scripts/store.py check                      # il bucket è raggiungibile e scrivibile?
python scripts/store.py push --raw <wl-raw>        # carica le griglie presenti solo su disco
python scripts/store.py pull --raw <wl-raw>        # scarica le griglie mancanti, controllando l'impronta
```

## Regole

- Il ramo `main` si scrive solo da rami `ingest/*` validati, tranne la configurazione iniziale.
- Mai cancellare né sovrascrivere una run in `wl-raw`.
- Codice, nomi di file e messaggi di commit in inglese; documentazione in italiano.
- Ogni modifica a soglie, lessico, prompt, metodo dei punti e variabili va annotata in `decisions.md`.
