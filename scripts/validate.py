"""Validate the repository. Layer 1: JSON Schema for every config file. Layer 2: rules JSON Schema cannot express.
Usage: python scripts/validate.py            # whole repo
Exit code 1 on any error. Warnings do not fail the run.
"""
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = {"sources": "config/sources.json", "punti": "config/punti.json", "aree": "config/aree.json", "pipeline": "config/pipeline.json"}
errors, warnings = [], []


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def layer1():
    data = {}
    for name, rel in CONFIGS.items():
        schema = load(f"schemas/{name}.schema.json")
        Draft202012Validator.check_schema(schema)
        data[name] = load(rel)
        for e in Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(data[name]):
            errors.append(f"{rel}: {'/'.join(str(p) for p in e.absolute_path)}: {e.message[:160]}")
    for extra in ("run", "points-file", "static", "state"):  # contracts for wl-raw: check the schemas themselves
        Draft202012Validator.check_schema(load(f"schemas/{extra}.schema.json"))
    return data


def dup(items, what):
    seen = set()
    for i in items:
        if i in seen:
            errors.append(f"duplicate {what}: {i}")
        seen.add(i)


def layer2(d):
    areas = d["aree"]["areas"]
    dup([a["id"] for a in areas], "area id")
    regions = [r for a in areas for r in a["regions"]]
    dup(regions, "region in areas")
    region_area = {r: a["id"] for a in areas for r in a["regions"]}

    pts, bb = d["punti"]["points"], d["punti"]["bbox"]
    dup([p["id"] for p in pts], "point id")
    if bb != d["pipeline"]["bbox"]:
        errors.append("bbox differs between punti.json and pipeline.json")
    for p in pts:
        if not (bb["lat_min"] <= p["lat"] <= bb["lat_max"] and bb["lon_min"] <= p["lon"] <= bb["lon_max"]):
            errors.append(f"point {p['id']}: outside the bounding box")
        if region_area.get(p["region"]) != p["area"]:
            errors.append(f"point {p['id']}: area '{p['area']}' does not match region '{p['region']}'")
        if p["elevation_source"] != "geonames:elevation":
            warnings.append(f"point {p['id']}: elevation from {p['elevation_source']}, not an official value")
    for a in areas:
        if not any(p["area"] == a["id"] for p in pts):
            errors.append(f"area {a['id']}: no points")
    no_station = sum(1 for p in pts if p["station"] is None)
    if no_station:
        warnings.append(f"{no_station} of {len(pts)} points have no paired station (needed for verification, phase 2)")

    srcs = d["sources"]["sources"]
    dup([s["id"] for s in srcs], "source id")
    needed = sorted({f for v in d["pipeline"]["variables"].values() for f in v["needs"]})
    active = [s for s in srcs if s["status"] == "active"]
    if not active:
        errors.append("no active source")
    for s in active:
        lic = s["license"]
        if not (lic["verified"] and lic["terms_url"] and lic["attribution"]):
            errors.append(f"source {s['id']}: active without verified licence, terms URL and attribution (constraint 4)")
        missing = [f for f in needed if f not in s.get("fields", {})]
        if missing:
            errors.append(f"source {s['id']}: fields {missing} are needed by pipeline variables: every active source must provide every compared variable")
        st = s.get("steps_h")
        if st and (st["to"] - st["from"]) % st["every"]:
            errors.append(f"source {s['id']}: steps_h range is not a multiple of 'every'")
        if st and st["to"] < d["pipeline"]["horizon_days"] * 24 + 12:
            errors.append(f"source {s['id']}: steps end before the horizon of {d['pipeline']['horizon_days']} full UTC days from a 12 UTC run")
        if s.get("access", {}).get("account"):
            warnings.append(f"source {s['id']}: needs an account (a secret to manage)")
        prec = s.get("fields", {}).get("prec", {})
        if prec and "to_mm" not in prec:
            errors.append(f"source {s['id']}: prec needs 'to_mm'")
    if d["pipeline"]["comment_enabled"] and not d["pipeline"]["model"]:
        errors.append("comment_enabled is true but no model is set")


def main():
    data = layer1()
    if not errors:
        layer2(data)
    for w in warnings:
        print(f"warning: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    print(f"{len(errors)} error(s), {len(warnings)} warning(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
