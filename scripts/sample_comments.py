"""A sample of the published automatic texts next to the numbers they talk about, to be read by someone (gate G1).

check.py and check_city.py verify every text; this is the check on the check: does a text say something false that the
rules do not catch? The numbers come straight from data/points and data/stats, not from the facts given to the model.
Same week, same sample: the choice depends only on the editions and on --seed.
What counts as a wrong comment, and what it does to the 30 days of G1: docs/commento-errato.md.

Usage: python scripts/sample_comments.py [--days 7] [--since AAAAMMGG_HH] [--n 30] [--national 8] [--seed TEXT] [--json]
"""
import argparse
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES_SINCE = "20261224_12"  # first edition written with the rules of docs/commento-errato.md: earlier texts are not sampled by default
SHORT = {"ecmwf-ifs": "ECMWF", "noaa-gfs": "GFS", "dwd-icon-eu": "ICON-EU"}
VARS = (("tmin", "minima °C"), ("tmax", "massima °C"), ("prec", "pioggia mm"), ("wind", "vento km/h"), ("cloud", "nuvole %"))
CLASS = {"H": "alto", "M": "medio", "L": "basso", "-": "-", "high": "alto", "medium": "medio", "low": "basso"}


def load(rel):
    p = ROOT / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def city_numbers(e, k):
    out = []
    for v, name in VARS:
        if v in e:
            m = ", ".join(f"{SHORT.get(s, s)} {x[k]}" for s, x in e[v]["m"].items())
            out.append(f"{name}: media {e[v]['mean'][k]} ({m}), scarto {e[v]['spread'][k]}, accordo {CLASS[e[v]['acc'][k]]}")
    return out


def area_numbers(d, names):
    out = []
    for v, name in VARS:
        if v in d:
            x = d[v]
            m = ", ".join(f"{SHORT.get(s, s)} {round(y, 1)}" for s, y in x["models"].items())
            line = f"{name}: media {round(x['mean'], 1)} ({m}); da {x['min']['value']} a {names[x['min']['point']]} a {x['max']['value']} a {names[x['max']['point']]}"
            line += f"; accordo {CLASS[x['agreement']['class']]}, scarto massimo {x['spread_max']['value']} a {names[x['spread_max']['point']]}"
            if "wet_share" in x:
                line += "; capoluoghi con almeno 1 mm: " + ", ".join(f"{SHORT.get(s, s)} {round(100 * y)}%" for s, y in x["wet_share"].items())
            out.append(line)
    return out


def published(editions):
    """(national, city): every published text, as (edition, day index, where, text)."""
    nat, city = [], []
    for ed in editions:
        c = load(f"data/comments/{ed}.json")
        if c and c["status"] == "ok":
            for k, d in enumerate(c["days"]):
                nat += [(ed, k, w, d[w]["testo"]) for w in ("sintesi", "incertezza") if d.get(w)]
                nat += [(ed, k, a["area"], a["testo"]) for a in d["aree"] if not a["fixed"] and a["testo"]]
        c = load(f"data/city_comments/{ed}.json")
        if c and c["status"] == "ok":
            city += [(ed, k, pid, t["testo"]) for pid, days in sorted(c["cities"].items()) for k, t in enumerate(days) if t["testo"]]
    return nat, city


def sample(editions, n, national, seed):
    nat, city = published(editions)
    rnd = random.Random(seed)
    a = rnd.sample(nat, min(national, len(nat)))
    b = rnd.sample(city, min(n - len(a), len(city)))
    names = {p["id"]: p["name"] for p in load("config/punti.json")["points"]}
    out = []
    for kind, rows in (("nazionale", a), ("capoluogo", b)):
        for ed, k, where, text in rows:
            if kind == "capoluogo":
                doc = load(f"data/points/{ed}.json")
                num, day, label = city_numbers(doc["points"][where], k), doc["days"][k], names[where]
            else:
                doc = load(f"data/stats/{ed}.json")
                day, label = doc["days"][k], where
                if where == "incertezza":  # it may be about any area
                    num = [f"{aid}: " + ", ".join(f"{name.split()[0]} {CLASS[x['days'][k][v]['agreement']['class']]} (scarto massimo {x['days'][k][v]['spread_max']['value']} a {names[x['days'][k][v]['spread_max']['point']]})"
                                                      for v, name in VARS if v != "tmin" and v in x["days"][k]) for aid, x in doc["areas"].items()]
                else:
                    num = area_numbers(doc["areas"]["italia" if where == "sintesi" else where]["days"][k], names)
            out.append(dict(kind=kind, edition=ed, day=day, where=label, text=text, numbers=num))
    return out, len(nat), len(city)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--since")
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--national", type=int, default=8)
    ap.add_argument("--seed")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    eds = sorted(p.stem for p in (ROOT / "data/editions").glob("*.json"))
    since = a.since or (datetime.strptime(eds[-1], "%Y%m%d_%H") - timedelta(days=a.days)).strftime("%Y%m%d_%H")
    eds = [e for e in eds if (e >= since if a.since else e > since and e >= RULES_SINCE)]
    if not eds:
        raise SystemExit(f"no edition from {RULES_SINCE} on yet")
    rows, nn, nc = sample(eds, a.n, a.national, a.seed or eds[-1])
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    print(f"Campione di {len(rows)} testi su {nn} nazionali e {nc} dei capoluoghi, edizioni da {eds[0]} a {eds[-1]}.")
    for i, r in enumerate(rows, 1):
        print(f"\n{i}. {r['kind']}, {r['where']}, {r['day']} (edizione {r['edition']})\n   TESTO: {r['text']}")
        for x in r["numbers"]:
            print(f"   {x}")


if __name__ == "__main__":
    main()
