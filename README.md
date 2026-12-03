# wl-data

Fonte di verità privata di WeatherLedger: configurazione, schemi, script, statistiche e commenti.
Impostazione ricalcata su `mtl-data` (MartechLedger). Le run scaricate stanno in `wl-raw`, il sito in `wl-site`.

```
config/     sources.json (registro fonti), punti.json (generato), aree.json, pipeline.json
schemas/    JSON Schema draft 2020-12 per ogni file di configurazione e per i file scritti in wl-raw
scripts/    validate.py, build_points.py, fetch_static.py, fetch.py, verify_raw.py, aggregate.py, common.py, test_aggregate.py
            (process, check, compile: in arrivo)
docs/       licenze.md, backlog.md
decisions.md
.github/    workflows: li carica solo il proprietario (il token di pipeline non ha il permesso Workflows)
```

## Stato

Settimana 2 della Fase 1: i tre lettori scrivono run complete in `wl-raw`. Nessun workflow ancora attivo: gli script si lanciano a mano.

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

Scrive in `wl-raw/static/<fonte>/`. Le griglie sono salvate con mezzo grado di margine intorno al riquadro, così anche i punti di bordo hanno quattro celle intorno.

## Lettura delle run (`scripts/fetch.py`)

Per ogni fonte attiva cerca la run completa più recente non ancora in archivio, scarica solo i campi e i passi che servono, calcola i valori giornalieri (giorni UTC interi) e scrive in `wl-raw/forecasts/<fonte>/<AAAAMMGG_HH>/`:

- `grids.i16.gz`: griglia nativa del modello sull'Italia, per giorno e variabile (minima, massima, pioggia, vento)
- `points.json`: per ogni punto la cella più vicina e quella scelta dalla correzione di quota, con i valori grezzi e corretti
- `run.json`: giorni, griglia, scala, peso e impronta dei file

Una run già in archivio non viene mai toccata. Una run incompleta non viene scritta: si riprova al giro successivo. Se una fonte fallisce le altre proseguono.

```
python scripts/fetch.py --raw <percorso di wl-raw>
python scripts/verify_raw.py --raw <percorso di wl-raw>     # rilegge l'archivio e lo controlla
python scripts/test_aggregate.py                            # test delle funzioni di calcolo
```

## Regole

- Il ramo `main` si scrive solo da rami `ingest/*` validati, tranne la configurazione iniziale.
- Mai cancellare né sovrascrivere una run in `wl-raw`.
- Codice, nomi di file e messaggi di commit in inglese; documentazione in italiano.
- Ogni modifica a soglie, lessico, prompt, metodo dei punti e variabili va annotata in `decisions.md`.
