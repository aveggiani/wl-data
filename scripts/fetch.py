"""Download the newest complete run of every active source and archive it in the raw store:
forecasts/<source>/<YYYYMMDD_HH>/{run.json, points.json} in git, grids.i16.gz in the R2 bucket (see store.py)

- A run already in the archive is never touched (the archive is immutable): reruns are safe.
- A run is written only when every needed field was downloaded; otherwise it is left for the next attempt.
- One source failing does not stop the others. Sources with the most requests (ECMWF, one per field) come last, and
  the whole fetch has a time limit (--max-minutes): the runs already archived are pushed whatever happens to the rest.
- A source may have a mirror (access.mirror in config/sources.json): each step is asked there first, then to the
  portal of the centre when the mirror fails or does not have the file yet. run.json says which servers were used.
- Exit code 1 on a storage error, and on the run in which a source becomes stale (no run younger than 36 h).
- With grids_store = r2 (config/pipeline.json) the grid file is uploaded before the run appears in the archive:
  without R2 credentials nothing is archived.
Usage: python scripts/fetch.py --raw <path to wl-raw> [--only <source id>] [--run YYYYMMDD_HH] [--max-age-h 36]
"""
import argparse
import hashlib
import json
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
from jsonschema import Draft202012Validator, FormatChecker

from aggregate import VARIABLES, cell_info, daily_fields, needed_steps, pick_cells, point_values
import native
import store
from common import (ROOT, active_sources, crop, fetch_ecmwf_fields, grib_messages, http_get, load_config, maybe_bunzip,
                    read_i16, storage_box, url_fields, write_i16, DeadlineError)

SCALE = 10  # stored grid values are tenths: 0.1 °C, 0.1 mm, 0.1 km/h
LAYOUT = ("little-endian int16, gzip, value = stored / scale, -32768 = missing; "
          "shape [day][variable][lat south to north][lon west to east]")
MISSING = -32768


def schema(name):
    return Draft202012Validator(json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")),
                                format_checker=FormatChecker())


def candidate_runs(source, max_age_h):
    t = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    for _ in range(max_age_h):
        if f"{t.hour:02d}" in source["runs_utc"]:
            yield t.strftime("%Y%m%d_%H")
        t -= timedelta(hours=1)


def servers(access):
    """[(index url, file url, attempts, timeout s)] in the order they are asked: the mirror, when there is one, then the portal."""
    portal = (access["index_url"], access["url"], 3, 120)
    m = access.get("mirror")
    return [(m["index_url"], m["url"], 2, 30), portal] if m else [portal]


def download_step(source, run, step, roles, deadline=None):
    """Returns (GRIB bytes with the fields of `roles` at `step`, bytes downloaded, requests, server)."""
    acc, fmt = source["access"], url_fields(run, step)
    names = {source["fields"][r]["short_name"] for r in roles}
    if acc["method"] == "index_byte_range":
        options = servers(acc)
        for i, (index_url, url, tries, timeout) in enumerate(options):
            try:
                data, found = fetch_ecmwf_fields(index_url.format(**fmt), url.format(**fmt), names, tries=tries, timeout=timeout, deadline=deadline)
                if found != names:
                    raise ValueError(f"step {step}: fields {sorted(names - found)} not in the file")
                return data, len(data), len(names) + 1, urlsplit(url).netloc
            except DeadlineError:
                raise
            except Exception as e:  # noqa: BLE001 - whatever went wrong here, the next server may work
                if i == len(options) - 1:
                    raise
                print(f"{source['id']} {run} step {step}: {urlsplit(url).netloc} failed ({str(e)[:80]}), trying {urlsplit(options[i + 1][1]).netloc}")
    if acc["method"] == "server_subset":  # the URL asks for every field; unwanted ones are ignored when decoding
        data = http_get(acc["url"].format(**fmt), deadline=deadline)
        if not data.startswith(b"GRIB"):
            raise ValueError(f"step {step}: the server did not return GRIB data")
        return data, len(data), 1, urlsplit(acc["url"]).netloc
    if acc["method"] == "file_per_field":
        data, size = b"", 0
        for r in roles:
            var = source["fields"][r]["file_var"]
            raw = http_get(acc["url"].format(var=var, VAR=var.upper(), **fmt), deadline=deadline)
            size += len(raw)
            data += maybe_bunzip(raw, source)
        return data, size, len(roles), urlsplit(acc["url"]).netloc
    raise ValueError(f"unknown access method {acc['method']}")


def load_static(raw, source):
    d = raw / "static" / source["id"]
    meta = json.loads((d / "static.json").read_text(encoding="utf-8"))
    g = meta["grid"]
    shape = (g["nlat"], g["nlon"])
    return g, read_i16(d / "height.i16.gz", shape, 1), read_i16(d / "land.i16.gz", shape, 1000)


def fetch_run(source, run, raw, pipeline, points, deadline=None):
    """Download, aggregate and write one run. Raises if the run is not completely available."""
    t0 = time.time()
    need, days = needed_steps(source, run)
    if not days:
        raise ValueError("the configured steps cover no full UTC day")
    by_step = {}
    for role, steps in need.items():
        for s in steps:
            by_step.setdefault(s, []).append(role)
    steps = sorted(by_step)
    # cheapest availability test: the last step is published last
    last = download_step(source, run, steps[-1], by_step[steps[-1]], deadline)
    workers = 1 if source["access"]["method"] == "server_subset" else 4
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(lambda s: download_step(source, run, s, by_step[s], deadline), steps[:-1])) + [last]
    by_name = {f["short_name"]: role for role, f in source["fields"].items()}
    wanted = lambda m, step: by_name.get(m["short_name"]) if by_name.get(m["short_name"]) in by_step[step] else None
    pm = pipeline["point_method"]
    sgrid, height, land = load_static(raw, source)
    fields, pts, extra = {}, {}, {}
    if source["grid"]["type"] == "unstructured":
        # native grid: keep the cells of our box, compute everything on them, resample to the regular grid at the end
        nat = native.load(raw / "static" / source["id"] / "native.npz")
        cells, clat, clon, nh, nl = nat["cells"], nat["lat"], nat["lon"], nat["height"], nat["land"]
        uuid, total = str(nat["grid_uuid"]), int(nat["total_cells"])
        for (data, *_), step in zip(res, steps):
            for m in grib_messages(data):
                role = wanted(m, step)
                if role is None:
                    continue
                if m.get("grid_uuid") != uuid or len(m["values"]) != total:
                    raise ValueError(f"step {step}: the model grid changed (rerun fetch_static.py)")
                fields[(role, m["start_h"], m["end_h"])] = m["values"][cells]
        daily, problems = daily_fields(fields, days, source["fields"]["prec"]["to_mm"], source["fields"]["cloud"].get("to_percent", 1))
        if problems:
            raise ValueError("incomplete run: " + "; ".join(problems[:4]))
        for p in points:
            near, best = native.pick_cells(clat, clon, nh, nl, p["lat"], p["lon"], p["elevation_m"])
            pts[p["id"]] = dict(
                cell_raw=native.cell_info(clat, clon, nh, nl, near, p["lat"], p["lon"]),
                cell_corrected=native.cell_info(clat, clon, nh, nl, best, p["lat"], p["lon"]),
                raw=point_values(daily, near),
                corrected=point_values(daily, best, float(nh[best]) - p["elevation_m"], pm["lapse_rate_c_per_km"]))
        grid = sgrid
        daily = {v: [native.to_regular(a, nat["node_map"], grid) for a in daily[v]] for v in VARIABLES}
        extra = dict(resampled_from=dict(grid="unstructured", grid_uuid=uuid, cells=int(len(cells)), method="nearest cell"))
    else:
        box, grid = storage_box(), None
        for (data, *_), step in zip(res, steps):
            for m in grib_messages(data):
                role = wanted(m, step)
                if role is None:
                    continue
                g, v = crop(m, box)
                if grid is None:
                    grid = g
                elif g != grid:
                    raise ValueError(f"step {step}: field {m['short_name']} is on a different grid")
                fields[(role, m["start_h"], m["end_h"])] = v
        if sgrid != grid:
            raise ValueError(f"forecast grid {grid} differs from the static grid {sgrid}: rerun fetch_static.py")
        daily, problems = daily_fields(fields, days, source["fields"]["prec"]["to_mm"], source["fields"]["cloud"].get("to_percent", 1))
        if problems:
            raise ValueError("incomplete run: " + "; ".join(problems[:4]))
        for p in points:
            near, best = pick_cells(grid, height, land, p["lat"], p["lon"], p["elevation_m"])
            pts[p["id"]] = dict(
                cell_raw=cell_info(grid, height, land, near, p["lat"], p["lon"]),
                cell_corrected=cell_info(grid, height, land, best, p["lat"], p["lon"]),
                raw=point_values(daily, near),
                corrected=point_values(daily, best, float(height[best]) - p["elevation_m"], pm["lapse_rate_c_per_km"]))
    day_names = [d for _, d in days]
    points_doc = dict(source=source["id"], run=run, point_method_version=pm["version"], days=day_names, points=pts)
    schema("points-file").validate(points_doc)

    out = raw / "forecasts" / source["id"] / run
    tmp = out.with_name(out.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    stack = np.stack([np.stack([daily[v][i] for v in VARIABLES]) for i in range(len(days))])
    files = {"grids.i16.gz": write_i16(tmp / "grids.i16.gz", stack, SCALE)}
    body = (json.dumps(points_doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    (tmp / "points.json").write_bytes(body)
    files["points.json"] = dict(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
    run_doc = dict(source=source["id"], run=run, fetched_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   days=day_names, variables=list(VARIABLES), grid=grid, layout=LAYOUT, scale=SCALE,
                   grids_store=pipeline["grids_store"], point_method_version=pm["version"], points=len(pts), requests=sum(r[2] for r in res),
                   bytes_downloaded=sum(r[1] for r in res), servers=dict(sorted(Counter(r[3] for r in res).items())), seconds=round(time.time() - t0, 1), files=files, complete=True,
                   **extra)
    schema("run").validate(run_doc)
    (tmp / "run.json").write_text(json.dumps(run_doc, indent=1) + "\n", encoding="utf-8")
    if pipeline["grids_store"] == "r2":
        # the run is not in the archive yet, so a leftover object from a failed job may be replaced
        store.upload(tmp / "grids.i16.gz", source["id"], run, replace_orphan=True)
    tmp.rename(out)  # the run appears in the archive only when everything is written (and uploaded)
    return run_doc


def source_state(raw, sources, now):
    """Latest archived run and health of every active source. ok: latest run younger than 24 h; late: up to 36 h; stale: older."""
    out = {}
    for s in sources:
        runs = sorted(p.parent.name for p in (raw / "forecasts" / s["id"]).glob("*/run.json"))
        if not runs:
            out[s["id"]] = dict(last_run=None, age_h=None, health="stale")
            continue
        age = (now - datetime.strptime(runs[-1], "%Y%m%d_%H").replace(tzinfo=timezone.utc)).total_seconds() / 3600
        out[s["id"]] = dict(last_run=runs[-1], age_h=round(age, 1), health="ok" if age <= 24 else "late" if age <= 36 else "stale")
    return out


def write_state(raw, sources):
    """state/sources.json changes only when a new run is archived or a health value changes, so idle runs make no commit."""
    now = datetime.now(timezone.utc)
    new = source_state(raw, sources, now)
    path = raw / "state" / "sources.json"
    old = json.loads(path.read_text(encoding="utf-8"))["sources"] if path.exists() else {}
    newly_stale = [k for k, v in new.items() if v["health"] == "stale" and old.get(k, {}).get("health") != "stale"]
    key = lambda d: {k: (v["last_run"], v["health"]) for k, v in d.items()}
    if key(old) != key(new):
        doc = dict(updated_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"), sources=new)
        schema("state").validate(doc)
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    for sid, v in new.items():
        print(f"state {sid}: {v['health']}, last run {v['last_run']} ({v['age_h']} h old)")
    return new, newly_stale


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--only")
    ap.add_argument("--run")
    ap.add_argument("--max-age-h", type=int, default=36)
    ap.add_argument("--state-only", action="store_true", help="only rewrite state/sources.json from the archive (after a run was set aside)")
    ap.add_argument("--max-minutes", type=float, default=18, help="time limit of all the downloads together (the job has 25)")
    a = ap.parse_args()
    deadline = time.time() + a.max_minutes * 60
    if not a.raw.is_dir():
        sys.exit(f"raw store not found: {a.raw}")
    if a.state_only:
        write_state(a.raw, list(active_sources()))
        return
    pipeline, points = load_config("pipeline"), load_config("punti")["points"]
    if pipeline["grids_store"] == "r2":
        try:
            store.client()
        except store.StoreError as e:
            sys.exit(f"ERROR: {e}")
    failed = 0
    # ECMWF last: it was the slow one, and the others must not wait for it
    for s in sorted(active_sources(), key=lambda s: s["access"]["method"] == "index_byte_range"):
        if a.only and s["id"] != a.only:
            continue
        last_error = "no candidate run"
        for run in ([a.run] if a.run else candidate_runs(s, a.max_age_h)):
            if (a.raw / "forecasts" / s["id"] / run / "run.json").exists():
                print(f"{s['id']} {run}: already archived")
                break
            try:
                d = fetch_run(s, run, a.raw, pipeline, points, deadline)
                print(f"{s['id']} {run}: archived, {len(d['days'])} days, {d['requests']} requests, "
                      f"{d['bytes_downloaded'] / 1e6:.1f} MB downloaded, {d['seconds']} s, from {', '.join(d['servers'])}, "
                      f"{sum(f['bytes'] for f in d['files'].values()) / 1e3:.0f} kB stored")
                break
            except store.StoreError as e:  # a storage problem is not solved by trying an older run
                last_error = f"{run}: {e}"
                failed += 1
                print(f"{s['id']}: FAILED, storage error ({last_error})")
                break
            except DeadlineError as e:  # not a reason to look for an older run
                last_error = f"{run}: {e}"
                print(f"::warning::{s['id']} {run}: stopped, {e}")
                break
            except Exception as e:  # noqa: BLE001 - not published yet, removed, or incomplete: try the previous run
                last_error = f"{run}: {str(e)[:200]}"
                print(f"{s['id']} {run}: not available ({str(e)[:120]})")
        else:  # not an error by itself: the source state below decides when this becomes an alert
            print(f"{s['id']}: no complete run found ({last_error})")
    state, newly_stale = write_state(a.raw, [s for s in active_sources() if not a.only or s["id"] == a.only])
    stale = [k for k, v in state.items() if v["health"] == "stale"]
    if stale:
        print(f"STALE: no run younger than 36 h for {', '.join(stale)}")
    # the job fails (and the owner is alerted) on a storage error, and once when a source becomes stale:
    # not at every later run, which would send the same alert several times a day
    sys.exit(1 if failed or newly_stale else 0)


if __name__ == "__main__":
    main()
