# Backlog

Idee che appartengono a fasi successive o che non rientrano nel perimetro corrente. Non costruire da qui senza una decisione.

| Idea | Fase | Nota |
|---|---|---|
| Raffiche dal solo ICON-EU, con file orari fino a +78 h | Dopo G1 | Un solo modello: nessuna lettura dell'incertezza |
| Gradiente termico locale dai livelli di pressione | Fase 2 | Gestirebbe le inversioni nelle valli; decide la verifica |
| ICON-2I come quarta fonte | Margine Fase 1 o dopo G1 | Licenza verificata; +72 h |
| ARPEGE | Dopo G1 | Licenza da verificare; account o copia di terzi |
| Run 06 e 18 UTC | Dopo le prime misure | Dipende da minuti di Actions e volume |
| Orizzonte oltre +120 h | Dopo G1 | I campi ECMWF cambiano nome e finestra dopo +144 h (passi di 6 ore: vento e nuvolosità da 4 istanti invece di 8). ICON-EU si ferma a +120 h: oltre restano due modelli (regola di confronto da rivedere) oppure serve ICON globale. Volume, griglie e tabella dei punti crescono con i giorni; il sito è pensato per 4-5 colonne. Oltre il quinto giorno l'incertezza va letta con gli ensemble. Riconfermato in backlog dal proprietario il 10 dicembre 2026. |
| ~~Abbinamento punto-stazione~~ | Fatto il 13 dicembre 2026 | Due stazioni per capoluogo in `config/stazioni.json` (versione 3); archivio giornaliero in `wl-raw/observations` |
| Ensemble (ECMWF ENS, ICON-EPS, GEFS) | Fase 2, dopo il test dell'indice | — |
| Indice di accordo sulle minime: togliere la differenza sistematica tra modelli prima di calcolare lo scarto | Fase 2 | Nelle prime 11 edizioni l'accordo sulle minime è basso sul 40% dei punti a ogni distanza. Verifica del 13 dicembre (3-12 dicembre): contro le stazioni fuori città l'indice sulle minime discrimina (errore 1,83 / 2,33 / 2,54 °C per alto, medio, basso), contro quelle in città no. Da rifare sulla serie fuori città con l'archivio delle osservazioni |
| Statistiche per macro-area dalle celle con i confini ISTAT | Dopo G1 | Oggi dai 112 punti (decisione dell'8 dicembre); le celle coprirebbero montagna e mare |
| ~~`process` avviato da `fetch` solo quando c'è una run nuova~~ | Fatto il 18 dicembre 2026 | Vedi `decisions.md` |
| Correzione dell'errore sistematico dei modelli (media mobile per stazione) | Fase 2 | Rinviata dal proprietario il 13 dicembre 2026: si decide con qualche settimana di osservazioni archiviate, sulla serie fuori città. Lo studio sugli aeroporti stima una riduzione dell'errore dal 17 al 41% |
| Media pesata tra modelli (GFS sulle minime) | Fase 2 | 13 dicembre 2026: GFS resta nella media semplice e si dichiara il suo scostamento (fuori città circa +3 °C sulle minime nel 3-12 dicembre). Questione 8 |
| Capoluoghi senza stazioni (17) | Fase 2 | Esclusi dalla verifica e dichiarati sul sito (decisione del 13 dicembre 2026). Eventuali fonti alternative (METAR degli aeroporti) solo dopo la verifica della licenza |
| ~~Commento pubblico sul sito~~ | Fatto il 15 dicembre 2026 | `comment_public: true`, con l'icona europea "AI generated" |
| Nebbia: indice di "condizioni favorevoli alla nebbia" da punto di rugiada, temperatura e vento a 10 m | Fase 2, dopo uno studio | 26 dicembre 2026. ECMWF: nei dati aperti niente visibilità, ma punto di rugiada (`2d`) e nubi basse (`lcc`), letto sulla pagina ufficiale. GFS e ICON-EU: campi da verificare. Studio fuori dalla pipeline, contro la nebbia osservata negli aeroporti della Pianura Padana (fonte e licenza da verificare): si va avanti solo se l'indice distingue le notti con nebbia. Mai "nebbia prevista", mai avvisi per chi guida (vincolo 3). Nessun campo nuovo in `fetch` prima della fine di G1: il punto di rugiada di questo inverno non resta nel nostro archivio |
| Pagine giornaliere della pioggia osservata stabili | Prima di indicizzare il sito | Oggi una pagina sparisce dopo 14 giorni e il suo indirizzo dà 404: tenerla, oppure rimandarla alla pagina principale |
| Accorciare `comment-city` (cinque blocchi uguali) e il ciclo di push ripetuto nei workflow | Dopo G1 | Solo pulizia: nessun effetto sui dati |
