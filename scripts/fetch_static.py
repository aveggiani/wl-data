"""Download model height and land-sea mask for every active source, crop them to the storage box and write them
to the raw store: static/<source>/{static.json, height.i16.gz, land.i16.gz}.
These fields do not change between runs: run this once, and again only when a model changes its grid.
Usage: python scripts/fetch_static.py --raw <path to wl-raw> [--only <source id>] [--check]
"""
import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

import native
from jsonschema import Draft202012Validator, FormatChecker

from common import (ROOT, active_sources, crop, fetch_ecmwf_fields, grib_messages, http_get, load_config, maybe_bunzip,
                    read_i16, storage_box, url_fields, write_i16)

LAYOUT = "little-endian int16, gzip, value = stored / scale, rows south to north, columns west to east"


def candidates(source, hours_back=48):
    """Most recent runs first."""
    now = datetime.now(timezone.utc)
    t = now.replace(minute=0, second=0, microsecond=0)
    for _ in range(hours_back):
        if f"{t.hour:02d}" in source["runs_utc"]:
            yield t.strftime("%Y%m%d"), f"{t.hour:02d}"
        t -= timedelta(hours=1)


def download(source, date, hh):
    acc, st = source["access"], source["static"]
    names = {st["height"]["short_name"], st["land"]["short_name"]}
    fmt = url_fields(f"{date}_{hh}", 0)
    if acc["method"] == "index_byte_range":
        data, found = fetch_ecmwf_fields(acc["index_url"].format(**fmt), acc["url"].format(**fmt), names)
        if found != names:
            raise ValueError(f"missing static fields: {sorted(names - found)}")
        return data
    if acc["method"] == "server_subset":
        return http_get(acc["static_url"].format(**fmt))
    if acc["method"] == "file_per_field":
        data = b""
        for key in [k for k in ("height", "land", "lat", "lon") if k in st]:
            var = st[key]["file_var"]
            data += maybe_bunzip(http_get(acc["static_url"].format(var=var, VAR=var.upper(), **fmt)), source)
        return data
    raise ValueError(f"unknown access method {acc['method']}")


def build(source, raw):
    st, box, last = source["static"], storage_box(), None
    for date, hh in candidates(source):
        try:
            data = download(source, date, hh)
            break
        except Exception as e:  # noqa: BLE001  - run not published yet, or already removed: try the previous one
            last = e
    else:
        raise RuntimeError(f"{source['id']}: no run available in the last 48 h ({last})")
    native_arrays = None
    if source["grid"]["type"] == "unstructured":
        # native grid: keep the cells of our box and prepare the resampling to the regular grid used for the maps
        flat = {}
        for m in grib_messages(data):
            for key in ("height", "land", "lat", "lon"):
                if m["short_name"] == st[key]["short_name"]:
                    flat[key], uuid = m["values"], m.get("grid_uuid")
        if set(flat) != {"height", "land", "lat", "lon"}:
            raise ValueError(f"{source['id']}: static fields not found in the files (got {sorted(flat)})")
        cells = native.select_cells(flat["lat"], flat["lon"], box)
        grid = native.target_grid(box, source["grid"]["step_deg"])
        lat, lon = flat["lat"][cells], flat["lon"][cells]
        node_map = native.nearest_map(lat, lon, grid)
        native_arrays = dict(cells=cells, lat=lat.astype(np.float32), lon=lon.astype(np.float32),
                             height=(flat["height"][cells] / st["height"].get("divide_by", 1)).astype(np.float32),
                             land=np.clip(flat["land"][cells], 0, 1).astype(np.float32), node_map=node_map,
                             grid_uuid=np.array(uuid), total_cells=np.array(len(flat["lat"])))
        height = native.to_regular(native_arrays["height"], node_map, grid)
        land = native.to_regular(native_arrays["land"], node_map, grid)
    else:
        fields = {}
        for m in grib_messages(data):
            for key in ("height", "land"):
                if m["short_name"] == st[key]["short_name"]:
                    fields[key] = crop(m, box)
        if set(fields) != {"height", "land"}:
            raise ValueError(f"{source['id']}: static fields not found in the file (got {sorted(fields)})")
        grid = fields["height"][0]
        if fields["land"][0] != grid:
            raise ValueError(f"{source['id']}: height and land are on different grids")
        if abs(grid["step_deg"] - source["grid"]["step_deg"]) > 1e-6:
            raise ValueError(f"{source['id']}: grid step {grid['step_deg']} differs from the registry ({source['grid']['step_deg']})")
        height = fields["height"][1] / st["height"].get("divide_by", 1)
        land = np.clip(fields["land"][1], 0, 1)
    out = raw / "static" / source["id"]
    out.mkdir(parents=True, exist_ok=True)
    meta = dict(source=source["id"], from_run=f"{date}_{hh}", fetched_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                grid=grid, layout=LAYOUT, fields={})
    for key, arr, scale, unit in (("height", height, 1, "m"), ("land", land, 1000, "fraction 0-1")):
        info = write_i16(out / f"{key}.i16.gz", arr, scale)
        meta["fields"][key] = dict(file=f"{key}.i16.gz", scale=scale, unit=unit, **info,
                                   min=round(float(arr.min()), 3), max=round(float(arr.max()), 3))
    if native_arrays is not None:
        npz = out / "native.npz"
        same = False
        if npz.exists():  # the .npz bytes are not reproducible: rewrite the file only when its content changed
            old_arrays = native.load(npz)
            same = set(old_arrays) == set(native_arrays) and all(np.array_equal(old_arrays[k], native_arrays[k]) for k in native_arrays)
        if not same:
            native.save(npz, **native_arrays)
        meta["native"] = dict(file="native.npz", cells=int(len(native_arrays["cells"])), total_cells=int(native_arrays["total_cells"]),
                              grid_uuid=str(native_arrays["grid_uuid"]), resampling="nearest cell")
    schema = json.loads((ROOT / "schemas" / "static.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(meta)
    old = out / "static.json"
    if old.exists():  # keep the previous timestamps when nothing changed, so a rerun produces no diff
        prev = json.loads(old.read_text(encoding="utf-8"))
        if (all(prev["fields"][k]["sha256"] == meta["fields"][k]["sha256"] for k in ("height", "land")) and prev["grid"] == grid
                and prev.get("native") == meta.get("native")):
            meta["from_run"], meta["fetched_at"] = prev["from_run"], prev["fetched_at"]
    old.write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    return meta


def check(raw):
    """Read the files back and print the nearest cell for a few points: a quick sanity check for a human."""
    pts = {p["id"]: p for p in load_config("punti")["points"]}
    names = ("milano", "bolzano", "bologna", "roma", "l-aquila", "napoli", "cagliari", "palermo")
    for s in active_sources():
        meta = json.loads((raw / "static" / s["id"] / "static.json").read_text(encoding="utf-8"))
        g = meta["grid"]
        shape = (g["nlat"], g["nlon"])
        h = read_i16(raw / "static" / s["id"] / "height.i16.gz", shape, 1)
        land = read_i16(raw / "static" / s["id"] / "land.i16.gz", shape, 1000)
        row = []
        for n in names:
            p = pts[n]
            j, i = round((p["lat"] - g["lat0"]) / g["step_deg"]), round((p["lon"] - g["lon0"]) / g["step_deg"])
            row.append(f"{n} {h[j, i]:.0f} m (city {p['elevation_m']}, land {land[j, i]:.2f})")
        print(f"{s['id']}: grid {g['nlon']}x{g['nlat']} step {g['step_deg']} from {meta['from_run']}\n   " + "; ".join(row))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--only")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if not a.raw.is_dir():
        sys.exit(f"raw store not found: {a.raw}")
    if a.check:
        return check(a.raw)
    failed = 0
    for s in active_sources():
        if a.only and s["id"] != a.only:
            continue
        try:
            m = build(s, a.raw)
            g = m["grid"]
            print(f"{s['id']}: ok, run {m['from_run']}, grid {g['nlon']}x{g['nlat']}, "
                  f"height {m['fields']['height']['min']:.0f}..{m['fields']['height']['max']:.0f} m, "
                  f"{m['fields']['height']['bytes'] + m['fields']['land']['bytes']} bytes")
        except Exception as e:  # noqa: BLE001  - one source failing must not stop the others
            failed += 1
            print(f"{s['id']}: FAILED: {e}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
