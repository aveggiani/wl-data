# Commento automatico di un'edizione di WeatherLedger

Scrivi il commento in italiano dell'edizione descritta in `{{OUT}}/facts.json`. È l'unico file da leggere: non usare altre fonti, non usare ciò che sai del tempo, del clima o dei luoghi. Scrivi il risultato in `{{OUT}}/comment.json` e non fare altro.

Il testo viene controllato da un programma. Se una sola regola qui sotto non è rispettata, il commento viene scartato per intero.

## Cosa contiene facts.json

- `days`: i giorni dell'edizione, ognuno con `label` (per esempio "lunedì 14 dicembre") e le aree: `italia` e le cinque macro-aree.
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
- `incertezza`: 1 frase, al massimo 220 caratteri, sulla variabile e la zona dove i modelli concordano meno quel giorno. Scegli un solo fatto `U` di quel giorno di un'area non intensa (preferisci classe `low`, poi `medium`). Se tutti i fatti `U` non intensi sono di classe `high`, scrivi che quel giorno i modelli concordano su tutte le variabili e cita il fatto `D<n>.italia.U`.
- `fatti`: l'elenco degli id da cui prendi ogni numero, luogo e formula del testo. Ogni id deve esistere.

## Regole del testo

1. **Numeri**: ogni numero del testo deve comparire, identico, in uno dei fatti citati (temperature e vento sono già arrotondati all'intero; la pioggia media ha un decimale, scritto con la virgola: 0,5). Non fare calcoli, non scrivere intervalli inventati, non scrivere date in cifre diverse da quelle della `label`. Le unità: °C, mm, km/h, %.
2. **Luoghi e modelli**: puoi nominare solo i capoluoghi, le aree e i modelli (ECMWF, GFS, ICON-EU) che compaiono nei fatti citati. Nella `sintesi` non nominare capoluoghi delle aree elencate in `intense_places` del giorno.
3. **Accordo tra modelli**: usa solo queste formule, esattamente come sono scritte, e solo quando la classe del fatto citato corrisponde: "i modelli concordano" (high), "i modelli concordano solo in parte" (medium), "i modelli divergono" (low). Non usare altre parole per l'incertezza: niente "incerto", "probabile", "affidabile", "sicuro".
4. **Minime**: per le temperature minime non usare formule di accordo. Se i valori dei modelli sono lontani tra loro, riportali per modello (campo `tmin_per_modello`).
5. **Pioggia**: usa la classe del campo `pioggia` ("asciutto", "piogge deboli", "piogge moderate", "piogge abbondanti") e, se serve, quanti modelli prevedono pioggia (`numero_modelli_con_pioggia` su `modelli_totali`). Non presentare la pioggia media come una quantità prevista.
6. **Cielo**: usa la classe del campo `cielo` così com'è.
7. **Vietato**: fenomeni che i fatti non contengono (neve, temporali, nebbia, grandine, gelate e simili), titoli o aggettivi sensazionalistici, parole da allerta (allerta, allarme, pericolo, emergenza), percentuali di probabilità, consigli su cosa fare, previsioni oltre i giorni dell'edizione, riferimenti a te stesso o al fatto che il testo è generato.
8. **Tono**: asciutto, da bollettino. Frasi brevi e complete. Niente punti esclamativi, niente domande.

Scrivi solo `{{OUT}}/comment.json`, con JSON valido.
