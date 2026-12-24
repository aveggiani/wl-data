"""Write the public projection of the newest edition into a checkout of wl-site.

The site reads only these files (contract in wl-site/README.md). Nothing else leaves wl-data, and the R2 bucket stays
private: only the grid of the edition being published is copied into the site.

  src/data/edition.json     edition header and grid block of the manifest, plus projection_version
  src/data/stats.json       data/stats/<edition>.json, byte for byte
  src/data/points.json      data/points/<edition>.json, byte for byte
  src/data/places.json      config/punti.json: public fields of the 112 points
  src/data/accordo.json     config/accordo.json
  src/data/sources.json     config/sources.json: the sources of the edition and the active ones, with licence,
                            steps, host and GRIB fields read (never the full URLs)
  src/data/areas.json       config/aree.json
  src/data/pipeline.json    config/pipeline.json: the parameters the method page explains
  public/data/grid.i16.gz   R2 editions/<edition>/grids.i16.gz, checked against the manifest
  src/data/archive.json     every edition up to the published one: header and a summary of Italy and the areas
  src/data/evolution.json   the values of each model on the coming days in the last editions, point by point
                            (how the forecast for a day changed from one edition to the next)
  src/data/comment.json     the automatic comment of the edition, only when config/pipeline.json has comment_public
                            true and data/comments/<edition>.json exists with status "ok" for exactly these days;
                            otherwise {"edition", "available": false, "reason"}: the site then shows the data alone.
                            Without a comment, "intense" lists the days and areas over a threshold of
                            config/soglie.json, with the fixed text and the links: they never depend on the model

  src/data/verification.json  forecasts against observations, aggregated from data/verification (scripts/verify.py)
  src/data/observed.json    the rain observed in the last days (data/observed_rain, from the daily rain map of the
                            Civil Protection Department, CC BY-SA 4.0): values of the capitals and of the common grid,
                            next to what the edition of the day before forecast for the same capitals
  src/data/city_comments.json  the automatic texts of the capitals (data/city_comments/<edition>.json): per capital
                            and day {"testo", "fixed"}; same conditions and same fallback as comment.json, with
                            city_comment_public

The output depends only on the edition, its comments and the configuration (no timestamps of its own), so publishing
the same edition twice changes nothing in wl-site and the workflow pushes nothing. A new edition is published first
without a comment; when the comment stage has merged its file, publish runs again and adds it.

Usage: python scripts/publish.py --site <wl-site checkout> [--edition AAAAMMGG_HH] [--grid <local grids.i16.gz>]
Exit code 1 when the projection cannot be built: then nothing is written and the site keeps the previous edition.
"""
import argparse
import hashlib
import json
from urllib.parse import urlsplit
import sys
import tempfile
from pathlib import Path

from facts import day_label, intense_flags

ROOT = Path(__file__).resolve().parents[1]
PROJECTION_VERSION = 7  # 2: archive, evolution (2026-12-10); 3: comment, 4: city_comments, 5: fields in sources (2026-12-15); 6: observed rain (2026-12-17); 7: intense days without a comment (2026-12-24)
OBSERVED_DAYS = 14      # days of observed rain kept in observed.json
EVOLUTION_DAYS_BACK = 6  # editions of the last N days before the published one go into evolution.json
CLASS = {"high": "H", "medium": "M", "low": "L"}
PLACE_FIELDS = ("id", "name", "province", "region", "area", "lat", "lon", "elevation_m", "population")
PIPELINE_FIELDS = ("bbox", "common_grid_step_deg", "day_definition", "horizon_days", "edition", "point_method", "variables")
EDITION_FIELDS = ("edition", "status", "models", "missing_models", "days", "agreement_version", "created_at")
GRID_FIELDS = ("grid", "layers", "variables", "scale", "bytes", "sha256")


class PublishError(RuntimeError):
    pass


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def dump(obj):
    # one line, like the files the site had from the start; the site never needs to diff them by eye
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def newest_edition():
    eds = sorted(p.stem for p in (ROOT / "data" / "editions").glob("*.json"))
    if not eds:
        raise PublishError("no edition in data/editions")
    return eds[-1]


def projection(edition, grid_blob):
    """Every file of the projection as {path in wl-site: bytes}. Raises PublishError on any inconsistency."""
    m = load(f"data/editions/{edition}.json")
    files = {}
    for kind in ("stats", "points"):
        f = m["files"][kind]
        blob = (ROOT / f["path"]).read_bytes()
        if sha(blob) != f["sha256"]:
            raise PublishError(f"{f['path']}: content differs from the fingerprint in the manifest")
        files[f"src/data/{kind}.json"] = blob
    g = m["grids"]
    if len(grid_blob) != g["bytes"] or sha(grid_blob) != g["sha256"]:
        raise PublishError(f"grid of {edition}: size or fingerprint differs from the manifest")
    files["public/data/grid.i16.gz"] = grid_blob

    head = {"projection_version": PROJECTION_VERSION, **{k: m[k] for k in EDITION_FIELDS},
            "grids": {k: g[k] for k in GRID_FIELDS}}
    files["src/data/edition.json"] = dump(head)

    punti = load("config/punti.json")["points"]
    files["src/data/places.json"] = dump([{k: p.get(k) for k in PLACE_FIELDS} for p in punti])

    used = set(m["models"]) | set(m["missing_models"])
    srcs = [s for s in load("config/sources.json")["sources"]
            if s["kind"] == "forecast" and (s["status"] == "active" or s["id"] in used)]
    files["src/data/sources.json"] = dump([{
        "id": s["id"], "name": s["name"], "provider": s["provider"], "license": s["license"]["name"],
        "verified": s["license"]["verified"], "attribution": s["license"]["attribution"],
        "terms_url": s["license"]["terms_url"], "runs_utc": s["runs_utc"], "grid_step_deg": s["grid"]["step_deg"],
        "grid_type": s["grid"]["type"],
        # what is read from each source, for the page of the model (projection 5): steps, where from, GRIB fields
        "steps_h": s["steps_h"], "access": {"method": s["access"]["method"], "account": s["access"]["account"],
                                            "host": urlsplit(s["access"]["url"]).netloc},
        "fields": {k: {"name": f.get("file_var") or f["short_name"], "units": f["units"], "window": f["window"].split(" (")[0],
                       **({"every_h": f["every_h"]} if "every_h" in f else {})} for k, f in s["fields"].items()},
        "static": {k: f.get("file_var") or f["short_name"] for k, f in s.get("static", {}).items()},
    } for s in srcs])

    files["src/data/accordo.json"] = dump(load("config/accordo.json"))
    files["src/data/areas.json"] = dump(load("config/aree.json")["areas"])
    pipe = load("config/pipeline.json")
    files["src/data/pipeline.json"] = dump({k: pipe[k] for k in PIPELINE_FIELDS})

    files["src/data/archive.json"] = dump(archive(edition))
    files["src/data/evolution.json"] = dump(evolution(edition))
    files["src/data/verification.json"] = dump(verification(m["models"]))
    files["src/data/observed.json"] = dump(observed(edition))
    soglie = load("config/soglie.json")
    com, city = comment(m, pipe), city_comments(m, pipe, soglie)
    by_area, by_city = intense(json.loads(files["src/data/points.json"]), punti, load("config/aree.json")["areas"], soglie)
    fixed = {"fixed_text": soglie["fixed_text"], "links": [{"label": x["label"], "url": x["url"]} for x in soglie["links"]]}
    if not com["available"] and by_area:
        com["intense"] = {**fixed, "days": by_area}
    if not city["available"] and by_city:
        city["intense"] = {**fixed, "cities": by_city}
    files["src/data/comment.json"] = dump(com)
    files["src/data/city_comments.json"] = dump(city)
    check(m, files)
    return files


def intense(points, punti, areas, soglie):
    """The days over a threshold, from the points alone: ([{"day", "label", "areas"}], {capital: [day indexes]})."""
    days = points["days"]
    flags = intense_flags(points, areas, punti, soglie)
    by_area = [{"day": d, "label": day_label(d), "areas": [a["name"] for a in areas if (a["id"], k) in flags]} for k, d in enumerate(days)]
    over = lambda e, k: any(vals[k] is not None and vals[k] >= t["value"] for v, t in soglie["thresholds"].items()  # noqa: E731
                            for vals in e.get(v, {"m": {}})["m"].values())
    by_city = {pid: ks for pid, e in sorted(points["points"].items()) if (ks := [k for k in range(len(days)) if over(e, k)])}
    return [x for x in by_area if x["areas"]], by_city


def comment(m, pipe):
    """Public part of the automatic comment of the edition, or the reason why there is none. Never an error: a
    missing, rejected or inconsistent comment must not stop the data (the site shows them without a comment).
    The fact ids stay in wl-data: the site does not have the facts they point to."""
    ed = m["edition"]

    def none(reason):
        return {"edition": ed, "available": False, "reason": reason}

    if not pipe.get("comment_public"):
        return none("hidden")
    path = ROOT / "data" / "comments" / f"{ed}.json"
    if not path.exists():
        return none("missing")
    try:
        c = json.loads(path.read_text(encoding="utf-8"))
        if c["status"] != "ok" or c["errors"]:
            return none("rejected")
        if c["edition"] != ed or [d["day"] for d in c["days"]] != m["days"]:
            return none("inconsistent")
        text = lambda x: x["testo"] if x else None  # noqa: E731
        days = [{"day": d["day"], "label": d["label"], "sintesi": text(d["sintesi"]), "nota_fissa": d.get("nota_fissa"),
                 "aree": [{"area": a["area"], "name": a["name"], "fixed": bool(a["fixed"]), "testo": a["testo"]}
                          for a in d["aree"]],
                 "incertezza": text(d.get("incertezza"))} for d in c["days"]]
        return {"edition": ed, "available": True, "generated_at": c["generated_at"], "model": c["model"],
                "links": [{"label": x["label"], "url": x["url"]} for x in c["links"]], "days": days}
    except (KeyError, TypeError, ValueError):
        return none("inconsistent")


def city_comments(m, pipe, soglie):
    """Public part of the texts of the capitals, or the reason why there are none. Never an error (see comment)."""
    ed = m["edition"]

    def none(reason):
        return {"edition": ed, "available": False, "reason": reason}

    if not pipe.get("city_comment_public"):
        return none("hidden")
    path = ROOT / "data" / "city_comments" / f"{ed}.json"
    if not path.exists():
        return none("missing")
    try:
        c = json.loads(path.read_text(encoding="utf-8"))
        if c["status"] != "ok":
            return none("rejected")
        if c["edition"] != ed or c["days"] != m["days"] or any(len(v) != len(m["days"]) for v in c["cities"].values()):
            return none("inconsistent")
        cities = {pid: [{"testo": d["testo"], "fixed": bool(d["fixed"])} for d in days] for pid, days in sorted(c["cities"].items())}
        return {"edition": ed, "available": True, "generated_at": c["generated_at"], "model": c["model"],
                "fixed_text": soglie["fixed_text"],  # shown on the days the model does not comment
                "links": [{"label": x["label"], "url": x["url"]} for x in soglie["links"]],
                "cities": cities}
    except (KeyError, TypeError, ValueError, AttributeError):
        return none("inconsistent")


def networks():
    """The networks of the paired stations, for the attribution each one asks for (CC BY 4.0): name and site."""
    st = load("config/stazioni.json")
    used = {x["net"] for p in st["points"].values() for x in p.values() if x}
    out = {}  # two network codes can belong to the same body: one line each
    for k, n in st["networks"].items():
        if k in used:
            out.setdefault(n["attribution"], {"name": n.get("attribution_description") or n["attribution"], "short": n["attribution"], "url": n.get("url")})
    return sorted(out.values(), key=lambda x: x["name"].lower())


VERIFY_LEADS = (1, 2, 3, 4)  # leads pooled in the headline numbers: the same-day forecast and the fifth day are shown apart


def verification(models):
    """Aggregate of data/verification/*.json and data/verification_pw/*.json (sums written by scripts/verify.py) for
    the page "Chi ci ha preso". bias = mean error (forecast minus observation), mae = mean absolute error; n =
    comparisons (capital, day, edition). overall and agreement pool the leads of VERIFY_LEADS; by_lead keeps them
    apart; by_day is the same headline day by day. Sources: the models of the published edition, then "mean".
    Temperatures (deg C) are at the top level; rain (mm, with the wet/dry outcomes at 1 mm) and wind (km/h) under
    "pw", with their own period: their observations start later and come from fewer stations."""
    sources = [*models, "mean"]

    def read(folder):
        d = ROOT / "data" / folder
        return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(d.glob("*.json"))] if d.is_dir() else []

    def cell(x):
        if not x or not x[0]:
            return None
        out = {"n": x[0], "bias": round(x[1] / x[0], 2), "mae": round(x[2] / x[0], 2)}
        if any(x[3:]):
            out.update(hit=x[3], miss=x[4], fa=x[5], cn=x[6])
        return out

    def aggregate(days, variables, series=("fuori", "citta")):
        def table(rows, keep):
            acc = {}
            for r in rows:
                if keep(r) and r["source"] in sources and r["var"] in variables:
                    x = acc.setdefault((r["series"], r["var"], r["source"]), [0, 0.0, 0.0, 0, 0, 0, 0])
                    x[0] += r["n"]; x[1] += r["sum"]; x[2] += r["abs"]
                    for i, k in enumerate(("hit", "miss", "fa", "cn")):
                        x[3 + i] += r.get(k, 0)
            return {s: {v: {src: cell(acc.get((s, v, src))) for src in sources} for v in variables} for s in series}

        every = [r for d in days for r in d["scores"]]
        pooled = lambda r: r["lead"] in VERIFY_LEADS  # noqa: E731
        agree = {}
        for d in days:
            for r in d["agreement"]:
                if r["lead"] in VERIFY_LEADS:
                    x = agree.setdefault((r["series"], r["var"], r["class"]), [0, 0.0])
                    x[0] += r["n"]; x[1] += r["abs"]
        return {
            "first_day": days[0]["day"], "last_day": days[-1]["day"], "days": len(days),
            "overall": table(every, pooled),
            "by_lead": [{"lead": k, **table(every, lambda r, k=k: r["lead"] == k)} for k in sorted({r["lead"] for r in every})],
            "by_day": [{"day": d["day"], **table(d["scores"], pooled)} for d in days],
            "agreement": {s: {v: {c: ({"n": agree[(s, v, c)][0], "mae": round(agree[(s, v, c)][1] / agree[(s, v, c)][0], 2)} if (s, v, c) in agree else None)
                                  for c in ("H", "M", "L")} for v in variables} for s in series},
        }

    temp, pw = read("verification"), read("verification_pw")
    if not temp:
        return {"available": False}
    mean = lambda xs: round(sum(xs) / len(xs)) if xs else 0  # noqa: E731
    out = {"available": True, "method_version": max(d["method_version"] for d in temp), "pooled_leads": list(VERIFY_LEADS), "sources": sources,
           "wet_mm": 1.0, "stations": {s: mean([d["stations"][s] for d in temp]) for s in ("fuori", "citta")},
           "networks": networks(), **aggregate(temp, ("tmin", "tmax"))}
    out["pw"] = ({"available": True, "stations": {s: {v: mean([d["stations"][s][v] for d in pw]) for v in ("prec", "wind")} for s in ("fuori", "citta")},
                  **aggregate(pw, ("prec", "wind"))} if pw else {"available": False})
    # rain against the daily rain map of the Civil Protection Department (since 17 Dec 2026): every capital, two
    # series ("area" = mean of the map around the capital, "cella" = its cell). Derived from Radar-DPC data, CC BY-SA 4.0.
    rmap = read("verification_map")
    out["map"] = ({"available": True, "license": rmap[-1]["license"], "attribution": rmap[-1]["attribution"],
                   "points": {s: mean([d["points"][s] for d in rmap]) for s in ("area", "cella")},
                   **aggregate(rmap, ("prec",), ("area", "cella"))} if rmap else {"available": False})
    return out


def observed(edition):
    """The last OBSERVED_DAYS days of data/observed_rain (written by scripts/verify.py from the rain map), newest
    first. For each day: the values of the capitals as [cell, area mean], the common grid, and "forecast": what the
    capitals had in the edition of 00 UTC of the day before (one day ahead; when that edition is missing, the latest
    earlier one that covers the day), as {capital: [mean of the models, each model in the order of "models"]}.
    Only editions up to the published one are read. {"available": false} while there is no day."""
    d = ROOT / "data" / "observed_rain"
    files = sorted(d.glob("*.json"))[-OBSERVED_DAYS:] if d.is_dir() else []
    if not files:
        return {"available": False}
    eds = editions_up_to(edition)
    days, grid, head = [], None, None
    for f in reversed(files):
        o = json.loads(f.read_text(encoding="utf-8"))
        day = o["day"]
        g = {k: v for k, v in o["common"].items() if k != "values"}
        if grid is None:
            grid, head = g, {k: o[k] for k in ("source", "license", "attribution")}
        elif g != grid:
            continue  # a day on another grid cannot be drawn with the others: left out
        before = [e for e in eds if e[:8] < day.replace("-", "")]
        wanted = [e for e in before if e.endswith("_00")][-1:] + before[::-1]   # the 00 UTC run of the day before first
        fc = None
        for e in wanted:
            tab = json.loads((ROOT / "data" / "points" / f"{e}.json").read_text(encoding="utf-8"))
            if day in tab["days"]:
                k = tab["days"].index(day)
                fc = {"edition": e, "models": tab["models"],
                      "points": {pid: [x["prec"]["mean"][k], *[x["prec"]["m"].get(mod, [None] * (k + 1))[k] for mod in tab["models"]]]
                                 for pid, x in sorted(tab["points"].items()) if "prec" in x}}
                break
        days.append({"day": day, "product_time": o["product_time"], "max_mm": o["max_mm"], "points": o["points"],
                     "grid": o["common"]["values"], "forecast": fc})
    return {"available": True, **head, "grid": grid, "days": days}


def editions_up_to(edition):
    return sorted(p.stem for p in (ROOT / "data" / "editions").glob("*.json") if p.stem <= edition)


def archive(edition):
    """Newest first. For each edition: header and, for Italy and each area, day by day and variable by variable,
    the mean and the agreement class (H M L, - when not compared); for rain also the mean share of wet points."""
    out = []
    for ed in reversed(editions_up_to(edition)):
        m = load(f"data/editions/{ed}.json")
        st = load(m["files"]["stats"]["path"])
        areas = {}
        for aid, a in st["areas"].items():
            rows = []
            for d in a["days"]:
                row = {}
                for v, x in d.items():
                    if v == "day" or not isinstance(x, dict) or "mean" not in x:
                        continue
                    cell = [x["mean"], CLASS.get(x.get("agreement", {}).get("class"), "-")]
                    if "wet_share" in x:
                        ws = list(x["wet_share"].values())
                        cell.append(round(sum(ws) / len(ws), 2))
                    row[v] = cell
                rows.append(row)
            areas[aid] = rows
        out.append({"edition": ed, "status": m["status"], "models": m["models"], "missing_models": m["missing_models"],
                    "days": m["days"], "created_at": m["created_at"], "areas": areas})
    return out


def evolution(edition):
    """Target days: from the first day of the published edition on. Editions: those of the last EVOLUTION_DAYS_BACK
    days that cover at least one target day, oldest first. For each point, variable and model: a list over the
    editions of a list over the target days (null where that edition does not cover the day or lacks the variable)."""
    m = load(f"data/editions/{edition}.json")
    first = m["days"][0]
    from datetime import date, timedelta
    d0 = date(int(edition[:4]), int(edition[4:6]), int(edition[6:8])) - timedelta(days=EVOLUTION_DAYS_BACK)
    eds, metas = [], []
    for ed in editions_up_to(edition):
        if ed[:8] < d0.strftime("%Y%m%d"):
            continue
        em = load(f"data/editions/{ed}.json")
        if any(d >= first for d in em["days"]):
            eds.append(ed)
            metas.append(em)
    days = sorted({d for em in metas for d in em["days"] if d >= first})
    variables = [v for v in m["grids"]["variables"] if v != "wdir"]
    models = sorted({x for em in metas for x in em["models"]}, key=lambda x: (x not in m["models"], m["models"].index(x) if x in m["models"] else 0))
    pts = {}
    tables = [load(em["files"]["points"]["path"])["points"] for em in metas]
    for pid in load(m["files"]["points"]["path"])["points"]:
        pv = {}
        for v in variables:
            pm = {}
            for mod in models:
                rows = []
                for em, tab in zip(metas, tables):
                    vals = tab.get(pid, {}).get(v, {}).get("m", {}).get(mod)
                    rows.append([vals[em["days"].index(d)] if vals and d in em["days"] else None for d in days])
                pm[mod] = rows
            pv[v] = pm
        pts[pid] = pv
    # the same history for Italy and the macro-areas (means over the capitals, from the stats of each edition):
    # the last edition alone is the forecast of the coming days model by model, the whole list is how it changed
    stats = [load(em["files"]["stats"]["path"])["areas"] for em in metas]
    areas = {}
    for aid in stats[-1]:
        av = {}
        for v in variables:
            am = {}
            for mod in models:
                rows = []
                for em, st in zip(metas, stats):
                    by_day = {d["day"]: d for d in st.get(aid, {}).get("days", [])}
                    rows.append([by_day.get(d, {}).get(v, {}).get("models", {}).get(mod) for d in days])
                am[mod] = rows
            av[v] = am
        areas[aid] = av
    return {"editions": eds, "days": days, "variables": variables, "models": models, "points": pts, "areas": areas}


def check(m, files):
    """Rules the site relies on and no single wl-data schema covers."""
    stats, points = (json.loads(files[f"src/data/{k}.json"]) for k in ("stats", "points"))
    places = {p["id"] for p in json.loads(files["src/data/places.json"])}
    sources = {s["id"] for s in json.loads(files["src/data/sources.json"])}
    for obj, name in ((stats, "stats"), (points, "points")):
        for k in ("edition", "status", "models", "days", "agreement_version"):
            if obj[k] != m[k]:
                raise PublishError(f"{name}.{k} differs from the manifest")
    if missing := set(m["models"]) - sources:
        raise PublishError(f"models without a source entry: {sorted(missing)}")
    if unknown := set(points["points"]) - places:
        raise PublishError(f"points without a place: {sorted(unknown)}")
    if not {"mean", "spread"} <= set(m["grids"]["layers"]):
        raise PublishError("grid without mean and spread layers")
    for pid, e in points["points"].items():
        if lost := [v for v in m["grids"]["variables"] if v not in e]:
            raise PublishError(f"point {pid}: no values for {lost}")


def write(site, files):
    changed = []
    for rel, blob in sorted(files.items()):
        p = site / rel
        if p.exists() and p.read_bytes() == blob:
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(blob)
        changed.append(rel)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=Path, required=True, help="checkout of wl-site")
    ap.add_argument("--edition", help="default: the newest in data/editions")
    ap.add_argument("--grid", type=Path, help="local copy of the edition grid (default: download from R2)")
    a = ap.parse_args()
    try:
        if not (a.site / "package.json").exists():
            raise PublishError(f"{a.site} is not a wl-site checkout")
        edition = a.edition or newest_edition()
        m = load(f"data/editions/{edition}.json")
        if a.grid:
            grid_blob = a.grid.read_bytes()
        else:
            import store  # only here: a run with --grid needs neither boto3 nor the R2 secrets
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / store.GRIDS
                store.download(path, None, None, m["grids"]["sha256"], key=m["grids"]["key"])
                grid_blob = path.read_bytes()
        files = projection(edition, grid_blob)
    except (PublishError, OSError, KeyError) as e:
        sys.exit(f"ERROR: {e}")
    except Exception as e:  # noqa: BLE001  (store errors, network)
        sys.exit(f"ERROR: {type(e).__name__}: {e}")
    changed = write(a.site, files)
    com = json.loads(files["src/data/comment.json"])
    print("comment: " + ("published" if com["available"] else f"none ({com['reason']})"))
    com = json.loads(files["src/data/city_comments.json"])
    print("city comments: " + ("published" if com["available"] else f"none ({com['reason']})"))
    print(f"edition {edition} ({m['status']}, {len(m['models'])} models): "
          + (f"{len(changed)} file(s) changed: {', '.join(changed)}" if changed else "no change"))


if __name__ == "__main__":
    main()
