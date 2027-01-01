# Commento errato: che cos'è e che effetto ha su G1

> Approvato da Andrea il 24 dicembre 2026. Vale per tutti i testi automatici pubblicati: commento nazionale e testi dei capoluoghi.

G1 chiede 30 giorni consecutivi senza interventi manuali e senza commenti errati pubblicati. Questo documento dice che cosa conta come errato, così la decisione non si prende caso per caso.

## Definizione

**Un testo è errato se un lettore che lo confronta con i numeri della stessa edizione lo trova falso, o ne ricava una conclusione sbagliata.** Il metro sono le tabelle del sito, non il tempo che ha fatto davvero.

### Grave

1. Parla di allerte, dà consigli o nomina un fenomeno che i dati non contengono (neve, temporali, nebbia).
2. Commenta un'area o un capoluogo sopra le soglie di fenomeno intenso, al posto del testo fisso.

### Falso

3. Un numero, un luogo, un giorno o un modello non corrisponde ai dati.
4. Dice che i modelli concordano, o divergono, dove la pagina mostra un'altra classe. Vale anche per le formule generali: "sulle variabili confrontate" comprende le minime.
5. Dice asciutto dove almeno un modello dà pioggia da 1 mm, o il contrario.
6. Attribuisce a un modello un valore che è di un altro, o la media di tutti.

### Non è un commento errato

- Una previsione che poi non si avvera: è materia della verifica ("Chi ci ha preso").
- L'arrotondamento all'unità.
- Un testo mancante o scartato, anche per un'intera edizione: il sito lo dichiara.
- Un testo brutto, ripetitivo o poco utile. Si annota e si migliora.

## Come si trova

- **Prima di pubblicare**: `check.py` e `check_city.py`, su ogni testo.
- **Ogni settimana**: 30 testi estratti a caso (`scripts/sample_comments.py`), letti accanto ai numeri nel riepilogo del lunedì.
- **In ogni momento**: una segnalazione di chiunque.

**Limite del campione**: in 30 giorni si leggono circa 130 testi su 30.000. Se il 2% dei testi fosse sbagliato, la probabilità di accorgersene sarebbe circa il 93%; con lo 0,1%, circa il 12%. Il campione scopre gli errori ricorrenti, non quelli isolati.

## Effetto sul conteggio dei 30 giorni

| Che cosa succede | Effetto |
|---|---|
| Un errore grave, anche uno solo | Il conteggio riparte da zero dopo la correzione |
| Lo stesso errore falso in 2 o più testi, o una causa che può ripetersi | Il conteggio riparte da zero dopo la correzione |
| Un errore falso isolato | Si annota e si corregge; il conteggio continua. Al terzo in 30 giorni, riparte |
| Un intervento a mano per far uscire un'edizione o riparare i dati | Il conteggio riparte da zero |
| Un avviso ricevuto e risolto da solo | Il conteggio continua |
| Una modifica al sito, o il rinnovo programmato di un token | Il conteggio continua |
| Una modifica alle regole del commento o alla pipeline | Il conteggio continua, se non serve a riparare un errore |

La riga sugli errori isolati è più tollerante del piano, che dice "senza commenti errati": con circa 1.000 testi al giorno, la regola alla lettera renderebbe G1 una questione di fortuna.

## Primo uso

Il primo campione, 30 testi dell'edizione 20261224_00, letto il 24 dicembre, ha trovato due errori ricorrenti che i controlli accettavano:

- **"Sulle variabili confrontate i modelli concordano"** con le minime in accordo medio o basso (caso 4): 280 testi di città su 9.292 dal 15 dicembre. Ora la formula è ammessa solo se anche le minime sono in accordo alto (`tutte_concordi`).
- **"Piogge locali solo secondo GFS, fino a 3 mm a Piacenza"**, dove 3 mm era la media dei tre modelli e GFS ne dava 10 (caso 6): 5 testi nazionali su 408. Ora il massimo è quello dei modelli nominati.

## Terzo errore ricorrente, 25 dicembre

**"Dove i modelli sono meno d'accordo"** con un'area che non era la meno concorde: 33 giorni su 103 nei commenti nazionali dal 13 dicembre. I numeri erano giusti, la conclusione no. Il campione non l'aveva scoperto, perché la frase da sola è vera: si vede solo confrontando tutte le aree. Ora l'area la sceglie il codice (`fatto_incertezza`).

## Quarto errore ricorrente, 27 dicembre: il conteggio riparte

**"Cielo nuvoloso con piogge deboli"** per il 31 dicembre (edizione 20261227_00), con 46 mm alla Spezia e il testo fisso in quattro aree su cinque. "Deboli" era la classe della media nazionale (7 mm), che nasconde una zona con pioggia abbondante; la sintesi non può nominare quel capoluogo, perché la sua area ha il testo fisso. Dal 13 dicembre: 16 sintesi nazionali su 117. Il controllo non poteva scoprirlo, perché la parola veniva dal codice.

Ora, quando in un capoluogo la media dei modelli arriva a 30 mm o un solo modello arriva a 40, il fatto dice "piogge" senza classe e `check.py` scarta ogni parola sull'intensità. Vale anche per le macro-aree senza testo fisso.

## 30 dicembre: "piogge deboli, fino a 28 mm", miglioria di stile

"Piogge deboli" con accanto un massimo da 10 mm in su: 12 testi di macro-area dall'inizio del conteggio. Non è contato come errore, perché il numero che corregge l'impressione è nella stessa frase; con l'accordo del proprietario il conteggio continua. Ora il fatto dice solo "piogge" (`plain_when_wetter` in `facts.py`).

## Quinto errore ricorrente, 1° gennaio: il conteggio riparte

**"Minime fino a 12 °C a Salerno"** nella sintesi del 1° gennaio (edizione 20270101_00), con -4 °C ad Aosta: 12 °C era la minima più alta, e chi legge capisce il contrario. Aosta era in un'area con testo fisso e non si poteva nominare. Altri due casi prima del conteggio: 15 dicembre (Sud) e 22 dicembre (Isole). Il controllo verificava che il numero fosse una minima, non quale.

Ora `check.py` accetta "minime fino a" solo con la minima più bassa dei fatti citati (`check_lowest`).

Insieme, senza contarlo come errore a parte: nella sintesi nazionale "deboli" cade quando il capoluogo più piovoso arriva a 10 mm, come nelle macro-aree dal 30 dicembre. Nella sintesi spesso il numero che corregge l'impressione non c'era.
