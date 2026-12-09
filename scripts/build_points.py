"""Build config/punti.json from the GeoNames Italy extract (CC BY 4.0).
Points = Italian province capitals (GeoNames feature codes PPLC, PPLA, PPLA2).
Usage: python scripts/build_points.py <path to GeoNames IT.txt> [--date YYYY-MM-DD]
Download: https://download.geonames.org/export/dump/IT.zip
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGIONS = {"01": "Abruzzo", "02": "Basilicata", "03": "Calabria", "04": "Campania", "05": "Emilia-Romagna",
           "06": "Friuli Venezia Giulia", "07": "Lazio", "08": "Liguria", "09": "Lombardia", "10": "Marche",
           "11": "Molise", "12": "Piemonte", "13": "Puglia", "14": "Sardegna", "15": "Sicilia", "16": "Toscana",
           "17": "Trentino-Alto Adige", "18": "Umbria", "19": "Valle d'Aosta", "20": "Veneto"}
# GeoNames main name is sometimes the English exonym
ITALIAN = {"Rome": "Roma", "Milan": "Milano", "Turin": "Torino", "Naples": "Napoli", "Florence": "Firenze",
           "Venice": "Venezia", "Genoa": "Genova", "Padua": "Padova", "Mantua": "Mantova",
           "Reggio nell'Emilia": "Reggio Emilia"}
EXCLUDE_IDS = set()  # geoname ids to drop (see rule below for entries with population 0)
BBOX = (36.0, 47.5, 6.0, 19.0)  # lat min, lat max, lon min, lon max


def slug(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def main():
    src = Path(sys.argv[1])
    date = sys.argv[sys.argv.index("--date") + 1] if "--date" in sys.argv else None
    areas = json.loads((ROOT / "config" / "aree.json").read_text(encoding="utf-8"))["areas"]
    region_area = {r: a["id"] for a in areas for r in a["regions"]}
    points, skipped = [], []
    for line in src.read_text(encoding="utf-8").splitlines():
        c = line.split("\t")
        if c[7] not in ("PPLC", "PPLA", "PPLA2") or c[8] != "IT":
            continue
        if int(c[0]) in EXCLUDE_IDS or int(c[14] or 0) == 0:
            skipped.append(c[1])  # population 0 = not a real populated place (data error)
            continue
        name = ITALIAN.get(c[1], c[1])
        region = REGIONS[c[10]]
        lat, lon = round(float(c[4]), 4), round(float(c[5]), 4)
        official = c[15].strip()
        points.append({
            "id": slug(name), "name": name, "province": c[11], "region": region, "area": region_area[region],
            "lat": lat, "lon": lon,
            "elevation_m": int(official) if official else int(c[16]),
            "elevation_source": "geonames:elevation" if official else "geonames:dem",
            "geoname_id": int(c[0]), "population": int(c[14]), "station": None,
        })
    points.sort(key=lambda p: p["id"])
    out = {"description": "Punti di previsione e verifica: capoluoghi di provincia. Generato da scripts/build_points.py, non modificare a mano.",
           "source": {"name": "GeoNames", "url": "https://download.geonames.org/export/dump/IT.zip",
                      "license": "CC BY 4.0", "extracted": date},
           "bbox": dict(zip(("lat_min", "lat_max", "lon_min", "lon_max"), BBOX)), "points": points}
    (ROOT / "config" / "punti.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(points)} points written; skipped: {skipped}")


if __name__ == "__main__":
    main()
