# wl-data

Pipeline e dati elaborati di WeatherLedger, un sito in italiano che confronta tre modelli meteorologici (ECMWF IFS, NOAA GFS, DWD ICON-EU) sull'Italia e dice quanto sono d'accordo. Progetto personale, non commerciale.
Impostazione ricalcata su `mtl-data` (MartechLedger). Le run scaricate stanno in `wl-raw`, il sito in `wl-site` (entrambi privati). Questo repository è pubblico dal 17 dicembre 2026.

```
config/     fonti, punti, aree, stazioni, soglie, lessico, parametri della pipeline
schemas/    JSON Schema draft 2020-12 per ogni file di configurazione e di dati
scripts/    uno script per stadio, più i test (test_*.py) e le prove di guasto (fault_tests.py)
prompts/    istruzioni per i commenti automatici
data/       edizioni, statistiche, tabelle dei punti, commenti, verifica, pioggia osservata
docs/       licenze.md, backlog.md, commento-errato.md
decisions.md
```

## Stadi

| Workflow | Che cosa fa | Quando parte |
|---|---|---|
| `fetch` | Scarica le run nuove, le controlla e le archivia in `wl-raw` e su R2; il job `watch` avvisa se la pipeline non consegna | cron-job.org, al minuto 23 delle 05, 08, 09, 11, 17, 20, 21 e 23 UTC; cron di GitHub due volte al giorno come rete di sicurezza |
| `process` | Costruisce le edizioni (due al giorno): tabella dei punti, statistiche, indice di accordo | Avviato da `fetch`, solo se c'è qualcosa da fare |
| `obs` | Archivia le osservazioni e la pioggia della Protezione Civile, poi calcola la verifica | Avviato da `fetch` ai giri delle 05 e delle 17 UTC e a quelli del cron di GitHub |
| `ingest-merge` | Valida i rami `ingest/*` (solo `data/`), li unisce in `main` e li cancella | A ogni ramo `ingest/*` |
| `comment`, `comment-city` | Claude scrive i commenti dai fatti calcolati dal codice; un secondo programma controlla ogni testo | Dopo ogni edizione nuova |
| `publish` | Scrive in `wl-site` la proiezione pubblica dell'edizione | Dopo ogni unione riuscita e a ogni modifica di `config/` o `publish.py` |
| `tests` | Validazione e tutti i test | A ogni push su `main` che tocca codice, configurazione, prompt, schemi o workflow |
| `verify` | Ricalcola la verifica | Solo a mano |

Le versioni delle librerie sono esatte (`scripts/requirements.txt`) e l'azione di Claude è bloccata a un commit: si aggiornano per scelta, non da sole.

## Stato

Fase 1. I 30 giorni del gate G1 (regole in `docs/commento-errato.md`) sono ripartiti il 27 dicembre 2026 dall'edizione 20261227_12; finiscono il 26 gennaio 2027, se il conteggio non riparte. Prima di ogni modifica alla pipeline si rilanciano le prove di guasto:

```
python scripts/fault_tests.py --raw <wl-raw> --site <wl-site con node_modules>
```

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

112 capoluoghi di provincia da GeoNames (CC BY 4.0). Le stazioni di osservazione abbinate stanno in `config/stazioni.json`, fino a due per capoluogo.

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

## Licenza

Tutti i diritti riservati, tranne i dati derivati da Radar-DPC (`data/observed_rain/`, `data/verification_map/`), rilasciati con licenza CC BY-SA 4.0. I dati di partenza restano soggetti alle licenze delle fonti. Testo completo in [`LICENSE.md`](LICENSE.md).

## Regole

- In `main` i dati arrivano solo da rami `ingest/*` validati; codice e configurazione con push diretti, controllati da `tests`.
- Mai cancellare né sovrascrivere una run in `wl-raw`.
- Codice, nomi di file e messaggi di commit in inglese; documentazione in italiano.
- Ogni modifica a soglie, lessico, prompt, metodo dei punti e variabili va annotata in `decisions.md`.
