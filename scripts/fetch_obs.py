"""Archive the observations of the paired stations (config/stazioni.json) into wl-raw/observations/<day>.json.gz.

Source: MeteoHub (Agenzia ItaliaMeteo), public data of the last 10 days, no account; one request per station and day,
air temperature at 2 m (B12101, level 103,2000,0,0, time range 254), only values with quality flag rel=1.
Networks: CC BY 4.0, attribution per network in config/stazioni.json.

Rules (decided on 13 Dec 2026):
- A day is archived once it is settled (at least 2 days old) and never rewritten: like a model run, it is immutable.
- It is written when at least MIN_SHARE of the stations have a valid day; otherwise the run waits for the next one,
  except on the last day still in the public window, which is written with what there is (better than losing it).
- Every reading is kept, in deg C to 2 decimals, as [HHMM, value]. Daily minimum and maximum (00-24 UTC) are computed
  with rule R1: single implausible readings are dropped (below -40 or above 48 deg C; 0 K is MeteoHub's missing-value
  code), and the day counts only with readings in at least 20 hours.
Usage: python scripts/fetch_obs.py --raw _raw [--today AAAA-MM-GG] [--max-minutes N]
"""
import argparse
import gzip
import json
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = "https://meteohub.agenziaitaliameteo.it/api/observations"
UA = {"User-Agent": "weatherledger/0.1 (personal non-commercial project; github.com/aveggiani)"}
WINDOW_DAYS, SETTLE_DAYS, MIN_SHARE, MIN_HOURS = 9, 2, 0.8, 20
LO, HI = -40.0, 48.0


def get(params, tries=3):
    url = API + "?" + urllib.parse.urlencode(params)
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return json.loads(r.read())
        except Exception as e:  # network errors and 5xx: retry, then give up on this station and day
            err = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{url}: {err}")


def readings(st, day):
    d = get({"q": f"reftime:>={day} 00:00,<={day} 23:59;product:B12101;license:CCBY_COMPLIANT",
             "networks": st["net"], "lat": st["lat"], "lon": st["lon"], "stationDetails": "true"})
    out = []
    for s in d.get("data", []):
        if abs(s["stat"]["lat"] - st["lat"]) > 1e-4 or abs(s["stat"]["lon"] - st["lon"]) > 1e-4:
            continue  # the API may return neighbours: keep the paired station only
        for p in s["prod"]:
            if p["var"] == "B12101" and p["lev"] == "103,2000,0,0" and p["trange"] == "254,0,0":
                out += [(int(x["ref"][11:13] + x["ref"][14:16]), round(x["val"] - 273.15, 2)) for x in p["val"] if x.get("rel", 1) == 1]
    return sorted(set(out))


def daily(vals):
    good = [(t, v) for t, v in vals if LO <= v <= HI]
    hours = len({t // 100 for t, _ in good})
    ok = hours >= MIN_HOURS
    return {"tmin": min(v for _, v in good) if ok else None, "tmax": max(v for _, v in good) if ok else None,
            "hours": hours, "dropped": len(vals) - len(good)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--today", default=None)
    ap.add_argument("--max-minutes", type=float, default=40)
    a = ap.parse_args()
    cfg = json.loads((ROOT / "config/stazioni.json").read_text(encoding="utf-8"))
    stations = {f"{pid}|{slot}": st for pid, e in cfg["points"].items() for slot, st in e.items()}
    today = date.fromisoformat(a.today) if a.today else datetime.now(timezone.utc).date()
    first, last = today - timedelta(days=WINDOW_DAYS), today - timedelta(days=SETTLE_DAYS)
    outdir = Path(a.raw) / "observations"
    outdir.mkdir(parents=True, exist_ok=True)
    stop = time.time() + a.max_minutes * 60
    written = []
    d = first
    while d <= last:
        f = outdir / f"{d.isoformat()}.json.gz"
        if f.exists() or time.time() > stop:
            d += timedelta(days=1)
            continue
        recs, failed = {}, 0
        for key, st in stations.items():
            try:
                vals = readings(st, d.isoformat())
            except RuntimeError as e:
                print("ERR", key, d, str(e)[:120]); failed += 1; vals = []
            recs[key] = {"net": st["net"], "lat": st["lat"], "lon": st["lon"], "values": [list(x) for x in vals], **daily(vals)}
            time.sleep(0.2)
        valid = sum(1 for r in recs.values() if r["tmin"] is not None)
        share = valid / len(stations)
        if share < MIN_SHARE and d != first:
            print(f"{d}: only {valid}/{len(stations)} stations with a valid day, not written (retried at the next run)")
        else:
            out = {"schema_version": 1, "day": d.isoformat(), "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "source": "MeteoHub (Agenzia ItaliaMeteo), osservazioni pubbliche degli ultimi 10 giorni, CC BY 4.0 per rete",
                   "stations_version": cfg["version"],
                   "rule": f"tmin/tmax 00-24 UTC; letture fuori da {LO:g}..{HI:g} °C scartate una per una; giorno valido con almeno {MIN_HOURS} ore",
                   "stations": recs}
            # gzip with a fixed mtime: the same content always gives the same bytes (about 75 kB instead of 310)
            f.write_bytes(gzip.compress((json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n").encode(), mtime=0))
            written.append(d.isoformat())
            print(f"{d}: written, {valid}/{len(stations)} stations with a valid day, {failed} request errors")
        d += timedelta(days=1)
    print("written:", " ".join(written) or "none")


if __name__ == "__main__":
    main()
