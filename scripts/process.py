"""Build the editions that can be built from the raw store and are not in data/ yet.

An edition = the same run (00 or 12 UTC) of every active model. It is "complete" when all active models have that
run; "partial" when at least `min_models` have it and `partial_after_h` hours have passed since the run time
(config/pipeline.json, "edition"). An edition is written once and never rebuilt: a model that arrives later is in
the next edition. For each edition:
  data/points/<edition>.json    every point: value of each model (corrected), mean, spread, agreement class (H, M, L, - per day)
  data/stats/<edition>.json     Italy and the five areas, from the points: the only input of the comment
  data/editions/<edition>.json  manifest: runs used, days, fingerprints; written last
  editions/<edition>/grids.i16.gz in the R2 bucket: mean and spread on the common 0.25° grid

Usage: python scripts/process.py --raw <path to wl-raw> [--out data] [--now ISO] [--grids-out <dir> | --no-grids]
A run whose files no longer match their fingerprints counts as missing: the edition comes out partial, under the same
rules, instead of never (decision 2026-12-24).
Exit code 1 when an edition that should exist could not be built, or when a damaged run was found.
"""
import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from jsonschema import Draft202012Validator, FormatChecker

import store
from aggregate import DIRECTIONS, VARIABLES
from common import ROOT, active_sources, load_config, read_i16, write_i16
from stats import (area_stats, combine, combine_direction, common_grid, grid_agreement, point_stats, to_common,
                   to_common_direction)

SCHEMA_VERSION = 1
SCALE = 10
LAYERS = ("mean", "spread", "acc")  # acc: agreement class of the cell as a score (high 1, medium 0.5, low 0)
LAYOUT = ("little-endian int16, gzip, value = stored / scale, -32768 = missing; "
          "shape [day][variable][layer][lat south to north][lon west to east]")


class DamagedRun(ValueError):
    """The files of one archived run do not match run.json."""

    def __init__(self, source, message):
        super().__init__(message)
        self.source = source


def schema(name):
    return Draft202012Validator(json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")),
                                format_checker=FormatChecker())


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def archived_runs(raw, source_ids):
    """{run: {source: (folder, run.json)}} for the complete runs of the given sources."""
    out = {}
    for sid in source_ids:
        for f in sorted((raw / "forecasts" / sid).glob("*/run.json")):
            meta = json.loads(f.read_text(encoding="utf-8"))
            if meta.get("complete"):
                out.setdefault(f.parent.name, {})[sid] = (f.parent, meta)
    return out


def plan(runs, source_ids, existing, rule, now):
    """Which editions to build now. Returns ([(run, status)], [waiting notes])."""
    todo, waiting = [], []
    for run in sorted(runs):
        if run in existing:
            continue
        have = [s for s in source_ids if s in runs[run]]
        age_h = (now - datetime.strptime(run, "%Y%m%d_%H").replace(tzinfo=timezone.utc)).total_seconds() / 3600
        if len(have) == len(source_ids):
            todo.append((run, "complete"))
        elif len(have) >= rule["min_models"] and age_h >= rule["partial_after_h"]:
            todo.append((run, "partial"))
        elif age_h < 48:
            waiting.append(f"{run}: {len(have)} of {len(source_ids)} models, {age_h:.1f} h after the run")
    return todo, waiting


def load_points(folder, meta):
    blob = (folder / "points.json").read_bytes()
    if sha(blob) != meta["files"]["points.json"]["sha256"]:
        raise DamagedRun(folder.parent.name, f"{folder.parent.name} {folder.name}: points.json differs from the fingerprint in run.json")
    return json.loads(blob)


def edition_grids(run, members, days, variables, pipeline, accordo, tmp, grids_out):
    """Mean and spread of the models on the common grid. Returns the 'grids' block of the manifest."""
    target = common_grid(pipeline["bbox"], pipeline["common_grid_step_deg"])
    per_model = []
    for sid, (folder, meta) in members.items():
        g = meta["grid"]
        local = folder / store.GRIDS
        if not local.exists():
            local = tmp / f"{sid}.i16.gz"
            try:
                store.download(local, sid, run, meta["files"][store.GRIDS]["sha256"])
            except store.DamagedError as e:  # any other storage error is temporary: the next run tries again
                raise DamagedRun(sid, str(e)) from e
        elif sha(local.read_bytes()) != meta["files"][store.GRIDS]["sha256"]:
            raise DamagedRun(sid, f"{sid} {run}: grid file differs from the fingerprint in run.json")
        a = read_i16(local, (len(meta["days"]), len(meta["variables"]), g["nlat"], g["nlon"]), meta["scale"])
        a = a[[meta["days"].index(d) for d in days]][:, [meta["variables"].index(v) for v in variables]]
        c = to_common(g, a, target)
        for k, v in enumerate(variables):  # directions go through their components
            if v in DIRECTIONS:
                c[:, k] = to_common_direction(g, a[:, k], target)
        per_model.append(c)
    mean, spread = combine(per_model)
    for k, v in enumerate(variables):
        if v in DIRECTIONS:
            mean[:, k], spread[:, k] = combine_direction([m[:, k] for m in per_model])
    models = np.stack(per_model)  # [model][day][variable][lat][lon]
    acc = np.stack([grid_agreement(v, models[:, :, k], accordo) for k, v in enumerate(variables)], axis=1)
    stack = np.stack([mean, spread, acc], axis=2)  # [day][variable][layer][lat][lon]
    path = tmp / store.GRIDS
    info = write_i16(path, stack, SCALE)
    key = f"editions/{run}/{store.GRIDS}"
    if grids_out:
        dest = grids_out / "editions" / run
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, dest / store.GRIDS)
        where = "local"
    else:
        # the edition is not in data/ yet, so a leftover object from a failed job may be replaced
        store.upload(path, None, None, replace_orphan=True, key=key)
        where = "r2"
    return dict(store=where, key=key, grid=target, layers=list(LAYERS), variables=list(variables), layout=LAYOUT, scale=SCALE,
                method="same step: model nodes; finer step: area mean of the model nodes in each common cell", **info)


def build(run, status, runs, source_ids, cfg, out, now, grids_out, no_grids):
    pipeline, accordo, punti, aree = cfg["pipeline"], cfg["accordo"], cfg["punti"]["points"], cfg["aree"]["areas"]
    members = {s: runs[run][s] for s in source_ids if s in runs[run]}
    docs = {s: load_points(*members[s]) for s in members}
    versions = {d["point_method_version"] for d in docs.values()}
    if versions != {pipeline["point_method"]["version"]}:
        raise ValueError(f"point method versions {sorted(versions)} differ from the configured one")
    first = next(iter(docs.values()))
    days = [d for d in first["days"] if all(d in x["days"] for x in docs.values())]
    if not days:
        raise ValueError("the runs share no full UTC day")
    # variables of the edition: those present in every run (a run fetched before a variable was added does not have it)
    variables = [v for v in VARIABLES if all(v in m["variables"] for _, m in members.values())]
    wide_m = pipeline["point_method"]["wide_correction_m"]

    table, missing_points = {}, []
    for p in punti:
        pid = p["id"]
        if any(pid not in docs[s]["points"] for s in docs):
            missing_points.append(pid)
            continue
        by_model = {s: {v: [docs[s]["points"][pid]["corrected"][v][docs[s]["days"].index(d)] for d in days] for v in variables}
                    for s in docs}
        row = point_stats(by_model, len(days), accordo, variables)
        row["wide"] = [s for s in docs if abs(docs[s]["points"][pid]["cell_corrected"]["height_m"] - p["elevation_m"]) > wide_m]
        table[pid] = row
    if not table:
        raise ValueError("no point is present in every run")

    common = dict(schema_version=SCHEMA_VERSION, edition=run, status=status, models=list(members),
                  missing_models=[s for s in source_ids if s not in members], days=days, value_kind="corrected",
                  point_method_version=pipeline["point_method"]["version"], agreement_version=accordo["version"])
    code = {"high": "H", "medium": "M", "low": "L", None: "-"}  # one letter per day keeps the table small
    points_doc = dict(common, points={pid: dict({v: dict(row[v], acc="".join(code[c] for c in row[v]["acc"])) for v in variables},
                                                wide=row["wide"]) for pid, row in table.items()})
    groups = [("italia", "Italia", list(table))] + [(a["id"], a["name"], [p["id"] for p in punti if p["area"] == a["id"] and p["id"] in table])
                                                    for a in aree]
    stats_doc = dict(common, label=accordo["label"], areas={
        gid: dict(name=name, points=len(ids),
                  days=[dict(day=d, **area_stats({i: table[i] for i in ids}, k, accordo, variables)) for k, d in enumerate(days)])
        for gid, name, ids in groups})
    schema("edition-points").validate(points_doc)
    schema("stats").validate(stats_doc)

    with tempfile.TemporaryDirectory() as t:
        grids = None if no_grids else edition_grids(run, members, days, variables, pipeline, accordo, Path(t), grids_out)
    files = {}
    for kind, doc in (("points", points_doc), ("stats", stats_doc)):
        body = (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode()  # one line: these files are never edited
        (out / kind).mkdir(parents=True, exist_ok=True)
        (out / kind / f"{run}.json").write_bytes(body)
        files[kind] = dict(path=f"data/{kind}/{run}.json", bytes=len(body), sha256=sha(body))
    manifest = dict(common, created_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    runs={s: dict(run=run, fetched_at=m["fetched_at"], points_sha256=m["files"]["points.json"]["sha256"],
                                  grids_sha256=m["files"][store.GRIDS]["sha256"], grid_step_deg=m["grid"]["step_deg"])
                          for s, (_, m) in members.items()},
                    points=len(table), missing_points=missing_points, grids=grids, files=files)
    schema("edition").validate(manifest)
    (out / "editions").mkdir(parents=True, exist_ok=True)
    (out / "editions" / f"{run}.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "data")
    ap.add_argument("--now", help="ISO time used instead of the clock (tests)")
    ap.add_argument("--grids-out", type=Path, help="write the edition grids in this folder instead of the R2 bucket (tests)")
    ap.add_argument("--no-grids", action="store_true")
    ap.add_argument("--max-editions", type=int, default=40)
    a = ap.parse_args()
    if not a.raw.is_dir():
        sys.exit(f"raw store not found: {a.raw}")
    now = datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else datetime.now(timezone.utc)
    cfg = {k: load_config(k) for k in ("pipeline", "accordo", "punti", "aree")}
    source_ids = [s["id"] for s in active_sources()]
    runs = archived_runs(a.raw, source_ids)
    existing = {f.stem for f in (a.out / "editions").glob("*.json")}
    todo, waiting = plan(runs, source_ids, existing, cfg["pipeline"]["edition"], now)
    for w in waiting:
        print(f"waiting {w}")
    if todo and not (a.no_grids or a.grids_out):
        try:
            store.client()
        except store.StoreError as e:
            sys.exit(f"ERROR: {e}")
    failed = 0
    queue = todo[:a.max_editions]
    while queue:
        run, status = queue.pop(0)
        try:
            m = build(run, status, runs, source_ids, cfg, a.out, now, a.grids_out, a.no_grids)
            print(f"edition {run}: {status}, {len(m['models'])} models, {len(m['days'])} days, {m['points']} points"
                  + (f", missing {', '.join(m['missing_models'])}" if m["missing_models"] else ""))
        except DamagedRun as e:
            failed += 1
            print(f"edition {run}: {e}: this run counts as missing")
            del runs[run][e.source]
            again, waiting = plan({run: runs[run]}, source_ids, existing, cfg["pipeline"]["edition"], now)
            queue = again + queue
            for w in waiting:
                print(f"waiting {w}")
        except Exception as e:  # noqa: BLE001 - one edition failing does not stop the others
            failed += 1
            for kind in ("points", "stats", "editions"):  # an edition exists whole or not at all
                (a.out / kind / f"{run}.json").unlink(missing_ok=True)
            print(f"edition {run}: FAILED ({str(e)[:300]})")
    if not todo:
        print("no new edition")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
