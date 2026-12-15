"""Archive the observations of the paired stations (config/stazioni.json): temperature in
wl-raw/observations/<day>.json.gz and, since 15 Dec 2026, rain and wind in wl-raw/observations_pw/<day>.json.gz
(a second file, so that the temperature days already archived stay untouched; rules in rain() and wind()).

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
RAIN_MAX, RAIN_MIN_COVER = 150.0, 0.85         # mm in one interval; share of the intervals of the day
WIND_MAX, WIND_MIN_INSTANTS = 250.0, 7         # km/h; instants out of eight
WIND_INSTANTS = (3, 6, 9, 12, 15, 18, 21, 24)  # hours after 00 UTC, the ones of the forecasts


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


def fetch(st, day):
    """Every product of the paired station from 00:00 of the day to 00:00 of the next one (one request)."""
    nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    d = get({"q": f"reftime:>={day} 00:00,<={nxt} 00:00;license:CCBY_COMPLIANT",
             "networks": st["net"], "lat": st["lat"], "lon": st["lon"], "stationDetails": "true"})
    prods = []
    for s in d.get("data", []):
        if abs(s["stat"]["lat"] - st["lat"]) > 1e-4 or abs(s["stat"]["lon"] - st["lon"]) > 1e-4:
            continue  # the API may return neighbours: keep the paired station only
        prods += s["prod"]
    return prods


def minute(ref, day):
    """Minutes from 00:00 of the day (1440 = 00:00 of the next day)."""
    return (0 if ref[:10] == day else 1440) + int(ref[11:13]) * 60 + int(ref[14:16])


def readings(prods, day):
    """Air temperature at 2 m, readings of the day only, as [HHMM, deg C] (unchanged since 13 Dec 2026)."""
    out = []
    for p in prods:
        if p["var"] == "B12101" and p["lev"] == "103,2000,0,0" and p["trange"] == "254,0,0":
            out += [(int(x["ref"][11:13] + x["ref"][14:16]), round(x["val"] - 273.15, 2)) for x in p["val"]
                    if x.get("rel", 1) == 1 and x["ref"][:10] == day]
    return sorted(set(out))


def daily(vals):
    good = [(t, v) for t, v in vals if LO <= v <= HI]
    hours = len({t // 100 for t, _ in good})
    ok = hours >= MIN_HOURS
    return {"tmin": min(v for _, v in good) if ok else None, "tmax": max(v for _, v in good) if ok else None,
            "hours": hours, "dropped": len(vals) - len(good)}


def rain(prods, day):
    """Rain of the day, 00-24 UTC (B13011 at the surface, accumulations over a period P ending at the reference time).
    The networks publish different periods: the one with the best coverage of the day is used (daily totals are left
    out: they follow other conventions). Each interval ending after 00:00 of the day and up to 00:00 of the next one
    counts; values below 0 or above RAIN_MAX mm in one interval are dropped one by one. The day is valid when at
    least RAIN_MIN_COVER of its intervals are there (a missing interval may hide rain).
    Kept: total, period, coverage, and the total of each hour (24 values, null where an hour has no interval)."""
    best = None
    for p in prods:
        tr = p["trange"].split(",")
        if p["var"] != "B13011" or p["lev"] != "1,0,0,0" or tr[0] != "1" or tr[1] != "0" or not 60 <= int(tr[2]) <= 3600:
            continue
        per = int(tr[2])
        vals = {}
        for x in p["val"]:
            m = minute(x["ref"], day)
            if x.get("rel", 1) == 1 and 0 < m <= 1440 and x["val"] is not None:
                vals[m] = x["val"]
        cover = len(vals) / (86400 / per)
        if vals and (best is None or (cover, per) > (best[0], best[1])):
            best = (cover, per, vals)
    if best is None:
        return {"prec": None, "prec_period_s": None, "prec_cover": 0, "prec_hours": None, "prec_dropped": 0}
    cover, per, vals = best
    good = {m: v for m, v in vals.items() if 0 <= v <= RAIN_MAX}
    hours = [None] * 24
    for m, v in good.items():
        h = (m - 1) // 60
        hours[h] = round((hours[h] or 0) + v, 2)
    ok = len(good) / (86400 / per) >= RAIN_MIN_COVER
    return {"prec": round(sum(good.values()), 2) if ok else None, "prec_period_s": per, "prec_cover": round(min(cover, 1), 3),
            "prec_hours": hours, "prec_dropped": len(vals) - len(good)}


def wind(prods, day):
    """Wind speed at 10 m (B11002, instantaneous reading) at the eight instants the forecasts use: 03, 06, ... 24 UTC
    (scripts/aggregate.py takes the daily maximum of the model values at those instants). In km/h; readings above
    WIND_MAX are dropped. The day is valid with at least WIND_MIN_INSTANTS of the eight; its value is their maximum.
    "wind_max_all" is the maximum of every reading of the day, kept for later use, not compared with the forecasts."""
    at, every = {}, []
    for p in prods:
        if p["var"] == "B11002" and p["lev"] == "103,10000,0,0" and p["trange"] == "254,0,0":
            for x in p["val"]:
                m = minute(x["ref"], day)
                if x.get("rel", 1) != 1 or x["val"] is None or not 0 < m <= 1440:
                    continue
                v = round(x["val"] * 3.6, 1)
                if not 0 <= v <= WIND_MAX:
                    continue
                every.append(v)
                if m % 180 == 0:
                    at[m // 60] = v
    inst = [at.get(h) for h in WIND_INSTANTS]
    n = sum(1 for v in inst if v is not None)
    return {"wind": max(v for v in inst if v is not None) if n >= WIND_MIN_INSTANTS else None, "wind_instants": inst,
            "wind_max_all": max(every) if every else None}


def write(f, out):
    # gzip with a fixed mtime: the same content always gives the same bytes
    f.write_bytes(gzip.compress((json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n").encode(), mtime=0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--today", default=None)
    ap.add_argument("--max-minutes", type=float, default=40)
    ap.add_argument("--only-day", default=None, help="one day, for trials")
    a = ap.parse_args()
    cfg = json.loads((ROOT / "config/stazioni.json").read_text(encoding="utf-8"))
    stations = {f"{pid}|{slot}": st for pid, e in cfg["points"].items() for slot, st in e.items()}
    today = date.fromisoformat(a.today) if a.today else datetime.now(timezone.utc).date()
    first, last = today - timedelta(days=WINDOW_DAYS), today - timedelta(days=SETTLE_DAYS)
    tdir, wdir = Path(a.raw) / "observations", Path(a.raw) / "observations_pw"
    tdir.mkdir(parents=True, exist_ok=True); wdir.mkdir(parents=True, exist_ok=True)
    stop = time.time() + a.max_minutes * 60
    written = []
    d = first
    while d <= last:
        day = d.isoformat()
        ft, fw = tdir / f"{day}.json.gz", wdir / f"{day}.json.gz"
        if (ft.exists() and fw.exists()) or time.time() > stop or (a.only_day and day != a.only_day):
            d += timedelta(days=1)
            continue
        temp, pw, failed = {}, {}, 0
        for key, st in stations.items():
            try:
                prods = fetch(st, day)
            except RuntimeError as e:
                print("ERR", key, d, str(e)[:120]); failed += 1; prods = []
            vals = readings(prods, day)
            base = {"net": st["net"], "lat": st["lat"], "lon": st["lon"]}
            temp[key] = {**base, "values": [list(x) for x in vals], **daily(vals)}
            pw[key] = {**base, **rain(prods, day), **wind(prods, day)}
            time.sleep(0.2)
        valid = sum(1 for r in temp.values() if r["tmin"] is not None)
        # one rule for both files: the day is written when the stations answered (share of valid temperature days)
        if valid / len(stations) < MIN_SHARE and d != first:
            print(f"{d}: only {valid}/{len(stations)} stations with a valid day, not written (retried at the next run)")
        else:
            head = {"schema_version": 1, "day": day, "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "source": "MeteoHub (Agenzia ItaliaMeteo), osservazioni pubbliche degli ultimi 10 giorni, CC BY 4.0 per rete",
                    "stations_version": cfg["version"]}
            if not ft.exists():
                write(ft, {**head, "rule": f"tmin/tmax 00-24 UTC; letture fuori da {LO:g}..{HI:g} °C scartate una per una; giorno valido con almeno {MIN_HOURS} ore",
                           "stations": temp})
                written.append(day)
                print(f"{d}: temperature written, {valid}/{len(stations)} stations with a valid day, {failed} request errors")
            if not fw.exists():
                nr, nw = sum(1 for r in pw.values() if r["prec"] is not None), sum(1 for r in pw.values() if r["wind"] is not None)
                write(fw, {**head, "rule": f"pioggia 00-24 UTC dalla somma degli intervalli del periodo con più copertura, valida con almeno {RAIN_MIN_COVER:.0%} degli intervalli; "
                                           f"vento a 10 m: massimo delle letture alle ore 03, 06, ... 24 UTC, valido con almeno {WIND_MIN_INSTANTS} su 8, in km/h",
                           "stations": pw})
                written.append(day + "(pw)")
                print(f"{d}: rain and wind written, {nr} stations with valid rain, {nw} with valid wind, of {len(stations)}")
        d += timedelta(days=1)
    print("written:", " ".join(written) or "none")


if __name__ == "__main__":
    main()
