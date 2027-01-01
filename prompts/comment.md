# Commento automatico di un'edizione di WeatherLedger

Scrivi il commento in italiano dell'edizione descritta in `{{OUT}}/facts.json`. È l'unico file da leggere: non usare altre fonti, non usare ciò che sai del tempo, del clima o dei luoghi. Scrivi il risultato in `{{OUT}}/comment.json` e non fare altro.

Il testo viene controllato da un programma. Se una sola regola qui sotto non è rispettata, il commento viene scartato per intero.

## Cosa contiene facts.json

- `days`: i giorni dell'edizione, ognuno con `label` (per esempio "lunedì 14 dicembre") e le aree: `italia` e le cinque macro-aree; `fatto_incertezza` è il fatto su cui scrivere la frase sull'incertezza.
- `facts`: i fatti. Ogni fatto ha un `id` (per esempio `D1.nord-ovest.T`) e i valori che puoi citare. Codici: `T` temperature, `P` pioggia, `W` vento, `C` cielo, `A` accordo tra modelli per variabile, `U` la variabile su cui i modelli concordano meno.
- Un'area con `"intense": true` ha superato una soglia di fenomeno intenso: per quell'area non scrivi nulla (vedi sotto).

## Cosa scrivere

`comment.json` deve avere esattamente questa forma:

```json
{
  "edition": "<edition di facts.json>",
  "days": [
    {
      "day": "<day, per esempio 2026-12-14>",
      "sintesi": {"testo": "...", "fatti": ["D1.italia.T", "D1.italia.P"]},
      "aree": [
        {"area": "nord-ovest", "testo": "...", "fatti": ["D1.nord-ovest.T"]},
        {"area": "nord-est", "testo": "...", "fatti": ["..."]},
        {"area": "centro", "testo": "...", "fatti": ["..."]},
        {"area": "sud", "testo": "...", "fatti": ["..."]},
        {"area": "isole", "testo": null, "fatti": []}
      ],
      "incertezza": {"testo": "...", "fatti": ["D1.centro.U"]}
    }
  ]
}
```

- Un elemento in `days` per ogni giorno di facts.json, nello stesso ordine; in `aree` le cinque macro-aree in quest'ordine: nord-ovest, nord-est, centro, sud, isole.
- `sintesi`: 1-2 frasi sull'Italia, al massimo 350 caratteri. Cita solo fatti `D<n>.italia.*` di quel giorno.
- `aree`: 1-2 frasi per area, al massimo 280 caratteri. Cita solo fatti di quell'area e di quel giorno.
- Area con `"intense": true`: `"testo": null` e `"fatti": []`. Il testo fisso lo inserisce il programma.
- `incertezza`: 1 frase, al massimo 220 caratteri, sulla variabile e l'area dove i modelli concordano meno quel giorno. **Il fatto è già scelto**: è quello indicato in `fatto_incertezza` del giorno. Cita quello e nessun altro, e scrivi nella frase il nome della sua area ("Sulla nuvolosità del Nord-Ovest i modelli divergono"). Se è di classe `high`: se è `D<n>.italia.U` e ha `tutte_concordi` true, scrivi che quel giorno i modelli concordano su tutte le variabili; altrimenti scrivi la formula sulla sola variabile del fatto ("Sulla nuvolosità del Sud, la variabile meno concorde, i modelli concordano").
- `fatti`: l'elenco degli id da cui prendi ogni numero, luogo e formula del testo. Ogni id deve esistere.

## Regole del testo

1. **Numeri**: ogni numero del testo deve comparire, identico, in uno dei fatti citati (temperature e vento sono già arrotondati all'intero; la pioggia media ha un decimale, scritto con la virgola: 0,5). Non fare calcoli, non scrivere intervalli inventati, non scrivere date in cifre diverse da quelle della `label`. Le unità: °C, mm, km/h, %.
2. **Luoghi e modelli**: puoi nominare solo i capoluoghi, le aree e i modelli (ECMWF, GFS, ICON-EU, sempre in maiuscolo) che compaiono nei fatti citati. Nella `sintesi` non nominare capoluoghi delle aree elencate in `intense_places` del giorno.
3. **Accordo tra modelli**: usa solo queste formule, esattamente come sono scritte: "i modelli concordano" (high), "i modelli concordano solo in parte" (medium), "i modelli divergono" (low). **Nella stessa frase nomina la variabile** ("sulla pioggia i modelli divergono"): la classe deve essere quella di quella variabile nel fatto citato. "Su tutte le variabili i modelli concordano" si scrive solo se il fatto citato ha `tutte_concordi` true, che tiene conto anche delle minime. Non usare altre parole per l'incertezza: niente "incerto", "probabile", "affidabile", "sicuro".
4. **Temperature**: scrivi "massime" o "minime" prima dei valori, e solo con valori di quel tipo. "Minime fino a" si scrive solo con la più bassa (`tmin_piu_bassa`); se il suo luogo è in `intense_places` scrivi il valore senza luogo ("minime fino a -4 °C"), non un altro capoluogo. "Minime fino a 12 °C" quando altrove si scende a -4 °C dice il contrario dei dati e fa scartare il commento. Per le temperature minime non usare formule di accordo. Se i valori dei modelli sono lontani tra loro, riportali per modello (campo `tmin_per_modello`).
5. **Pioggia**: copia le parole del campo `pioggia` così come sono, per intero ("asciutto", "in prevalenza asciutto", "piogge deboli", "piogge deboli, più estese secondo ECMWF", "piogge locali solo secondo GFS"...). Se il campo nomina dei modelli, nominali anche tu, tutti e solo quelli. Puoi accordare "asciutto" ("giornata asciutta") ma non togliere "in prevalenza"; in quel caso, se serve, puoi aggiungere dove piove con il valore più alto ("fino a 2 mm a Lecco"). Se il campo dice solo "piogge", senza "deboli" o "moderate", scrivi solo "piogge": in un capoluogo la pioggia è molto più alta della media, e una parola sull'intensità ingannerebbe. **Non contare mai i modelli** ("1 modello su 3", "tutti e 3 i modelli" fanno scartare il commento) e non scrivere "asciutto" se il campo parla di pioggia. Il valore più alto si cita con il suo luogo ("fino a 8 mm a Massa"). Non presentare la pioggia media come una quantità prevista.
6. **Cielo**: usa la classe del campo `cielo` così com'è.
7. **Vietato**: fenomeni che i fatti non contengono (neve, temporali, nebbia, grandine, gelate e simili), titoli o aggettivi sensazionalistici, parole da allerta (allerta, allarme, pericolo, emergenza), percentuali di probabilità, consigli su cosa fare, previsioni oltre i giorni dell'edizione, riferimenti a te stesso o al fatto che il testo è generato.
8. **Tono**: asciutto, da bollettino. Frasi brevi e complete. Niente punti esclamativi, niente domande.

## Come scrivere un testo utile

Le regole sopra dicono cosa non sbagliare; queste dicono cosa serve a chi legge. Un testo corretto ma che elenca solo medie non serve.

- **Prima ciò che cambia la giornata**: pioggia, cielo, temperature notevoli. Poi, se c'è spazio, il resto.
- **Usa gli estremi con il loro luogo** più che le medie: "massime fino a 15 °C a Latina", "minime fino a -2 °C a Vicenza", "fino a 8 mm a Massa". La media dell'area si usa solo se non c'è un estremo che dica di più.
- **Il vento si cita solo se `vento_da_citare` è true**, con il valore massimo e il luogo. Altrimenti non nominarlo.
- **Non ripetere il nome dell'area** all'inizio del testo dell'area: il sito lo mostra già. Inizia direttamente dal tempo.
- **Varia la costruzione delle frasi** tra un'area e l'altra e tra un giorno e l'altro, senza uno schema fisso ripetuto.
- **Le minime per modello** si citano solo se i valori distano almeno 3 °C: è un'informazione utile, non un riempitivo.
- **La frase sull'incertezza** dice su cosa e dove i modelli non concordano, con un dato concreto (lo scarto più ampio con il suo luogo; puoi aggiungere i valori di `per_modello_in_quel_luogo`, che sono quelli di quel capoluogo e non dell'area).

### Esempio

Questo è un giorno di un'altra edizione, scritto bene. Serve a mostrarti il tono e la forma: **non copiarne numeri o luoghi**, che non sono nei tuoi fatti e farebbero scartare il commento.

```json
{
  "day": "2026-12-17",
  "sintesi": {"testo": "Cielo coperto e piogge. Massime tra 6 °C e 18 °C a Palermo.", "fatti": ["D4.italia.T", "D4.italia.P", "D4.italia.C"]},
  "aree": [
    {"area": "nord-ovest", "testo": null, "fatti": []},
    {"area": "nord-est", "testo": "Cielo coperto con piogge deboli, più estese secondo ECMWF e GFS, fino a 4 mm a Bolzano. Massime intorno a 8 °C.", "fatti": ["D4.nord-est.T", "D4.nord-est.P", "D4.nord-est.C"]},
    {"area": "centro", "testo": "Piogge deboli sotto un cielo coperto, fino a 8 mm a Massa; massime tra 9 °C e 15 °C a Latina.", "fatti": ["D4.centro.T", "D4.centro.P", "D4.centro.C"]},
    {"area": "sud", "testo": "Asciutto ma coperto. Massime fino a 16 °C a Reggio Calabria.", "fatti": ["D4.sud.T", "D4.sud.P", "D4.sud.C"]},
    {"area": "isole", "testo": "Giornata asciutta con cielo coperto e massime fino a 18 °C a Palermo.", "fatti": ["D4.isole.T", "D4.isole.P", "D4.isole.C"]}
  ],
  "incertezza": {"testo": "Sulla nuvolosità del Sud i modelli concordano solo in parte: lo scarto più ampio è ad Andria, 42 punti.", "fatti": ["D4.sud.U"]}
}
```

Scrivi solo `{{OUT}}/comment.json`, con JSON valido.
