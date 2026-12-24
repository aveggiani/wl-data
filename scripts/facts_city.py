"""Facts for the automatic comment of each capital (one short text per capital and day). Deterministic, like facts.py.

Input: data/points/<edition>.json (corrected values, the ones the city pages show). The model never sees it: for each
macro-area it receives <out>/facts-<area>.json and writes <out>/comment-<area>.json, one area per run, so that a run
that fails loses one area and the token use of each run can be read (scripts/usage.py).

One fact per capital and day, id "D<k>.<point id>": mean of the models for minima, maxima, rain, wind; the value of
each model; the words for the rain (facts.rain_text: which models give at least 1 mm, when not all) and the sky class; the
agreement class of maxima, rain, wind and cloud cover (the fixed formulas are in the prompt); the least agreed one.
Minima carry no agreement formula (see facts.py), but "tutte_concordi" (every variable is high) counts them too.
A capital and day where any model passes a threshold of config/soglie.json is marked "intense": the model writes
nothing and check_city.py marks it as a fixed text (the site never rewords an alert). Thresholds as for the areas,
applied to the capital itself (decided on 15 Dec 2026).

Usage: python scripts/facts_city.py [--edition AAAAMMGG_HH] [--out _work/city] [--force]
Default edition: the newest one without data/city_comments/<edition>.json (with --force: the newest one anyway).
"""
import argparse
import json
from pathlib import Path

from facts import MODEL_NAMES, WIND_NOTABLE, day_label, label, load, r0, rain_text, sky_label

ROOT = Path(__file__).resolve().parents[1]
COMPARED = ("tmax", "prec", "wind", "cloud")
VAR_IT = {"tmax": "temperatura massima", "prec": "pioggia", "wind": "vento", "cloud": "nuvolosità"}
UNIT = {"tmax": "°C", "prec": "mm", "wind": "km/h", "cloud": "punti"}
CLASS = {"H": "high", "M": "medium", "L": "low"}
RANK = {"L": 0, "M": 1, "H": 2}
FROST_GAP = 3  # °C between models, on both sides of zero: frost or not is the most useful thing to say that day
VERY_FAR_MIN = 5  # °C between models on the minima: always worth quoting
FAR_MIN = 3  # °C between models on minima or maxima: from here the values of the models are worth quoting


def per_model(e, var, k):
    return {MODEL_NAMES.get(m, m): r0(v[k]) for m, v in e[var]["m"].items() if v[k] is not None}


def fact(pid, e, k, lex, soglie):
    """Compact on purpose (short keys, no repeated formulas, no day label): the model reads every fact at each run.
    The name of the capital and the date are left out, so a text that names them fails the check."""
    f = {"id": f"D{k}.{pid}"}
    th = soglie["thresholds"]
    over = [f"{th[v]['label']} ({MODEL_NAMES.get(m, m)})" for v in ("prec", "wind") if v in e
            for m, vals in e[v]["m"].items() if vals[k] is not None and vals[k] >= th[v]["value"]]
    if over:
        return {**f, "intense": True, "intense_reasons": sorted(over)}
    for v in ("tmin", "tmax"):
        pm = per_model(e, v, k)
        f[v] = r0(e[v]["mean"][k])
        f[f"{v}_per_modello"] = pm
        raw = [x[k] for x in e[v]["m"].values() if x[k] is not None]
        f[f"{v}_modelli_distanti"] = max(raw) - min(raw) >= FAR_MIN  # before rounding: 6, 7 and 9 may be 6.4 and 8.6
    lows = [x[k] for x in e["tmin"]["m"].values() if x[k] is not None]
    f["minime_da_citare"] = max(lows) - min(lows) >= (FROST_GAP if min(lows) < 0 < max(lows) else VERY_FAR_MIN)
    rain = {MODEL_NAMES.get(m, m): v[k] for m, v in e["prec"]["m"].items() if v[k] is not None}
    f["pioggia"] = rain_text(lex, e["prec"]["mean"][k], rain, {m: float(v >= 1) for m, v in rain.items()})
    if " secondo " in f["pioggia"] and e["prec"]["acc"][k] == "H":
        # the models differ by a millimetre at most, around the 1 mm limit: naming them would contradict the agreement
        f["pioggia"] = "quasi asciutto" if e["prec"]["mean"][k] < 1 else label(lex["rain"], e["prec"]["mean"][k])
    f["pioggia_mm"] = r0(e["prec"]["mean"][k])
    if any(v >= 1 for v in rain.values()):
        f["pioggia_per_modello_mm"] = per_model(e, "prec", k)
    f["vento_kmh"] = r0(e["wind"]["mean"][k])
    f["vento_da_citare"] = e["wind"]["mean"][k] >= WIND_NOTABLE
    if "cloud" in e:
        f["cielo"] = sky_label(lex, e["cloud"]["mean"][k], e["prec"]["mean"][k])
    acc = {v: e[v]["acc"][k] for v in COMPARED if v in e and e[v]["acc"][k] in CLASS}
    f["accordo"] = {VAR_IT[v]: CLASS[c] for v, c in acc.items()}
    f["tutte_concordi"] = bool(acc) and set(acc.values()) == {"H"} and e["tmin"]["acc"][k] == "H"
    if acc:
        worst = min(acc, key=lambda v: (RANK[acc[v]], COMPARED.index(v)))
        f["meno_concorde"] = {"variabile": VAR_IT[worst], "classe": CLASS[acc[worst]],
                              "scarto": r0(e[worst]["spread"][k]), "unita": UNIT[worst]}
    return f


def build(edition):
    points = load(f"data/points/{edition}.json")
    punti = load("config/punti.json")["points"]
    lex, soglie = load("config/lessico.json"), load("config/soglie.json")
    days = [{"day": d, "label": day_label(d)} for d in points["days"]]
    areas = {}
    for a in load("config/aree.json")["areas"]:
        cities = []
        for p in sorted((p for p in punti if p["area"] == a["id"] and p["id"] in points["points"]), key=lambda p: p["id"]):
            e = points["points"][p["id"]]
            cities.append({"id": p["id"], "name": p["name"],
                           "days": [fact(p["id"], e, k, lex, soglie) for k in range(len(days))]})
        areas[a["id"]] = {"area": a["id"], "name": a["name"], "cities": cities}
    return {"edition": edition, "status": points["status"], "models": [MODEL_NAMES.get(m, m) for m in points["models"]],
            "lexicon_version": lex["version"], "thresholds_version": soglie["version"], "days": days, "areas": areas}


def newest(force):
    eds = sorted(p.stem for p in (ROOT / "data/editions").glob("*.json"))
    if not eds:
        return None
    done = (ROOT / "data/city_comments" / f"{eds[-1]}.json").exists()
    return eds[-1] if force or not done else None  # only the newest edition: older ones are no longer on the site


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edition")
    ap.add_argument("--out", default="_work/city")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    ed = a.edition or newest(a.force)
    if not ed:
        print("edition=")
        return
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    f = build(ed)
    (out / "facts.json").write_text(json.dumps(f, ensure_ascii=False, indent=1), encoding="utf-8")
    prompt = (ROOT / "prompts/comment-city.md").read_text(encoding="utf-8")
    for aid, area in f["areas"].items():
        one = {k: f[k] for k in ("edition", "models", "days")} | {"area": aid, "area_name": area["name"], "cities": area["cities"]}
        # compact: the model reads it whole, and every space is paid at each run
        (out / f"facts-{aid}.json").write_text(json.dumps(one, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        (out / f"task-{aid}.md").write_text(prompt.replace("{{OUT}}", str(out)).replace("{{AREA}}", aid), encoding="utf-8")
    print(f"edition={ed}")


if __name__ == "__main__":
    main()
