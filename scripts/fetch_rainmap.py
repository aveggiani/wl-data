"""Archive the daily rain map of the Civil Protection Department, one file per UTC day (decided by the owner on
17 Dec 2026, phase 2 started early like the other observations).

Source: Radar-DPC platform, product CUM24 (rain of the last 24 hours on a 0.01 degree grid, from the rain gauges of
the regional networks), REST API without account. The file with time 00:00 UTC of day D+1 is the day D, 00-24 UTC
(checked against our stations on 17 Dec 2026: Output\\202612-radar on the owner's PC). Licence CC BY-SA 4.0,
attribution "Radar-DPC": the values derived here carry the same licence (docs/licenze.md).

For every day from START to yesterday that is not archived yet:
  R2    observations/rainmap/<day>.tif        the file as downloaded, never replaced (fingerprint in the json below)
  git   wl-raw/observations_map/<day>.json.gz  what the project uses: for each of the 112 points the value of its
        cell and the mean within half a step of the common grid (the area a 0.25 degree model cell stands for), and the
        same mean on every node of the common grid of the editions (schemas/observations-map.schema.json)
A day is written once and never rewritten. A download that fails is only reported: the day is taken at the next run
(the platform keeps the files for months, measured on 17 Dec 2026: 1 June 2026 was still there).
A file that cannot be read (the provider changed its format) is kept in R2 and makes the run end with code 1.

Usage: python scripts/fetch_rainmap.py --raw _raw [--today AAAA-MM-GG] [--only-day AAAA-MM-GG] [--max-days N]
       python scripts/fetch_rainmap.py --raw _raw --missing      # prints the days still to archive, no request
       --no-store --keep <dir>: trials without R2, the GeoTIFF files are kept in <dir>
"""
import argparse
import gzip
import hashlib
import json
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = "https://radar-api.protezionecivile.it"
UA = {"User-Agent": "weatherledger/0.1 (personal non-commercial project; github.com/aveggiani)", "Content-Type": "application/json"}
PRODUCT = "CUM24"
START = date(2026, 12, 3)   # first day of the forecast archive
READY_AFTER_MIN = 40        # the file of 00:00 UTC is asked for from 00:40 on
MIN_COVER = 0.5             # a node of the common grid needs data in at least half of its cells
MIN_VALID_SHARE = 0.3       # of the whole image: below this the file is taken as broken (normally about 0.62)


def missing_days(raw, today, now=None):
    now = now or datetime.now(timezone.utc)
    last = today - timedelta(days=1)
    if today == now.date() and now.hour * 60 + now.minute < READY_AFTER_MIN:
        last -= timedelta(days=1)
    out, d = [], START
    while d <= last:
        if not (Path(raw) / "observations_map" / f"{d.isoformat()}.json.gz").exists():
            out.append(d)
        d += timedelta(days=1)
    return out


def download(day):
    """The GeoTIFF of the 24 hours ending at 00:00 UTC of the day after `day`, and the name the provider gives it."""
    t = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=1)
    body = json.dumps({"productType": PRODUCT, "productDate": int(t.timestamp() * 1000)}).encode()
    with urllib.request.urlopen(urllib.request.Request(f"{API}/downloadProduct", data=body, headers=UA, method="POST"), timeout=60) as r:
        j = json.loads(r.read())
    with urllib.request.urlopen(urllib.request.Request(j["url"], headers={"User-Agent": UA["User-Agent"]}), timeout=120) as r:
        return r.read(), j["key"], t


def build(day, blob, provider_key, t, r2_key):
    import numpy as np  # only here: --missing needs nothing
    import rainmap
    grid = rainmap.read_geotiff(blob)
    a, lon0, lat0, dx, dy = grid
    valid = float(np.isfinite(a).mean())
    if valid < MIN_VALID_SHARE:
        raise rainmap.RainMapError(f"only {valid:.0%} of the cells have data")
    pipeline = json.loads((ROOT / "config/pipeline.json").read_text(encoding="utf-8"))
    step, half = pipeline["common_grid_step_deg"], pipeline["common_grid_step_deg"] / 2
    points = {}
    for p in json.loads((ROOT / "config/punti.json").read_text(encoding="utf-8"))["points"]:
        m, cover = rainmap.box_mean(grid, p["lon"], p["lat"], half)
        points[p["id"]] = {"cell": rainmap.cell(grid, p["lon"], p["lat"]), "box": m, "box_cover": cover}
    return {
        "schema_version": 1, "day": day.isoformat(), "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "Piattaforma Radar-DPC (Dipartimento della Protezione Civile), prodotto CUM24: pioggia delle 24 ore dai pluviometri delle reti regionali, interpolata",
        "license": "CC BY-SA 4.0", "attribution": "Radar-DPC",
        "product": PRODUCT, "product_time": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "provider_key": provider_key,
        "file": {"key": r2_key, "bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()},
        "grid": {"lon0": round(lon0, 6), "lat0": round(lat0, 6), "dx": round(dx, 6), "dy": round(dy, 6), "nx": int(a.shape[1]), "ny": int(a.shape[0])},
        "rule": f"giorno 00-24 UTC = file delle 00:00 UTC del giorno dopo; punto: cella che lo contiene (cell) e media delle celle con dato entro {half:g}° (box); "
                f"griglia comune: media delle celle entro {half:g}° da ogni nodo, nulla sotto il {MIN_COVER:.0%} di celle con dato; mm al decimo",
        "valid_share": round(valid, 3), "max_mm": round(float(np.nanmax(a)), 1),
        "points": points,
        "common": rainmap.common_values(grid, pipeline["bbox"], step, MIN_COVER),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--today")
    ap.add_argument("--only-day")
    ap.add_argument("--max-days", type=int, default=30)
    ap.add_argument("--missing", action="store_true")
    ap.add_argument("--no-store", action="store_true")
    ap.add_argument("--keep", type=Path)
    a = ap.parse_args()
    today = date.fromisoformat(a.today) if a.today else datetime.now(timezone.utc).date()
    days = [date.fromisoformat(a.only_day)] if a.only_day else missing_days(a.raw, today)[:a.max_days]
    if a.missing:
        print(" ".join(d.isoformat() for d in days))
        return
    out_dir = Path(a.raw) / "observations_map"
    out_dir.mkdir(parents=True, exist_ok=True)
    written, broken = [], 0
    for day in days:
        target = out_dir / f"{day.isoformat()}.json.gz"
        if target.exists():
            continue
        try:
            blob, provider_key, t = download(day)
        except Exception as e:  # noqa: BLE001  network, 404, 5xx: the day waits for the next run
            print(f"{day}: not downloaded ({str(e)[:120]}), retried at the next run")
            continue
        r2_key = f"observations/rainmap/{day.isoformat()}.tif"
        try:
            if a.keep:
                a.keep.mkdir(parents=True, exist_ok=True)
                (a.keep / f"{day.isoformat()}.tif").write_bytes(blob)
            if not a.no_store:
                import tempfile
                import store
                with tempfile.TemporaryDirectory() as tmp:
                    p = Path(tmp) / "map.tif"
                    p.write_bytes(blob)
                    # replace_orphan: the json is not archived yet, so an object left by a failed run may be replaced
                    print(f"{day}: R2 {store.upload(p, None, None, replace_orphan=True, key=r2_key, content_type="image/tiff")}")
            doc = build(day, blob, provider_key, t, r2_key)
        except Exception as e:  # noqa: BLE001
            import rainmap
            if isinstance(e, rainmap.RainMapError):
                broken += 1
                print(f"::error::{day}: the rain map cannot be read ({e}); the file is in R2, nothing derived")
            else:
                print(f"{day}: not archived ({type(e).__name__}: {str(e)[:160]}), retried at the next run")
            continue
        # gzip with a fixed mtime: the same content always gives the same bytes
        target.write_bytes(gzip.compress((json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode(), mtime=0))
        written.append(day.isoformat())
        n = sum(1 for v in doc["points"].values() if v["cell"] is not None)
        print(f"{day}: written, {n}/{len(doc['points'])} points with data, max {doc['max_mm']} mm, {doc['file']['bytes']} bytes")
    print("written:", " ".join(written) or "none")
    sys.exit(1 if broken else 0)


if __name__ == "__main__":
    main()
