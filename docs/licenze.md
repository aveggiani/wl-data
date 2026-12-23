# Licenze e attribuzioni

Una fonte entra in `config/sources.json` come attiva solo dopo essere stata registrata qui (vincolo 4).

| Fonte | Licenza | Attribuzione richiesta | Termini | Verificata il | Come |
|---|---|---|---|---|---|
| ECMWF IFS (dati aperti) | CC BY 4.0 e condizioni d'uso ECMWF | © ECMWF; indicare le rielaborazioni | https://www.ecmwf.int/en/forecasts/datasets/open-data | 2026-12-03 | Documentazione ECMWF sui dati aperti. Dal 24 dicembre 2026 i file si leggono prima dalla copia su Google Cloud (`ecmwf-open-data`), indicata da ECMWF: stessi file, stessa licenza e attribuzione |
| NOAA GFS | Pubblico dominio; CC0 1.0 per i dati diffusi via NODD | Richiesta, non obbligatoria. Vietato suggerire approvazione o affiliazione NOAA; i dati rielaborati non vanno presentati come originali | https://registry.opendata.aws/noaa-gfs-bdp-pds | 2026-12-03 | Scheda NOAA nel registro dati aperti AWS. Nota: la pipeline legge da NOMADS, altro canale della stessa NOAA |
| DWD ICON-EU | CC BY 4.0 | "Deutscher Wetterdienst"; indicare le rielaborazioni | https://www.dwd.de/EN/service/copyright/copyright_node.html | 2026-12-02 | Catalogo dati tedesco (scheda previsione numerica) e README del server |
| ICON-2I (MeteoHub) | CC BY 4.0 | "Agenzia ItaliaMeteo in cooperation with Arpae Emilia-Romagna Idro-Meteo-Clima Service" | https://meteohub.agenziaitaliameteo.it/app/license | 2026-12-02 | Pagina licenze di MeteoHub |
| Reti di osservazione su MeteoHub | CC BY 4.0 per tutte le 23 reti usate in `config/stazioni.json` (comprese MeteoNetwork e le reti regionali) | Ente gestore di ciascuna rete: campo `attribution` di ogni rete in `config/stazioni.json` | https://meteohub.agenziaitaliameteo.it/app/license | 2026-12-13 | Licenza letta per rete dall'API di MeteoHub (`datasets/<rete>?licenceSpecs=true`). Abruzzo e Valle d'Aosta: solo MeteoNetwork |
| Piattaforma Radar-DPC: pioggia cumulata in 24 ore (`CUM24`), archiviata dal 17 dicembre 2026 | CC BY-SA 4.0 | "Radar-DPC" come fonte; **le opere derivate vanno rilasciate con la stessa licenza**: vale per `wl-raw/observations_map`, per i valori e i punteggi che ne derivano in `wl-data` e per le mappe del sito costruite da questi dati | https://mappe.protezionecivile.gov.it/en/risks-maps-and-dashboards/radar-map/ e https://dpc-radar.readthedocs.io/it/latest/ | 2026-12-17 | Pagina della piattaforma e documentazione, lette il 17 dicembre. Dati elaborati in tempo reale senza validazione, a scopo informativo. Il prodotto HRD (individuazione di piogge intense) non si usa: vincolo 3 |
| GeoNames (punti) | CC BY 4.0 | "GeoNames" con link | https://download.geonames.org/export/dump/readme.txt | 2026-12-03 | File readme dell'estrazione |
| ESA WorldCover 10 m 2021 v200 (tipo di stazione) | CC BY 4.0 | "© ESA WorldCover project / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium" | https://worldcover2021.esa.int/download | 2026-12-13 | Pagina di download ufficiale. Usato solo per classificare le stazioni (suolo costruito entro 500 m), non mostrato come mappa |
| Registro stazioni ARPA Lombardia (quote mancanti) | CC0 1.0 | Non richiesta; si indica "ARPA - Regione Lombardia" | https://www.dati.lombardia.it (dataset nf78-nj6b) | 2026-12-13 | Metadati del dataset sul portale |
| Météo-France ARPEGE | Da verificare | — | — | — | Non attivabile |

## Da fare

- Rileggere i termini ECMWF e DWD alla fonte e copiare qui il testo esatto dell'attribuzione richiesta, prima della messa online.
- Confine e coste per le mappe: scegliere la fonte (Natural Earth, pubblico dominio) e registrarla.
