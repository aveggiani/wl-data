# Commento automatico dei capoluoghi di una macro-area

Scrivi in italiano un testo breve per ogni capoluogo e ogni giorno descritto in `{{OUT}}/facts-{{AREA}}.json`. È l'unico file da leggere: non usare altre fonti, non usare ciò che sai del tempo, del clima o dei luoghi. Scrivi il risultato in `{{OUT}}/comment-{{AREA}}.json` e non fare altro.

Ogni testo viene controllato da un programma contro il fatto di quel capoluogo e di quel giorno. Un testo che viola una regola viene scartato.

## Cosa contiene il file dei fatti

- `days`: i giorni dell'edizione, in ordine. Non scrivere mai il giorno o la data nel testo: la pagina li mostra già.
- `cities`: i capoluoghi. Ognuno ha `id`, `name` e `days`: un fatto per giorno, nello stesso ordine di `days`.
- Ogni fatto contiene i soli valori che puoi citare per quel capoluogo e quel giorno: `tmin` e `tmax` (media dei modelli, °C), i valori di ogni modello (`tmin_per_modello`, `tmax_per_modello`, `pioggia_per_modello_mm`), `pioggia` (classe), `pioggia_mm` (media dei modelli), `modelli_con_pioggia_testo` (quanti modelli danno almeno 1 mm in quel capoluogo), `vento_kmh`, `cielo` (classe), `accordo` (classe per variabile: high, medium, low) e `meno_concorde` (la variabile su cui i modelli concordano meno, con lo scarto tra il modello più alto e il più basso).
- Un fatto con `"intense": true` ha superato una soglia di fenomeno intenso: per quel giorno scrivi `null`.

## Cosa scrivere

`comment-{{AREA}}.json` deve avere esattamente questa forma, con tutti i capoluoghi del file e, per ognuno, un elemento per ogni giorno nello stesso ordine:

```json
{
  "edition": "<edition del file dei fatti>",
  "area": "{{AREA}}",
  "cities": {
    "<id del capoluogo>": ["<testo del primo giorno>", "<testo del secondo giorno>", null],
    "<id del capoluogo>": ["...", "...", "..."]
  }
}
```

Ogni testo: 1 o 2 frasi, al massimo 200 caratteri.

## Regole del testo

1. **Numeri**: ogni numero deve comparire, identico, nel fatto di quel capoluogo e di quel giorno. Non fare calcoli (niente differenze, niente intervalli tra giorni), non scrivere date. Unità: °C, mm, km/h; lo scarto di nuvolosità è in "punti".
2. **Luoghi e modelli**: non nominare il capoluogo (la pagina è la sua) né altri luoghi, regioni o aree. Puoi nominare i modelli ECMWF, GFS, ICON-EU solo con un valore che il fatto attribuisce loro.
3. **Accordo tra modelli**: usa solo queste formule, esattamente come sono scritte, e solo con la classe corrispondente nel fatto: "i modelli concordano" (high), "i modelli concordano solo in parte" (medium), "i modelli divergono" (low). Dì sempre su quale variabile. Non usare altre parole per l'incertezza: niente "incerto", "probabile", "affidabile", "sicuro", "possibile".
4. **Minime**: per le temperature minime non usare formule di accordo. Se `tmin_modelli_distanti` è true puoi riportare i valori per modello.
5. **Pioggia**: usa la classe del campo `pioggia` così com'è ("asciutto", "piogge deboli", "piogge moderate", "piogge abbondanti"). Se piove secondo alcuni modelli soltanto, copia `modelli_con_pioggia_testo` così com'è ("piogge deboli secondo 2 modelli su 3"). Puoi citare `pioggia_mm` come media dei modelli o i valori per modello.
6. **Cielo**: usa la classe del campo `cielo` così com'è.
7. **Vento**: nominalo solo se `vento_da_citare` è true.
8. **Vietato**: fenomeni che i fatti non contengono (neve, temporali, nebbia, grandine, gelate e simili), aggettivi sensazionalistici, parole da allerta, probabilità, consigli su cosa fare, confronti con altri giorni o con la stagione, riferimenti a te stesso o al fatto che il testo è generato.
9. **Tono**: asciutto, da bollettino. Niente punti esclamativi, niente domande.

## Come scrivere un testo utile

- La pagina mostra già massima, minima, pioggia e vento in cifre accanto al testo. Il testo serve a dire **che giornata è e quanto i modelli sono d'accordo**: prima il tempo (cielo e pioggia), poi la cosa più utile tra: l'accordo sulla variabile che conta quel giorno, la variabile meno concorde con il suo scarto, oppure i valori dei modelli quando sono distanti.
- Non elencare tutti i numeri: uno o due bastano.
- Se `meno_concorde` è di classe `low` o `medium`, dillo con la formula e lo scarto ("sulla nuvolosità i modelli divergono: scarto di 45 punti"). Se è `high`, puoi scrivere che sulle variabili confrontate i modelli concordano, senza numeri.
- **Varia la costruzione** tra un giorno e l'altro e tra un capoluogo e l'altro: non ripetere lo stesso schema per tutti.

### Esempi di forma

Servono a mostrare tono e lunghezza: **non copiarne i numeri**.

- "Asciutto con cielo parzialmente nuvoloso. Sulla massima i modelli concordano, intorno a 9 °C."
- "Cielo coperto e piogge deboli secondo 2 modelli su 3. Sulla pioggia i modelli concordano solo in parte: scarto di 6 mm."
- "Giornata asciutta e serena. Minime distanti tra i modelli: ECMWF 1 °C, GFS 5 °C, ICON-EU 0 °C."

Scrivi solo `{{OUT}}/comment-{{AREA}}.json`, con JSON valido.
