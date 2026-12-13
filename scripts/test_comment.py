"""Tests of facts.py and check.py on edition 20261213_00 (archived, never rewritten) and a comment written by hand that
passes every rule (scripts/fixtures/comment_20261213_00.json). Each test breaks one rule and expects a rejection.
Usage: python scripts/test_comment.py"""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import check  # noqa: E402
import facts  # noqa: E402

ED = "20261213_00"
FACTS = facts.build(ED)
GOOD = json.loads((Path(__file__).parent / "fixtures" / f"comment_{ED}.json").read_text(encoding="utf-8"))


def errors_after(change):
    d = copy.deepcopy(GOOD)
    change(d)
    return check.check(FACTS, d)


def set_area(day, area, text):
    def f(d):
        a = next(x for x in d["days"][day]["aree"] if x["area"] == area)
        a["testo"] = text
    return f


def test_facts():
    assert len(FACTS["days"]) == 5 and len(FACTS["facts"]) == 5 * 6 * 6
    assert FACTS["days"][4]["intense_areas"] == ["Nord-Ovest"]  # Genova, 58.7 mm from ICON-EU on 17 December
    assert "Genova" in FACTS["days"][4]["intense_places"]
    assert not any(a["intense"] for a in FACTS["days"][3]["areas"])
    assert all(a["area"] != "italia" or not a["intense"] for d in FACTS["days"] for a in d["areas"])
    t = next(f for f in FACTS["facts"] if f["id"] == "D0.nord-est.T")
    assert t["tmin_piu_bassa"] == -2 and t["tmin_piu_bassa_dove"] == "Vicenza"
    assert "formula" not in json.dumps({k: v for k, v in t.items()})  # minima carry no agreement formula


def test_good_passes():
    assert check.check(FACTS, GOOD) == []
    out = check.assemble(FACTS, GOOD, [], "test")
    assert out["status"] == "ok"
    nw = next(a for a in out["days"][4]["aree"] if a["area"] == "nord-ovest")
    assert nw["fixed"] and nw["testo"].startswith("Per questa zona")
    assert out["days"][4]["nota_fissa"] and out["days"][3]["nota_fissa"] is None


def test_rules():
    cases = {
        "parola vietata": set_area(3, "centro", "Asciutto con nebbia al mattino, minime tra 1 °C a Siena e 7 °C a Massa."),
        "numero inventato": set_area(3, "centro", "Asciutto, minime tra 1 °C a Siena e 9 °C a Massa."),
        "segno perso": set_area(0, "nord-est", "Asciutto e cielo nuvoloso. Minime fino a 2 °C a Vicenza."),
        "luogo non citato": set_area(3, "centro", "Asciutto, minime tra 1 °C a Firenze e 7 °C a Massa."),
        "formula di classe sbagliata": set_area(3, "sud", "Asciutto con cielo sereno o poco nuvoloso; i modelli divergono. Massime fino a 15 °C a Reggio Calabria."),
        "accordo a parole libere": set_area(3, "sud", "Asciutto con cielo sereno o poco nuvoloso, modelli in sostanziale concordanza."),
        "incertezza a parole libere": set_area(3, "sud", "Asciutto, previsione incerta. Massime fino a 15 °C a Reggio Calabria."),
        "area intensa scritta": set_area(4, "nord-ovest", "Piogge deboli."),
        "area mancante": lambda d: d["days"][1]["aree"].pop(),
        "sintesi con luogo di area intensa": lambda d: d["days"][4]["sintesi"].update(testo="Cielo coperto e piogge deboli, fino a 27 mm a Genova."),
        "fatto di un'altra area": lambda d: d["days"][3]["aree"][2].update(fatti=["D3.sud.T"]),
        "fatto inesistente": lambda d: d["days"][3]["aree"][2]["fatti"].append("D3.centro.X"),
        "incertezza senza fatto U": lambda d: d["days"][3]["incertezza"].update(fatti=["D3.nord-ovest.C"]),
        "troppo lungo": set_area(3, "centro", "Asciutto. " * 40),
        "nome dell'area in testa": set_area(3, "sud", "Sud: asciutto con cielo sereno o poco nuvoloso. Massime fino a 15 °C a Reggio Calabria."),
        "1 modelli": set_area(1, "sud", "Piogge deboli, previste da 1 modelli su 3, con un massimo di 4 mm a Caserta."),
        "giorni sbagliati": lambda d: d["days"].pop(),
        "edizione sbagliata": lambda d: d.update(edition="20261212_12"),
    }
    for name, change in cases.items():
        assert errors_after(change), f"non scartato: {name}"


def test_missing_draft_is_rejected():
    out = check.assemble(FACTS, {}, ["il modello non ha scritto comment.json"], "test")
    assert out["status"] == "rejected" and len(out["days"]) == 5


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
