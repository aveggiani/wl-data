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
MAX_LEAD = 5


def score_day(day, obs, editions):
    """obs: {"<point>|<series>": {"tmin", "tmax"}}; editions: [(edition id, points table {"days", "points"})]."""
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
            for s in SERIES:
                o = obs.get(f"{pid}|{s}")
                if not o:
                    continue
                for v in VARS:
                    if o.get(v) is None or v not in e:
                        continue
                    vals = {m: x[k] for m, x in e[v]["m"].items() if x[k] is not None}
                    if e[v]["mean"][k] is not None:
                        vals["mean"] = e[v]["mean"][k]
                    for src, val in vals.items():
                        r = scores.setdefault((s, v, lead, src), [0, 0.0, 0.0])
                        err = val - o[v]
                        r[0] += 1; r[1] += err; r[2] += abs(err)
                    c = e[v].get("acc", "")[k:k + 1]
                    if c in ("H", "M", "L") and "mean" in vals:
                        a = agree.setdefault((s, v, lead, c), [0, 0.0])
                        a[0] += 1; a[1] += abs(vals["mean"] - o[v])
    return {
        "editions": sorted(used),
        "scores": [{"series": s, "var": v, "lead": lead, "source": src, "n": r[0], "sum": round(r[1], 2), "abs": round(r[2], 2)}
                   for (s, v, lead, src), r in sorted(scores.items())],
        "agreement": [{"series": s, "var": v, "lead": lead, "class": c, "n": a[0], "abs": round(a[1], 2)}
                      for (s, v, lead, c), a in sorted(agree.items())],
    }


def load_obs(path):
    o = json.loads(gzip.open(path).read())
    return o, {k: x for k, x in o["stations"].items() if x.get("tmin") is not None and x.get("tmax") is not None}


def build(day, raw):
    meta, obs = load_obs(Path(raw) / "observations" / f"{day}.json.gz")
    eds = []
    for p in sorted((ROOT / "data/points").glob("*.json")):
        if p.stem[:8] <= day.replace("-", ""):  # a run of a later date cannot have forecast this day
            tab = json.loads(p.read_text(encoding="utf-8"))
            if day in tab["days"]:
                eds.append((p.stem, tab))
    out = score_day(day, obs, eds)
    return {"schema_version": 1, "method_version": METHOD_VERSION, "day": day, "stations_version": meta["stations_version"],
            "stations": {s: sum(1 for k in obs if k.endswith("|" + s)) for s in SERIES}, **out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--day")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    out_dir = ROOT / "data/verification"
    days = [a.day] if a.day else sorted(p.name[:10] for p in (Path(a.raw) / "observations").glob("*.json.gz"))
    new = 0
    for day in days:
        target = out_dir / f"{day}.json"
        if target.exists() and not a.day:
            continue
        v = build(day, a.raw)
        if not v["editions"]:
            print(f"{day}: no edition forecast this day, skipped")
            continue
        n = sum(r["n"] for r in v["scores"] if r["source"] == "mean")
        print(f"{day}: {len(v['editions'])} editions, {v['stations']['fuori']} stations out of town, {v['stations']['citta']} in town, {n} comparisons")
        if a.write and not target.exists():
            out_dir.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
            new += 1
    print(f"new={new}")


if __name__ == "__main__":
    main()
