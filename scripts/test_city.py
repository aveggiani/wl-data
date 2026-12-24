"""Tests of facts_city.py, check_city.py and usage.py on edition 20261213_00 (archived, never rewritten).
The draft is built by code from the facts (a plain sentence per capital and day), then single rules are broken.
Usage: python scripts/test_city.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import check_city  # noqa: E402
import facts_city  # noqa: E402
import retry  # noqa: E402
import usage  # noqa: E402

ED = "20261213_00"
POINTS = check_city.check.load(f"data/points/{ED}.json")["points"]
FACTS = facts_city.build(ED)


def sentence(f):
    return None if f.get("intense") else f"{f['pioggia'][0].upper()}{f['pioggia'][1:]}, massima di {f['tmax']} °C e minima di {f['tmin']} °C."


def drafts():
    return {aid: {"edition": ED, "area": aid, "cities": {c["id"]: [sentence(f) for f in c["days"]] for c in a["cities"]}}
            for aid, a in FACTS["areas"].items()}


def one(text, pid="bologna", k=0):
    """Counts after replacing the text of one capital and day."""
    d = drafts()
    aid = next(a for a, x in FACTS["areas"].items() if any(c["id"] == pid for c in x["cities"]))
    d[aid]["cities"][pid][k] = text
    out, _ = check_city.build(FACTS, d, "test")
    return out, out["cities"][pid][k]


def test_facts():
    cities = [c for a in FACTS["areas"].values() for c in a["cities"]]
    assert len(cities) == 112 and all(len(c["days"]) == 5 for c in cities)
    ge = next(c for c in cities if c["id"] == "genova")["days"][4]
    assert ge["intense"] and "tmax" not in ge  # 58.7 mm from ICON-EU on 17 December
    bo = next(c for c in cities if c["id"] == "bologna")["days"][0]
    assert set(bo["accordo"]) <= {"temperatura massima", "pioggia", "vento", "nuvolosità"} and "luogo" not in bo
    assert bo["meno_concorde"]["classe"] in ("high", "medium", "low")


def test_good_passes():
    out, _ = check_city.build(FACTS, drafts(), "test")
    c = out["counts"]
    assert out["status"] == "ok" and c["rejected"] == 0 and c["missing"] == 0 and c["fixed"] >= 1, c
    assert c["ok"] + c["fixed"] == c["texts"] == 112 * 5
    assert out["cities"]["genova"][4] == {"testo": None, "fixed": True}


def test_rules():
    f = next(c for a in FACTS["areas"].values() for c in a["cities"] if c["id"] == "bologna")["days"][0]
    bad = {
        "numero inventato": f"Asciutto, massima di {f['tmax'] + 7} °C.",
        "nome del capoluogo": "A Bologna giornata asciutta.",
        "altro luogo": "Asciutto, come a Modena.",
        "regione": "Asciutto su tutta l'Emilia-Romagna.",
        "parola vietata": "Asciutto con nebbia al mattino.",
        "incertezza a parole libere": "Asciutto, previsione incerta.",
        "accordo a parole libere": "Asciutto, modelli in sostanziale concordanza.",
        "troppo lungo": "Asciutto. " * 30,
        "modelli contati": "Asciutto secondo tutti e 3 i modelli.",
        "minima scritta come massima": f"Asciutto, massima di {f['tmin']} °C.",
        "testo vuoto": "  ",
        "non una stringa": 12,
    }
    for name, text in bad.items():
        out, got = one(text)
        assert got == {"testo": None, "fixed": False}, f"non scartato: {name}"
        assert out["counts"]["ok"] == 112 * 5 - out["counts"]["fixed"] - 1, name  # only that text is lost
    missing = {"high", "medium", "low"} - set(f["accordo"].values())
    if missing:
        lex = check_city.check.load("config/lessico.json")["agreement"]
        _, got = one(f"Asciutto. Sulla pioggia {lex[sorted(missing)[0]]}.")
        assert got["testo"] is None, "formula di una classe che il fatto non ha"
    _, got = one("Minima di 3 °C.", pid="genova", k=4)
    assert got == {"testo": None, "fixed": True}  # a text written for an intense day is ignored


def test_agreement_belongs_to_its_variable():
    """Until 23 Dec 2026 a formula passed when any variable had its class: 34 false texts went public."""
    facts = [(c["id"], k, f) for a in FACTS["areas"].values() for c in a["cities"] for k, f in enumerate(c["days"]) if not f.get("intense")]
    true, false = 0, 0
    for pid, k, f in facts[::12]:
        rain = f["pioggia"][0].upper() + f["pioggia"][1:]
        every = f["tutte_concordi"]
        assert every == (set(f["accordo"].values()) == {"high"} and POINTS[pid]["tmin"]["acc"][k] == "H")
        _, got = one(f"{rain}. Sulle variabili confrontate i modelli concordano.", pid, k)
        assert (got["testo"] is not None) == every, (f["id"], f["accordo"])
        true, false = true + every, false + (not every)
        for v, cls in f["accordo"].items():
            _, got = one(f"{rain}. {'Sul' if v == 'vento' else 'Sulla'} {v} i modelli concordano.", pid, k)
            assert (got["testo"] is not None) == (cls == "high"), (f["id"], v, cls)
    assert true and false


def test_missing_area():
    d = drafts()
    d["sud"] = "il modello non ha scritto il file"
    out, _ = check_city.build(FACTS, d, "test")
    assert out["status"] == "ok" and out["counts_by_area"]["sud"]["ok"] == 0 and out["counts_by_area"]["centro"]["ok"] > 0
    out, _ = check_city.build(FACTS, {a: "x" for a in FACTS["areas"]}, "test")
    assert out["status"] == "rejected" and out["counts"]["ok"] == 0 and len(out["cities"]) == 112


def test_second_run():
    d = drafts()
    row = d["centro"]["cities"]["firenze"]
    want = list(row)
    row[0], row[1], row[2] = "Asciutto secondo tutti e 3 i modelli.", "  ", "Nebbia."
    d["isole"] = None
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        (w / "facts.json").write_text(json.dumps(FACTS), encoding="utf-8")
        for aid, x in d.items():
            if x:
                (w / f"comment-{aid}.json").write_text(json.dumps(x), encoding="utf-8")
        isole = [f for c in FACTS["areas"]["isole"]["cities"] for f in c["days"] if not f.get("intense")]
        assert retry.city(w) == 3 + len(isole)
        items = json.loads((w / "retry-facts.json").read_text(encoding="utf-8"))["testi"]
        assert {"D0.firenze", "D1.firenze", "D2.firenze"} <= {i["id"] for i in items} and all(i["fatto"]["id"] == i["id"] for i in items)
        assert "## Regole del testo" in (w / "retry.md").read_text(encoding="utf-8")
        ans = {"testi": {"D0.firenze": want[0], "D1.firenze": want[1], "D2.firenze": "Grandine.", "D3.firenze": "Mai chiesto."} | {f["id"]: sentence(f) for f in isole}}
        out, left = check_city.build(FACTS, check_city.read_drafts(w, FACTS), "test", retry=ans)
    c = out["counts"]
    assert left == ["D2.firenze"] and c["rejected"] == 1 and c["missing"] == 0 and c["retried_ok"] == 2 + len(isole), c
    assert [x["testo"] for x in out["cities"]["firenze"]] == [want[0], want[1], None, want[3], want[4]]
    assert [(r["id"], r["attempt"]) for r in out["rejected_texts"]] == [("D0.firenze", 1), ("D2.firenze", 1), ("D2.firenze", 2)]
    assert len(out["errors"]) == 1  # only what stays out


def test_usage():
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "exec.json"
        p.write_text(json.dumps([{"type": "assistant"}, {"type": "result", "total_cost_usd": 0.5, "num_turns": 3, "duration_ms": 10,
                                 "usage": {"input_tokens": 10, "cache_read_input_tokens": 5, "output_tokens": 7}}]))
        u = usage.read(p)
        assert u["available"] and u["input_tokens"] == 10 and u["cache_creation_input_tokens"] == 0 and u["output_tokens"] == 7
        assert usage.read(Path(tmp) / "none.json") == {"available": False}
        p.write_text("not json")
        assert usage.read(p) == {"available": False}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
