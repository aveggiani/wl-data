"""Read the raw store back and check it: schemas, file fingerprints, grid shape, and that every raw point value
equals the grid value at its cell. Run after a fetch, before pushing the archive.
Usage: python scripts/verify_raw.py --raw <path to wl-raw> [--source <id>] [--run YYYYMMDD_HH] [--fetched-after ISO]
                                   [--set-aside DIR]
With --set-aside a run that fails is moved out of the raw store into DIR/<source>/<run>, so that the runs of the
other sources can still be archived (decision 2026-12-10). The exit code stays 1: the owner is still alerted.
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
from jsonschema import Draft202012Validator, FormatChecker

from aggregate import DIRECTIONS
from common import ROOT, read_i16

# Allowed distance between a point (native cell) and the range of the resampled grid around it, per variable.
# The check only catches gross errors (misplaced cells, wrong units). Cloud cover in % and rain change a lot over
# a few kilometres, so 2 units, right for degrees and km/h, gave false alarms there (decision 2026-12-10).
RESAMPLED_TOLERANCE = {"cloud": 20.0}
# Wind changes a lot at the coast (land cell against sea cells): a fixed 2 km/h gave a false alarm at Tortoli
# (decision 2026-12-11). A unit error (m/s against km/h) is still caught.
RESAMPLED_TOLERANCE_REL = {"prec": 0.5, "wind": 0.15}  # plus this share of the largest grid value around the point


# Values no forecast over this box can have, in the units of the archive (decision 2026-12-24). They catch a source that
# changes unit or meaning: until then such a run was coherent with itself and passed. Wide on purpose: a real extreme must
# never be refused. Not caught: an error that stays inside them (rain in metres, wind in m/s).
LIMITS = {"tmin": (-50.0, 50.0), "tmax": (-50.0, 55.0), "prec": (-0.1, 900.0), "wind": (0.0, 250.0), "cloud": (-0.1, 100.1), "wdir": (0.0, 360.0)}
CLOUD_MAX_AT_LEAST = 5.0  # %: five days without a cloud on any capital do not happen, a fraction 0-1 read as % does


def impossible(values, where):
    """Errors for {variable: array of values, days along the last axis}."""
    out = []
    for var, (lo, hi) in LIMITS.items():
        if var not in values:
            continue
        a = values[var]
        if np.isfinite(a).any() and (np.nanmin(a) < lo or np.nanmax(a) > hi):
            out.append(f"{where}: {var} from {np.nanmin(a):.1f} to {np.nanmax(a):.1f}, outside {lo:g}..{hi:g}")
    if "tmin" in values and "tmax" in values and (n := int((values["tmin"] > values["tmax"] + 0.05).sum())):
        out.append(f"{where}: minimum above maximum in {n} values")
    if "cloud" in values and np.isfinite(values["cloud"]).any() and np.nanmax(values["cloud"]) < CLOUD_MAX_AT_LEAST:
        out.append(f"{where}: cloud never above {np.nanmax(values['cloud']):.1f}%")
    return out


def points_table(pts, kind):
    """{variable: [point][day]} of points.json."""
    rows = [p[kind] for p in pts["points"].values()]
    return {v: np.array([[np.nan if x is None else x for x in r[v]] for r in rows], dtype=float) for v in (rows[0] if rows else {})}


def resampled_tolerance(var, window_max):
    return RESAMPLED_TOLERANCE.get(var, 2.0) + RESAMPLED_TOLERANCE_REL.get(var, 0.0) * max(float(window_max), 0.0)


def schema(name):
    return Draft202012Validator(json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")),
                                format_checker=FormatChecker())


def verify(run_dir):
    errors = []
    meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    pts = json.loads((run_dir / "points.json").read_text(encoding="utf-8"))
    errors += [f"run.json: {e.message[:120]}" for e in schema("run").iter_errors(meta)]
    errors += [f"points.json: {e.message[:120]}" for e in schema("points-file").iter_errors(pts)]
    if (meta["source"], meta["run"]) != (run_dir.parent.name, run_dir.name):
        errors.append("run.json does not match its folder")
    if not errors:  # the schema guarantees the shape read here
        for kind in ("raw", "corrected"):
            errors += impossible(points_table(pts, kind), f"points ({kind})")
    if not (run_dir / "grids.i16.gz").exists():  # kept in the R2 bucket: fetch it with `store.py pull` for the full check
        if meta.get("grids_store") != "r2":
            return ["grids.i16.gz is missing and the run is not marked as stored in R2"], 0
        blob = (run_dir / "points.json").read_bytes()
        if hashlib.sha256(blob).hexdigest() != meta["files"]["points.json"]["sha256"]:
            errors.append("points.json: fingerprint differs from run.json")
        return errors, -1
    for name, info in meta["files"].items():
        blob = (run_dir / name).read_bytes()
        if hashlib.sha256(blob).hexdigest() != info["sha256"] or len(blob) != info["bytes"]:
            errors.append(f"{name}: size or fingerprint differs from run.json")
    if errors:
        return errors, 0
    g, nd, nv = meta["grid"], len(meta["days"]), len(meta["variables"])
    try:
        grids = read_i16(run_dir / "grids.i16.gz", (nd, nv, g["nlat"], g["nlon"]), meta["scale"])
    except ValueError as e:
        return [f"grids: {e}"], 0
    errors += impossible({v: np.moveaxis(grids[:, k], 0, -1) for k, v in enumerate(meta["variables"])}, "grid")
    if meta["complete"] and np.isnan(grids).any():
        errors.append("run marked complete but the grids contain missing values")
    if pts["days"] != meta["days"] or len(pts["points"]) != meta["points"]:
        errors.append("points.json and run.json disagree on days or number of points")
    checks = 0
    resampled = "resampled_from" in meta
    for pid, p in pts["points"].items():
        c = p["cell_raw"]
        j, i = round((c["lat"] - g["lat0"]) / g["step_deg"]), round((c["lon"] - g["lon0"]) / g["step_deg"])
        for vi, var in enumerate(meta["variables"]):
            for di in range(nd):
                checks += 1
                b = p["raw"][var][di]
                if resampled and var in DIRECTIONS:
                    continue  # an angle has no "range around the cell" (350 and 10 are neighbours): only regular grids are checked
                if resampled:
                    # points come from the native cells, the grid is a resampling of them: the two cannot match exactly.
                    # Sanity check only: the point value must be close to the range of the grid around its cell.
                    w = grids[di, vi, max(j - 2, 0):j + 3, max(i - 2, 0):i + 3]
                    if b is None or np.isnan(w).all():
                        errors.append(f"point {pid} {var} day {di}: {b} in points.json, no grid values around it")
                        continue
                    t = resampled_tolerance(var, np.nanmax(w))
                    if not (np.nanmin(w) - t <= b <= np.nanmax(w) + t):
                        errors.append(f"point {pid} {var} day {di}: {b} in points.json, grid around it {np.nanmin(w):.1f}..{np.nanmax(w):.1f}")
                    continue
                a = grids[di, vi, j, i]
                if (b is None) != bool(np.isnan(a)) or (b is not None and abs(a - b) > 0.051):
                    errors.append(f"point {pid} {var} day {di}: {b} in points.json, {a} in the grid")
    return errors[:20], checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--source")
    ap.add_argument("--run")
    ap.add_argument("--fetched-after", help="ISO time: check only the runs archived after it (used by the workflow)")
    ap.add_argument("--set-aside", type=Path, help="move the runs that fail here, out of the raw store")
    a = ap.parse_args()
    runs = sorted(p.parent for p in (a.raw / "forecasts").glob("*/*/run.json"))
    if a.fetched_after:
        runs = [r for r in runs if json.loads((r / "run.json").read_text(encoding="utf-8"))["fetched_at"] >= a.fetched_after]
    runs = [r for r in runs if (not a.source or r.parent.name == a.source) and (not a.run or r.name == a.run)]
    leftovers = sorted((a.raw / "forecasts").glob("*/*.tmp"))
    bad = len(leftovers)
    for t in leftovers:
        print(f"ERROR: unfinished folder {t.relative_to(a.raw)}")
    for r in runs:
        errors, checks = verify(r)
        bad += bool(errors)
        note = "grids in R2, not checked" if checks < 0 else f"{checks} point checks"
        print(f"{r.parent.name} {r.name}: {'ERROR' if errors else 'ok'}, {note}")
        for e in errors:
            print(f"   {e}")
        if errors and a.set_aside:
            dest = a.set_aside / r.parent.name / r.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(r), str(dest))
            print(f"   set aside: not archived; fetched again at the next run while the source still offers it")
    print(f"{len(runs)} run(s), {bad} with errors")
    sys.exit(1 if bad or (not runs and not a.fetched_after) else 0)


if __name__ == "__main__":
    main()
