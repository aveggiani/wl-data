"""Facts for the automatic comment of one edition. Everything deterministic is computed here, not by the model.

Input: data/stats/<edition>.json (the only source of the facts) and data/points/<edition>.json, read only to apply the
intense-phenomena thresholds of config/soglie.json (any model, any capital of the area). The model never sees either:
it receives _work/facts.json and writes only from it.

Each fact has an id and the values the text may quote. For every day and area (Italy and the five macro-areas):
  T  temperatures: mean, lowest and highest capital of minima and maxima, model means of the minima
  P  rain: the sentence part to copy (rain_text: class of the lexicon and, when the models differ, which ones give more
     rain; never for Italy, and never a count of models), wettest capital
  W  wind: mean and windiest capital
  C  sky: class of the mean cloud cover (lexicon)
  A  agreement of maxima, rain, wind and cloud cover, with the fixed formula of each class
  U  (per day and area) the least agreed variable among maxima, rain, wind and cloud cover
The area of the sentence "where the models agree least" is chosen here too (least_agreed, field fatto_incertezza of the day).
Minima carry no agreement formula: against stations in town the index does not discriminate on minima (verification
of 13 Dec 2026), so the comment reports the model values instead.
A macro-area and day over a threshold is marked "intense": the model writes nothing for it and check.py puts the fixed
text. Italy is never replaced: its summary may not name a capital of an intense area, and check.py appends a fixed note.

Usage: python scripts/facts.py [--edition AAAAMMGG_HH] [--out _work]   (default: latest edition without a comment)
Writes <out>/facts.json and <out>/task.md (the instructions for the model, from prompts/comment.md).
"""
import argparse
import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAYS_IT = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
MONTHS_IT = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
             "novembre", "dicembre"]
MODEL_NAMES = {"ecmwf-ifs": "ECMWF", "noaa-gfs": "GFS", "dwd-icon-eu": "ICON-EU"}
COMPARED_FOR_U = ("tmax", "prec", "wind", "cloud")
WET_SHARE = 0.2
LOCAL_ONLY = "in prevalenza asciutto"  # some model gives rain at some capital, none at WET_SHARE of them
WIND_NOTABLE = 30  # km/h: below this the wind is not worth a sentence (prompt rule)


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def label(table, value):
    return next(r["label"] for r in table if value < r["max"])


def day_label(d):
    x = date.fromisoformat(d)
    return f"{DAYS_IT[x.weekday()]} {x.day} {MONTHS_IT[x.month - 1]}"


def r0(x):
    """To the unit, halves away from zero, as the site does (10.5 is 11: Python alone would say 10)."""
    return None if x is None else int(abs(x) + 0.5) * (1 if x >= 0 else -1)


def sky_label(lex, cloud, rain):
    """The words for the sky: classes and rule of the icons of the site (sky() in wl-site/src/lib/data.js), so that a text
    and the card next to it never disagree (until 24 Dec 2026 the limits were others: one day in five did)."""
    x = label(lex["sky"], cloud)
    return lex["sky"][1]["label"] if rain is not None and rain >= 1 and x == lex["sky"][0]["label"] else x


def join_names(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " e " + names[-1]


def heavy_somewhere(lex, soglie, wettest, any_model):
    """Is there a capital where the class of the area ("piogge deboli") would hide the rain? Yes when the mean of the models
    reaches the top class there, or one model alone passes the threshold of the fixed text. (Until 27 Dec 2026 nothing looked:
    16 national summaries out of 117 said "piogge deboli" with 30 to 63 mm at a capital, where the summary may not name it.)"""
    return wettest >= lex["rain"][-2]["max"] or any_model >= soglie["thresholds"]["prec"]["value"]


def rain_text(lex, mean, means, wet_share, with_models=True, heavy=False):
    """The words for the rain of an area (or of one capital: shares 0 or 1), always true for every model.
    mean: mean of the models, mm; means: {model name: mm}; wet_share: {model name: share of capitals with >= 1 mm}.
    "asciutto" only when no model gives rain at any capital. "solo secondo X" only when every other model gives none;
    otherwise the models that reach WET_SHARE give "più estese" rain. (Until 23 Dec 2026 the fact was a count of the
    models over WET_SHARE: it read "1 modello su 3" on days when all three gave rain somewhere.)
    heavy (heavy_somewhere): no word for the intensity, only "piogge"; and "piogge locali" instead of "in prevalenza asciutto"."""
    dry = lex["rain"][0]["label"]
    some = sorted(m for m, s in wet_share.items() if s)
    wide = sorted(m for m, s in wet_share.items() if s and s >= WET_SHARE)
    if not some:
        return dry
    if not wide:
        return "piogge locali" if heavy else LOCAL_ONLY
    only = len(some) == len(wide) < len(wet_share)
    # rain given by some models only is described with what those models say, not with a mean diluted by the dry ones
    cls = label(lex["rain"], sum(means[m] for m in wide) / len(wide) if only and with_models else mean)
    if cls == dry:
        cls = "piogge deboli" if len(wide) == len(wet_share) else "piogge locali"
    elif heavy and cls != lex["rain"][-1]["label"]:
        cls = "piogge"
    if not with_models or len(wide) == len(wet_share):
        return cls
    return f"{cls} solo secondo {join_names(wide)}" if only else f"{cls}, più estese secondo {join_names(wide)}"


def plain_when_wetter(lex, rain, wettest):
    """The rain words of an area, Italy included, without "deboli" when the wettest capital, as the text quotes it (whole mm),
    is above that class: "piogge", not "piogge deboli, fino a 28 mm a L'Aquila". "deboli" is the class of the mean of the area.
    (Macro-areas since 30 Dec 2026, Italy since 1 Jan 2027: 11 summaries in 10 editions said "piogge deboli" with 11 to 29 mm
    at a capital and no number. "piogge moderate" stays: heavy_somewhere already drops it from 30 mm.)"""
    weak = lex["rain"][1]["label"]
    return rain.replace(weak, "piogge", 1) if weak in rain and r0(wettest) >= lex["rain"][1]["max"] else rain


def intense_flags(points, areas_cfg, punti, soglie):
    """{(area_id, day_index): [reasons]} for every area and day where a capital passes a threshold in any model."""
    area_of = {p["id"]: p["area"] for p in punti}
    name_of = {p["id"]: p["name"] for p in punti}
    th = soglie["thresholds"]
    out = {}
    for pid, e in points["points"].items():
        for var in ("prec", "wind"):
            if var not in e:
                continue
            for model, vals in e[var]["m"].items():
                for k, v in enumerate(vals):
                    if v is not None and v >= th[var]["value"]:
                        for a in (area_of[pid],):  # macro-areas only: Italy keeps its summary, with a fixed note
                            out.setdefault((a, k), set()).add(f"{name_of[pid]}: {th[var]['label']} ({MODEL_NAMES.get(model, model)})")
    return {k: sorted(v) for k, v in out.items()}


def least_agreed(k, blocks, intense, by_id):
    """Id of the U fact the uncertainty sentence of day k must be about: the area with the lowest agreement index among
    those without the fixed text. (Until 25 Dec 2026 the model chose among the areas of the lowest class, and one time in
    four took one that was not the last: "Isole", at 0.44, on a day when the Nord-Ovest was at 0.06.)"""
    free = [a for a in blocks if a != "italia" and (a, k) not in intense]
    if not free:
        return f"D{k}.italia.U"
    if all(by_id[f"D{k}.{a}.U"]["tutte_concordi"] for a in ["italia", *free]):
        return f"D{k}.italia.U"  # nothing to point at: the models agree on every variable, everywhere
    lowest = {a: min(blocks[a][v]["agreement"]["index"] for v in COMPARED_FOR_U if v in blocks[a]) for a in free}
    return f"D{k}.{min(free, key=lambda a: (lowest[a], free.index(a)))}.U"


def build(edition):
    stats = load(f"data/stats/{edition}.json")
    points = load(f"data/points/{edition}.json")
    punti = load("config/punti.json")["points"]
    areas_cfg = load("config/aree.json")["areas"]
    lex = load("config/lessico.json")
    soglie = load("config/soglie.json")
    names = {p["id"]: p["name"] for p in punti}
    area_names = {"italia": "Italia", **{a["id"]: a["name"] for a in areas_cfg}}
    intense = intense_flags(points, areas_cfg, punti, soglie)
    facts, days = [], []
    for k, d in enumerate(stats["days"]):
        day = {"day": d, "label": day_label(d), "areas": []}
        for aid in ["italia"] + [a["id"] for a in areas_cfg]:
            block = stats["areas"][aid]["days"][k]
            base = f"D{k}.{aid}"
            area = {"area": aid, "name": area_names[aid], "facts": [], "intense": aid in [x[0] for x in intense if x[1] == k]}
            if area["intense"]:
                area["intense_reasons"] = intense[(aid, k)]

            def add(code, **v):
                f = {"id": f"{base}.{code}", "day": day["label"], "area": area_names[aid], **v}
                facts.append(f); area["facts"].append(f["id"])

            tmin, tmax = block["tmin"], block["tmax"]
            add("T", tmin_media=r0(tmin["mean"]), tmin_piu_bassa=r0(tmin["min"]["value"]), tmin_piu_bassa_dove=names[tmin["min"]["point"]],
                tmin_piu_alta=r0(tmin["max"]["value"]), tmin_piu_alta_dove=names[tmin["max"]["point"]],
                tmin_per_modello={MODEL_NAMES[m]: r0(v) for m, v in tmin["models"].items()},
                tmax_media=r0(tmax["mean"]), tmax_piu_bassa=r0(tmax["min"]["value"]), tmax_piu_bassa_dove=names[tmax["min"]["point"]],
                tmax_piu_alta=r0(tmax["max"]["value"]), tmax_piu_alta_dove=names[tmax["max"]["point"]], unita="°C")
            prec = block["prec"]
            any_model = max((v[k] or 0 for p in punti if aid in ("italia", p["area"]) and p["id"] in points["points"]
                             for v in points["points"][p["id"]]["prec"]["m"].values()), default=0)
            heavy = heavy_somewhere(lex, soglie, prec["max"]["value"], any_model)
            rain = rain_text(lex, prec["mean"], {MODEL_NAMES[m]: v for m, v in prec["models"].items()},
                             {MODEL_NAMES[m]: s for m, s in prec.get("wet_share", {}).items()}, with_models=aid != "italia", heavy=heavy)
            wettest, where = prec["max"]["value"], prec["max"]["point"]
            if " solo secondo " in rain:
                # "solo secondo GFS, fino a 3 mm" must be what GFS gives (10 mm), not a mean diluted by the dry models
                rainy = [m for m, s in prec["wet_share"].items() if s]
                wettest, where = max((points["points"][p["id"]]["prec"]["m"][m][k] or 0, p["id"]) for m in rainy for p in punti
                                     if p["area"] == aid and p["id"] in points["points"])
            rain = plain_when_wetter(lex, rain, wettest)
            add("P", pioggia=rain, pioggia_media_mm=round(prec["mean"], 1),
                pioggia_massima_mm=r0(wettest), pioggia_massima_dove=names[where])
            wind = block["wind"]
            add("W", vento_medio_kmh=r0(wind["mean"]), vento_massimo_kmh=r0(wind["max"]["value"]), vento_massimo_dove=names[wind["max"]["point"]],
                vento_da_citare=wind["max"]["value"] >= WIND_NOTABLE)
            if "cloud" in block:
                add("C", cielo=sky_label(lex, block["cloud"]["mean"], block["prec"]["mean"]), nuvolosita_media=r0(block["cloud"]["mean"]))
            acc = {v: block[v]["agreement"]["class"] for v in COMPARED_FOR_U if v in block}
            all_high = set(acc.values()) == {"high"} and block["tmin"]["agreement"]["class"] == "high"
            add("A", accordo={v: {"classe": c, "formula": lex["agreement"][c]} for v, c in acc.items()}, tutte_concordi=all_high)
            idx = {v: block[v]["agreement"]["index"] for v in COMPARED_FOR_U if v in block}
            worst = min(idx, key=lambda v: (idx[v], COMPARED_FOR_U.index(v)))
            add("U", variabile_meno_concorde={"tmax": "temperatura massima", "prec": "pioggia", "wind": "vento", "cloud": "nuvolosità"}[worst],
                classe=acc[worst], formula=lex["agreement"][acc[worst]], tutte_concordi=all_high,
                scarto_massimo=r0(block[worst]["spread_max"]["value"]), scarto_massimo_dove=names[block[worst]["spread_max"]["point"]],
                # the models at that very place: until 23 Dec 2026 these were area means, which next to the spread of one
                # capital did not add up ("scarto di 95 punti a Foggia, con ECMWF a 9, GFS a 59 e ICON-EU a 22")
                per_modello_in_quel_luogo={MODEL_NAMES[m]: r0(v[k]) for m, v in points["points"][block[worst]["spread_max"]["point"]][worst]["m"].items()
                                           if v[k] is not None})
            day["areas"].append(area)
        day["fatto_incertezza"] = least_agreed(k, {a: stats["areas"][a]["days"][k] for a in area_names}, intense, {f["id"]: f for f in facts})
        day["intense_areas"] = [a["name"] for a in day["areas"] if a["intense"]]
        day["intense_places"] = sorted({p["name"] for p in punti for a in day["areas"] if a["intense"] and p["area"] == a["area"]})
        days.append(day)
    return {"edition": edition, "status": stats["status"], "models": [MODEL_NAMES[m] for m in stats["models"]],
            "missing_models": [MODEL_NAMES.get(m, m) for m in stats.get("missing_models", [])],
            "lexicon_version": lex["version"], "thresholds_version": soglie["version"],
            "days": days, "facts": facts}


def latest_without_comment():
    eds = sorted(p.stem for p in (ROOT / "data/editions").glob("*.json"))
    done = {p.stem for p in (ROOT / "data/comments").glob("*.json")} if (ROOT / "data/comments").exists() else set()
    # only the latest edition: an older one without a comment is not commented afterwards (it is no longer on the site)
    return eds[-1] if eds and eds[-1] not in done else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edition")
    ap.add_argument("--out", default="_work")
    a = ap.parse_args()
    ed = a.edition or latest_without_comment()
    if not ed:
        print("edition=")
        return
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    f = build(ed)
    (out / "facts.json").write_text(json.dumps(f, ensure_ascii=False, indent=1), encoding="utf-8")
    task = (ROOT / "prompts/comment.md").read_text(encoding="utf-8").replace("{{OUT}}", str(out))
    (out / "task.md").write_text(task, encoding="utf-8")
    print(f"edition={ed}")


if __name__ == "__main__":
    main()
