"""Validate the repository. Layer 1: JSON Schema for every config file. Layer 2: rules JSON Schema cannot express.
Layer 3: the editions in data/ (schemas, fingerprints, consistency between manifest, statistics and point table).
Usage: python scripts/validate.py            # whole repo
Exit code 1 on any error. Warnings do not fail the run.
"""
import hashlib
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = {"sources": "config/sources.json", "punti": "config/punti.json", "aree": "config/aree.json", "pipeline": "config/pipeline.json",
           "accordo": "config/accordo.json", "soglie": "config/soglie.json", "lessico": "config/lessico.json",
           "stazioni": "config/stazioni.json"}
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
    for extra in ("run", "points-file", "static", "state", "edition", "stats", "edition-points", "comment", "city-comment", "verification", "observations", "observations-pw", "observations-map", "verification-map", "observed-rain"):  # contracts: check the schemas themselves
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
    # stations live in config/stazioni.json since 13 Dec 2026 (two per capital); the "station" field of punti.json stays empty
    st = d["stazioni"]["points"]
    no_station = sum(1 for p in pts if not st.get(p["id"]))
    if no_station:
        warnings.append(f"{no_station} of {len(pts)} points have no paired station in config/stazioni.json (verification, phase 2)")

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
    if d["pipeline"]["edition"]["min_models"] > len(active):
        errors.append("edition.min_models is larger than the number of active sources")
    acc = d["accordo"]
    for var, t in acc["spread"].items():
        if not 0 < t["high"] < t["medium"]:
            errors.append(f"accordo: thresholds of {var} must be 0 < high < medium")
    if acc["prec"]["class_bounds_mm"] != sorted(set(acc["prec"]["class_bounds_mm"])):
        errors.append("accordo: prec class bounds must be increasing")
    if len(acc["prec"]["class_names"]) != len(acc["prec"]["class_bounds_mm"]) + 1:
        errors.append("accordo: prec needs one class name more than its bounds")
    if not 0 < acc["area_index"]["medium"] < acc["area_index"]["high"] <= 1:
        errors.append("accordo: area_index must be 0 < medium < high <= 1")
    if set(d["stazioni"]["points"]) != {p["id"] for p in d["punti"]["points"]}:
        errors.append("stazioni: the capitals must be exactly those of punti.json")
    for pid, e in d["stazioni"]["points"].items():
        for slot, st in e.items():
            if st["net"] not in d["stazioni"]["networks"]:
                errors.append(f"stazioni: {pid}/{slot}: network {st['net']} not listed with its licence")
    if set(acc["spread"]) | {"prec"} != {k for k, v in d["pipeline"]["variables"].items() if v.get("compared", True)}:
        errors.append("accordo: thresholds must cover exactly the compared variables")


def layer3(d):
    """Editions: a manifest with its two files, fingerprints matching, same header everywhere, no stray file."""
    data = ROOT / "data"
    validators = {k: Draft202012Validator(load(f"schemas/{k}.schema.json"), format_checker=FormatChecker())
                  for k in ("edition", "stats", "edition-points")}
    editions = sorted(f.stem for f in (data / "editions").glob("*.json")) if (data / "editions").is_dir() else []
    for kind in ("stats", "points"):
        for f in sorted((data / kind).glob("*.json")) if (data / kind).is_dir() else []:
            if f.stem not in editions:
                errors.append(f"data/{kind}/{f.name}: no edition manifest")
    point_ids, area_ids = {p["id"] for p in d["punti"]["points"]}, {a["id"] for a in d["aree"]["areas"]} | {"italia"}
    header = ("edition", "status", "models", "missing_models", "days", "value_kind", "point_method_version", "agreement_version")
    for ed in editions:
        rel = f"data/editions/{ed}.json"
        man = load(rel)
        errs = [f"{rel}: {e.message[:160]}" for e in validators["edition"].iter_errors(man)]
        if errs:
            errors.extend(errs)
            continue
        if man["edition"] != ed:
            errors.append(f"{rel}: edition id differs from the file name")
        if any(r["run"] != ed for r in man["runs"].values()) or sorted(man["runs"]) != sorted(man["models"]):
            errors.append(f"{rel}: runs do not match the edition and its models")
        for kind, name in (("stats", "stats"), ("points", "edition-points")):
            info = man["files"][kind]
            path = ROOT / info["path"]
            if info["path"] != f"data/{kind}/{ed}.json" or not path.exists():
                errors.append(f"{rel}: file {info['path']} is missing or misplaced")
                continue
            blob = path.read_bytes()
            if hashlib.sha256(blob).hexdigest() != info["sha256"] or len(blob) != info["bytes"]:
                errors.append(f"{info['path']}: size or fingerprint differs from the manifest")
                continue
            doc = json.loads(blob)
            errs = [f"{info['path']}: {e.message[:160]}" for e in validators[name].iter_errors(doc)]
            errors.extend(errs[:5])
            if errs:
                continue
            if any(doc[k] != man[k] for k in header):
                errors.append(f"{info['path']}: header differs from the manifest")
            if kind == "points":
                if not set(doc["points"]) <= point_ids or len(doc["points"]) != man["points"]:
                    errors.append(f"{info['path']}: points differ from config/punti.json or from the manifest")
                n = len(man["days"])
                for pid, p in doc["points"].items():
                    for var in d["pipeline"]["variables"]:
                        if var not in p:  # the schema requires the base variables; later ones are missing in older editions
                            continue
                        v = p[var]
                        if set(v["m"]) != set(man["models"]) or any(len(x) != n for x in [v["mean"], v["spread"], v["acc"], *v["m"].values()]):
                            errors.append(f"{info['path']}: point {pid} {var}: models or number of days differ from the manifest")
                            break
            else:
                if set(doc["areas"]) != area_ids:
                    errors.append(f"{info['path']}: areas differ from config/aree.json")
                if any([x["day"] for x in a["days"]] != man["days"] for a in doc["areas"].values()):
                    errors.append(f"{info['path']}: days differ from the manifest")
    comment_v = Draft202012Validator(load("schemas/comment.schema.json"), format_checker=FormatChecker())
    for f in sorted((data / "comments").glob("*.json")) if (data / "comments").is_dir() else []:
        rel = f"data/comments/{f.name}"
        c = load(rel)
        errors.extend(f"{rel}: {'/'.join(str(p) for p in e.absolute_path)}: {e.message[:160]}" for e in comment_v.iter_errors(c))
        if f.stem not in editions or c.get("edition") != f.stem:
            errors.append(f"{rel}: no edition with this id")
    ver_v = Draft202012Validator(load("schemas/verification.schema.json"), format_checker=FormatChecker())
    for f in sorted(x for d in ("verification", "verification_pw") if (data / d).is_dir() for x in (data / d).glob("*.json")):
        rel = f"data/{f.parent.name}/{f.name}"
        c = load(rel)
        errs = [f"{rel}: {'/'.join(str(p) for p in e.absolute_path)}: {e.message[:160]}" for e in ver_v.iter_errors(c)]
        errors.extend(errs[:20])
        if not errs and (c["day"] != f.stem or not set(c["editions"]) <= set(editions)):
            errors.append(f"{rel}: day different from the file name, or an edition that does not exist")
    # rain map (since 17 Dec 2026): scores against the map and the public copy of the map; the points are ours
    for folder, name in (("verification_map", "verification-map"), ("observed_rain", "observed-rain")):
        map_v = Draft202012Validator(load(f"schemas/{name}.schema.json"), format_checker=FormatChecker())
        for f in sorted((data / folder).glob("*.json")) if (data / folder).is_dir() else []:
            rel = f"data/{folder}/{f.name}"
            c = load(rel)
            errs = [f"{rel}: {'/'.join(str(p) for p in e.absolute_path)}: {e.message[:160]}" for e in map_v.iter_errors(c)]
            errors.extend(errs[:20])
            if errs:
                continue
            if c["day"] != f.stem:
                errors.append(f"{rel}: day different from the file name")
            elif folder == "verification_map" and not set(c["editions"]) <= set(editions):
                errors.append(f"{rel}: an edition that does not exist")
            elif folder == "observed_rain" and (set(c["points"]) != {p["id"] for p in d["punti"]["points"]}
                                                or len(c["common"]["values"]) != c["common"]["nlat"] * c["common"]["nlon"]):
                errors.append(f"{rel}: points different from config/punti.json, or a grid of the wrong size")
    city_v = Draft202012Validator(load("schemas/city-comment.schema.json"), format_checker=FormatChecker())
    for f in sorted((data / "city_comments").glob("*.json")) if (data / "city_comments").is_dir() else []:
        rel = f"data/city_comments/{f.name}"
        c = load(rel)
        errs = [f"{rel}: {'/'.join(str(p) for p in e.absolute_path)}: {e.message[:160]}" for e in city_v.iter_errors(c)]
        errors.extend(errs[:20])
        if f.stem not in editions or c.get("edition") != f.stem:
            errors.append(f"{rel}: no edition with this id")
        elif not errs and any(len(days) != len(c["days"]) for days in c["cities"].values()):
            errors.append(f"{rel}: a capital without one entry per day")
    return len(editions)


def main():
    data = layer1()
    n = 0
    if not errors:
        layer2(data)
        n = layer3(data)
    for w in warnings:
        print(f"warning: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    print(f"{len(errors)} error(s), {len(warnings)} warning(s), {n} edition(s) checked")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
