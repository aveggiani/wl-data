"""Forecast against observations, one settled day at a time: data/verification/<day>.json (phase 2, started early on
15 Dec 2026 by decision of the owner, so that the public page grows with the data).

For an observed UTC day D (wl-raw/observations/<D>.json.gz, minimum and maximum temperature of the paired stations)
every edition that forecast D is compared with it: error = forecast at the capital (corrected value, the one the site
shows) minus the observation, for each model and for the mean of the models. No adjustment for the height of the
station. The two series of config/stazioni.json are never mixed: "fuori" (out of town) and "citta" (in town).
lead = days from the date of the run to D (0 = same day; the 12 UTC run never has lead 0).

The file keeps sums, not means, so that any period can be aggregated exactly later (scripts/publish.py):
  scores     one row per series, variable, lead and source (model id or "mean"): n, sum of errors, sum of absolute errors
  agreement  one row per series, variable, lead and agreement class of that capital and day (H, M, L): n and sum of
             absolute errors of the mean of the models. It is what tells whether the agreement index separates good
             days from bad ones (gate G2).
Rain and wind (since 15 Dec 2026) are scored the same way from wl-raw/observations_pw into data/verification_pw/<day>.json:
rain as the total of the day in mm, wind as the daily maximum of the readings at the eight instants of the forecasts.
Rain against the daily rain map of the Civil Protection Department (since 17 Dec 2026, wl-raw/observations_map,
scripts/fetch_rainmap.py) is scored into data/verification_map/<day>.json for all the 112 capitals, with two series
that are never mixed: "area" = mean of the map within half a step of the common grid around the capital (what a
0.25 degree model cell stands for) and "cella" = the 0.01 degree cell of the capital. The map is an interpolation of
the rain gauges of the regional networks: it is not independent of the stations, it covers the places without one.
The same run copies what the site shows of the map into data/observed_rain/<day>.json (values of the capitals and
of the common grid). Both files derive from Radar-DPC data and carry its licence, CC BY-SA 4.0.
A day is written once and never rewritten (the observations are immutable; so are the editions). No timestamps:
the same inputs give the same bytes.
Usage: python scripts/verify.py --raw _raw [--day AAAA-MM-GG] [--write]
"""
import argparse
import gzip
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
METHOD_VERSION = 1
SERIES = ("fuori", "citta")
VARS = ("tmin", "tmax")
VARS_PW = ("prec", "wind")   # since 15 Dec 2026, from wl-raw/observations_pw, in data/verification_pw
WET_MM = 1.0                 # a day counts as wet from 1 mm, the same limit as the "asciutto" class of the site
MAX_LEAD = 5
SERIES_MAP = ("area", "cella")   # rain map: mean around the capital, cell of the capital
MAP_LICENSE = {"source": "Radar-DPC, prodotto CUM24 (Dipartimento della Protezione Civile)", "license": "CC BY-SA 4.0", "attribution": "Radar-DPC"}


def score_day(day, obs, editions, variables=VARS, series=SERIES):
    """obs: {"<point>|<series>": {variable: value}}; editions: [(edition id, points table {"days", "points"})].
    For rain each score row also counts wet/dry outcomes at WET_MM: hit (forecast and observed), miss (observed
    only), fa (forecast only, false alarm), cn (neither)."""
    scores, agree, used = {}, {}, []
    d = date.fromisoformat(day)
    for ed, tab in editions:
        if day not in tab["days"]:
            continue
        k = tab["days"].index(day)
        lead = (d - date(int(ed[:4]), int(ed[4:6]), int(ed[6:8]))).days
        if not 0 <= lead <= MAX_LEAD:
            continue
        used.append(ed)
        for pid, e in tab["points"].items():
            for s in series:
                o = obs.get(f"{pid}|{s}")
                if not o:
                    continue
                for v in variables:
                    if o.get(v) is None or v not in e:
                        continue
                    vals = {m: x[k] for m, x in e[v]["m"].items() if x[k] is not None}
                    if e[v]["mean"][k] is not None:
                        vals["mean"] = e[v]["mean"][k]
                    for src, val in vals.items():
                        r = scores.setdefault((s, v, lead, src), [0, 0.0, 0.0, 0, 0, 0, 0])
                        err = val - o[v]
                        r[0] += 1; r[1] += err; r[2] += abs(err)
                        if v == "prec":
                            r[3 + (0 if val >= WET_MM and o[v] >= WET_MM else 1 if o[v] >= WET_MM else 2 if val >= WET_MM else 3)] += 1
                    c = e[v].get("acc", "")[k:k + 1]
                    if c in ("H", "M", "L") and "mean" in vals:
                        a = agree.setdefault((s, v, lead, c), [0, 0.0])
                        a[0] += 1; a[1] += abs(vals["mean"] - o[v])
    return {
        "editions": sorted(used),
        "scores": [{"series": s, "var": v, "lead": lead, "source": src, "n": r[0], "sum": round(r[1], 2), "abs": round(r[2], 2),
                    **({"hit": r[3], "miss": r[4], "fa": r[5], "cn": r[6]} if v == "prec" else {})}
                   for (s, v, lead, src), r in sorted(scores.items())],
        "agreement": [{"series": s, "var": v, "lead": lead, "class": c, "n": a[0], "abs": round(a[1], 2)}
                      for (s, v, lead, c), a in sorted(agree.items())],
    }


def load_obs(path, variables):
    o = json.loads(gzip.open(path).read())
    return o, {k: x for k, x in o["stations"].items() if any(x.get(v) is not None for v in variables)}


def editions_for(day):
    eds = []
    for p in sorted((ROOT / "data/points").glob("*.json")):
        if p.stem[:8] <= day.replace("-", ""):  # a run of a later date cannot have forecast this day
            tab = json.loads(p.read_text(encoding="utf-8"))
            if day in tab["days"]:
                eds.append((p.stem, tab))
    return eds


def build_map(day, raw):
    """Rain of the editions against the rain map of the day. Returns (verification file, public copy of the map)."""
    m = json.loads(gzip.open(Path(raw) / "observations_map" / f"{day}.json.gz").read())
    obs = {}
    for pid, x in m["points"].items():
        if x["box"] is not None:
            obs[f"{pid}|area"] = {"prec": x["box"]}
        if x["cell"] is not None:
            obs[f"{pid}|cella"] = {"prec": x["cell"]}
    out = score_day(day, obs, editions_for(day), ("prec",), SERIES_MAP)
    head = {"schema_version": 1, "day": day, **MAP_LICENSE, "product_time": m["product_time"]}
    ver = {**head, "method_version": METHOD_VERSION, "wet_mm": WET_MM,
           "points": {s: sum(1 for k in obs if k.endswith("|" + s)) for s in SERIES_MAP}, **out}
    pub = {**head, "file_sha256": m["file"]["sha256"], "max_mm": m["max_mm"],
           "points": {pid: [x["cell"], x["box"]] for pid, x in sorted(m["points"].items())}, "common": m["common"]}
    return ver, pub


def build(day, raw, kind="t"):
    """kind "t": temperatures from observations/; "pw": rain and wind from observations_pw/."""
    variables, folder = (VARS, "observations") if kind == "t" else (VARS_PW, "observations_pw")
    meta, obs = load_obs(Path(raw) / folder / f"{day}.json.gz", variables)
    out = score_day(day, obs, editions_for(day), variables)
    count = lambda s, vs: sum(1 for k, x in obs.items() if k.endswith("|" + s) and all(x.get(v) is not None for v in vs))  # noqa: E731
    stations = ({s: count(s, VARS) for s in SERIES} if kind == "t"
                else {s: {v: count(s, (v,)) for v in VARS_PW} for s in SERIES})
    return {"schema_version": 1, "method_version": METHOD_VERSION, "day": day, "stations_version": meta["stations_version"],
            "stations": stations, **out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--day")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    new = 0
    for kind, folder, out_name in (("t", "observations", "verification"), ("pw", "observations_pw", "verification_pw")):
        out_dir, src = ROOT / "data" / out_name, Path(a.raw) / folder
        days = [a.day] if a.day else sorted(p.name[:10] for p in src.glob("*.json.gz")) if src.is_dir() else []
        for day in days:
            target = out_dir / f"{day}.json"
            if (target.exists() and not a.day) or not (src / f"{day}.json.gz").exists():
                continue
            v = build(day, a.raw, kind)
            if not v["editions"]:
                print(f"{day} ({out_name}): no edition forecast this day, skipped")
                continue
            n = sum(r["n"] for r in v["scores"] if r["source"] == "mean")
            print(f"{day} ({out_name}): {len(v['editions'])} editions, stations {json.dumps(v['stations'])}, {n} comparisons")
            if a.write and not target.exists():
                out_dir.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
                new += 1
    # rain map: the public copy is written for every day of the map, the scores only when an edition forecast the day
    src, dump = Path(a.raw) / "observations_map", lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n"  # noqa: E731
    for day in ([a.day] if a.day else sorted(p.name[:10] for p in src.glob("*.json.gz")) if src.is_dir() else []):
        tv, tp = ROOT / "data/verification_map" / f"{day}.json", ROOT / "data/observed_rain" / f"{day}.json"
        if (tv.exists() and tp.exists() and not a.day) or not (src / f"{day}.json.gz").exists():
            continue
        ver, pub = build_map(day, a.raw)
        n = sum(r["n"] for r in ver["scores"] if r["source"] == "mean")
        print(f"{day} (verification_map): {len(ver['editions'])} editions, points {json.dumps(ver['points'])}, {n} comparisons")
        if a.write:
            for target, doc in ((tp, pub), (tv, ver if ver["editions"] else None)):
                if doc is not None and not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(dump(doc), encoding="utf-8")
                    new += 1
    print(f"new={new}")


if __name__ == "__main__":
    main()
