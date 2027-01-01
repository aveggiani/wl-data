"""Tests of facts.py and check.py on edition 20261213_00 (archived, never rewritten) and a comment written by hand that
passes every rule (scripts/fixtures/comment_20261213_00.json). Each test breaks one rule and expects a rejection.
Usage: python scripts/test_comment.py"""
import copy
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import check  # noqa: E402
import facts  # noqa: E402
import retry  # noqa: E402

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


def test_facts_never_say_more_than_the_models():
    """Two misleading readings found on 24 Dec 2026 by reading a sample: see docs/commento-errato.md."""
    f = facts.build("20261224_00")
    by_id = {x["id"]: x for x in f["facts"]}
    ne = by_id["D3.nord-est.P"]  # rain by GFS only: the highest value is the one GFS gives, not the mean with the dry models
    assert ne["pioggia"] == "piogge locali solo secondo GFS" and ne["pioggia_massima_mm"] == 10 and ne["pioggia_massima_dove"] == "Piacenza", ne
    stats = facts.load("data/stats/20261224_00.json")["areas"]
    for x in f["facts"]:
        if "tutte_concordi" in x:
            k, aid, _ = x["id"][1:].split(".")
            classes = {b["agreement"]["class"] for b in stats[aid]["days"][int(k)].values() if isinstance(b, dict) and "agreement" in b}
            assert x["tutte_concordi"] == (classes == {"high"}), x["id"]


def test_sky_is_the_one_of_the_icon():
    lex = facts.load("config/lessico.json")
    want = {(29.9, 0): "cielo sereno", (30, 0): "cielo poco nuvoloso", (60.1, 2): "cielo poco nuvoloso", (28.5, 1): "cielo poco nuvoloso",
            (70, 0): "cielo nuvoloso", (89.5, 0): "cielo nuvoloso", (90, 5): "cielo coperto"}
    assert {k: facts.sky_label(lex, *k) for k in want} == want
    assert [facts.r0(x) for x in (10.5, 11.5, -0.5, 2.4, None)] == [11, 12, -1, 2, None]
    ctx = [{"id": "x", "cielo": "cielo poco nuvoloso"}]
    for text, ok in (("cielo poco nuvoloso.", True), ("giornata poco nuvolosa.", True), ("cielo nuvoloso.", False), ("cielo sereno.", False),
                     ("sulla nuvolosità i modelli divergono.", True), ("cielo parzialmente nuvoloso.", False)):
        errors = []
        check.check_sky(text, ctx, "x", errors)
        assert (not errors) == ok, text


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
        "formula di classe sbagliata": set_area(3, "sud", "Asciutto con cielo sereno; i modelli divergono. Massime fino a 15 °C a Reggio Calabria."),
        "accordo a parole libere": set_area(3, "sud", "Asciutto con cielo sereno, modelli in sostanziale concordanza."),
        "incertezza a parole libere": set_area(3, "sud", "Asciutto, previsione incerta. Massime fino a 15 °C a Reggio Calabria."),
        "area intensa scritta": set_area(4, "nord-ovest", "Piogge deboli."),
        "intensità dove il fatto non la dice": lambda d: d["days"][4]["sintesi"].update(testo="Cielo coperto e piogge deboli."),
        "area mancante": lambda d: d["days"][1]["aree"].pop(),
        "sintesi con luogo di area intensa": lambda d: d["days"][4]["sintesi"].update(testo="Cielo coperto e piogge, fino a 27 mm a Genova."),
        "fatto di un'altra area": lambda d: d["days"][3]["aree"][2].update(fatti=["D3.sud.T"]),
        "fatto inesistente": lambda d: d["days"][3]["aree"][2]["fatti"].append("D3.centro.X"),
        "incertezza senza fatto U": lambda d: d["days"][3]["incertezza"].update(fatti=["D3.nord-ovest.C"]),
        "troppo lungo": set_area(3, "centro", "Asciutto. " * 40),
        "nome dell'area in testa": set_area(3, "sud", "Sud: asciutto con cielo sereno. Massime fino a 15 °C a Reggio Calabria."),
        # rules of 23 Dec 2026: the class belongs to the variable, no count of models, right role of each temperature
        "accordo su tutte le variabili falso": set_area(1, "sud", "Piogge deboli, più estese secondo ECMWF e GFS; su tutte le variabili i modelli concordano."),
        "formula giusta per un'altra variabile": set_area(1, "sud", "Piogge deboli, più estese secondo ECMWF e GFS; sulla pioggia i modelli concordano."),
        "formula senza variabile": set_area(3, "sud", "Asciutto, i modelli concordano."),
        "formula sulle minime": set_area(3, "sud", "Asciutto, sulle minime i modelli concordano."),
        "modelli contati": set_area(1, "sud", "Piogge deboli secondo 2 modelli, fino a 4 mm a Caserta."),
        "asciutto con pioggia": set_area(1, "sud", "Asciutto, massime fino a 15 °C a Reggio Calabria."),
        "senza piogge detto altrimenti": set_area(0, "centro", "Senza piogge, massime fino a 14 °C a Latina."),
        "in prevalenza tolto": set_area(0, "centro", "Asciutto e cielo nuvoloso, massime fino a 14 °C a Latina."),
        "modelli della pioggia taciuti": set_area(1, "sud", "Piogge deboli, fino a 4 mm a Caserta."),
        "modello sbagliato": set_area(1, "sud", "Piogge deboli, più estese secondo ECMWF, fino a 4 mm a Caserta."),
        "solo al posto di più estese": set_area(1, "sud", "Piogge deboli solo secondo ECMWF e GFS, fino a 4 mm a Caserta."),
        "massima scritta come minima": set_area(3, "centro", "In prevalenza asciutto, massime fino a 1 °C a Siena."),
        "1 modelli": set_area(1, "sud", "Piogge deboli, previste da 1 modelli su 3, con un massimo di 4 mm a Caserta."),
        "giorni sbagliati": lambda d: d["days"].pop(),
        "edizione sbagliata": lambda d: d.update(edition="20261212_12"),
    }
    for name, change in cases.items():
        assert errors_after(change), f"non scartato: {name}"


def test_rain_text():
    lex = check.load("config/lessico.json")
    t = lambda mean, means, share, **k: facts.rain_text(lex, mean, dict(zip("ABC", means)), dict(zip("ABC", share)), **k)  # noqa: E731
    assert t(0.1, (0, 0, .3), (0, 0, 0)) == "asciutto"
    assert t(0.4, (.5, .4, .3), (.1, .05, 0)) == "in prevalenza asciutto"
    assert t(1.6, (2, 1.5, 1.3), (.23, .19, .15)) == "piogge deboli, più estese secondo A"  # the case of 23 Dec 2026
    assert t(1.6, (2, 1.5, 1.3), (.23, .19, .15), with_models=False) == "piogge deboli"
    assert t(4, (12, 0, 0), (.6, 0, 0)) == "piogge moderate solo secondo A"
    assert t(.8, (1, .9, .5), (.4, .3, .2)) == "piogge deboli"
    assert t(.5, (1, .4, .1), (.4, .1, 0)) == "piogge locali, più estese secondo A"
    # a capital with much more rain than the mean: no word for the intensity (the case of 27 Dec 2026, 46 mm at La Spezia)
    assert t(7.1, (5, 7, 9), (.65, .74, .67), with_models=False, heavy=True) == "piogge"
    assert t(12, (12, 12, 12), (.6, .6, .6), heavy=True) == "piogge"
    assert t(5, (12, 2, 1), (.6, .1, .1), heavy=True) == "piogge, più estese secondo A"
    assert t(4, (12, 0, 0), (.6, 0, 0), heavy=True) == "piogge solo secondo A"
    assert t(.8, (1, .9, .5), (.1, .1, .1), heavy=True) == "piogge locali"
    assert t(35, (30, 35, 40), (1, 1, 1), heavy=True) == "piogge abbondanti"


def test_no_weak_rain_next_to_a_higher_number():
    lex = facts.load("config/lessico.json")
    t = lambda rain, wettest: facts.plain_when_wetter(lex, rain, wettest)  # noqa: E731
    assert t("piogge deboli", 28.1) == "piogge" and t("piogge deboli", 9.4) == "piogge deboli"
    assert t("piogge deboli", 9.5) == "piogge"  # the text would say "fino a 10 mm"
    assert t("piogge deboli, più estese secondo ECMWF", 19) == "piogge, più estese secondo ECMWF"
    assert t("piogge deboli solo secondo GFS", 12) == "piogge solo secondo GFS"
    for same in ("piogge moderate", "piogge locali", "in prevalenza asciutto", "asciutto", "piogge"):
        assert t(same, 28) == same
    # a real edition: L'Aquila 28 mm on 2 Jan 2027; 11 mm at Genova on 30 Dec, in the summary of Italy
    by_id = {f["id"]: f for f in facts.build("20261230_00")["facts"]}
    assert by_id["D3.sud.P"]["pioggia"] == "piogge" and by_id["D3.sud.P"]["pioggia_massima_mm"] == 28
    assert by_id["D0.italia.P"]["pioggia"] == "piogge" and by_id["D0.italia.P"]["pioggia_massima_mm"] == 11


def test_lowest_minimum():
    f = [{"tmin_piu_bassa": -4, "tmin_piu_alta": 12, "tmax_piu_alta": 18}]
    def t(text, facts_=f):
        errors = []
        check.check_lowest(text.lower(), facts_, "x", errors)
        return errors
    assert t("Massime fino a 18 °C a Crotone, minime fino a 12 °C a Salerno.")
    assert not t("Massime fino a 18 °C a Crotone, minime fino a -4 °C ad Aosta.")
    assert not t("Minime fino a -4 °C ad Aosta, massime fino a 18 °C a Crotone.")
    assert not t("Minime da -4 °C ad Aosta fino a 12 °C a Salerno.") and not t("Minime tra -4 °C e 12 °C.")
    assert not t("Minime fino a 12 °C.", [{"tmin": 12}])  # one capital: no lowest value
    # the summary published on 1 Jan 2027, read against its own facts
    fx, c = facts.build("20270101_00"), facts.load("data/comments/20270101_00.json")
    cited = [x for x in fx["facts"] if x["id"] in c["days"][0]["sintesi"]["fatti"]]
    assert len(t(c["days"][0]["sintesi"]["testo"], cited)) == 1


def test_heavy_rain_is_not_hidden():
    lex, soglie = facts.load("config/lessico.json"), facts.load("config/soglie.json")
    assert facts.heavy_somewhere(lex, soglie, 30, 30) and facts.heavy_somewhere(lex, soglie, 15, 40)
    assert not facts.heavy_somewhere(lex, soglie, 29.9, 39.9)
    f = {x["id"]: x for x in facts.build("20261227_00")["facts"]}["D4.italia.P"]
    assert f["pioggia"] == "piogge", f
    said = lambda text, rain: (lambda e: (check.check_rain(text, [{"pioggia": rain}], "x", e), e)[1])([])  # noqa: E731
    assert not said("Cielo nuvoloso con piogge.", "piogge")
    assert said("Cielo nuvoloso con piogge deboli.", "piogge") and said("Cielo nuvoloso con piogge forti.", "piogge")
    assert said("Piogge, fino a 35 mm a Genova.", "piogge, più estese secondo GFS")
    assert not said("Piogge, più estese secondo GFS, fino a 35 mm a Genova.", "piogge, più estese secondo GFS")


def test_uncertainty_values_belong_to_the_place():
    ed = "20261223_00"  # it read "scarto massimo di 95 punti a Foggia, con ECMWF a 9, GFS a 59 e ICON-EU a 22": area means
    u = next(f for f in facts.build(ed)["facts"] if f["id"] == "D4.sud.U")
    assert u["scarto_massimo_dove"] == "Foggia" and u["per_modello_in_quel_luogo"] == {"ECMWF": 2, "GFS": 98, "ICON-EU": 26}
    for f in FACTS["facts"]:
        if f["id"].endswith(".U"):
            v = f["per_modello_in_quel_luogo"].values()
            assert abs(max(v) - min(v) - f["scarto_massimo"]) <= 1, f
    text = "Sulla nuvolosità delle Isole i modelli concordano solo in parte: ECMWF a {ECMWF}, GFS a {GFS}."
    f = next(f for f in FACTS["facts"] if f["id"] == "D3.isole.U")
    text = text.format(**{k: v for k, v in f["per_modello_in_quel_luogo"].items()})
    assert errors_after(lambda d: d["days"][3]["incertezza"].update(testo=text))
    assert not errors_after(lambda d: d["days"][3]["incertezza"].update(testo=text[:-1] + f" a {f['scarto_massimo_dove']}."))


def test_uncertainty_is_about_the_least_agreed_area():
    """Found on 25 Dec 2026: "Isole" (0.44) on a day when the Nord-Ovest was at 0.06, in the sentence the site presents as
    "where the models agree least"."""
    f = facts.build("20261225_00")
    assert [d["fatto_incertezza"] for d in f["days"]][4] == "D4.nord-ovest.U"
    ids = {x["id"]: x for x in f["facts"]}
    stats = facts.load("data/stats/20261225_00.json")["areas"]
    low = lambda a, k: min(stats[a]["days"][k][v]["agreement"]["index"] for v in facts.COMPARED_FOR_U)  # noqa: E731
    for k, d in enumerate(f["days"]):
        free = [a["area"] for a in d["areas"] if a["area"] != "italia" and not a["intense"]]
        assert low(d["fatto_incertezza"].split(".")[1], k) == min(low(a, k) for a in free), d["day"]
    # nothing to point at only when Italy and every free area agree on everything; all the areas with the fixed text: Italy
    blocks = {a: stats[a]["days"][4] for a in stats}
    agree = {i: {**x, "tutte_concordi": True} for i, x in ids.items()}
    assert facts.least_agreed(4, blocks, {}, agree) == "D4.italia.U"
    assert facts.least_agreed(4, blocks, {}, {**agree, "D4.sud.U": {"tutte_concordi": False}}) == "D4.nord-ovest.U"
    assert facts.least_agreed(4, blocks, {(a, 4): [] for a in stats}, ids) == "D4.italia.U"
    # check.py takes that fact only, with the name of its area; the areas left out are named by the program
    say = lambda t, fact: errors_after(lambda d: d["days"][3]["incertezza"].update(testo=t, fatti=fact))  # noqa: E731
    assert not say("Sulla nuvolosità delle Isole i modelli concordano solo in parte.", ["D3.isole.U"])
    assert say("Sulla nuvolosità del Nord-Ovest i modelli concordano solo in parte.", ["D3.nord-ovest.U"])
    assert say("Sulla nuvolosità delle Isole i modelli concordano solo in parte.", ["D3.isole.U", "D3.nord-ovest.U"])
    assert say("Sulla nuvolosità i modelli concordano solo in parte.", ["D3.isole.U"])
    out = check.assemble(FACTS, GOOD, [], "test")["days"]
    assert out[4]["incertezza"]["testo"].endswith("42 punti. Confronto senza Nord-Ovest, dove c'è la nota del sito.")
    assert "Confronto" not in out[3]["incertezza"]["testo"] and "Confronto" not in GOOD["days"][4]["incertezza"]["testo"]


def test_second_run():
    """One refused text is written again and replaced; the others are never touched."""
    bad = copy.deepcopy(GOOD)
    good_text = next(a for a in bad["days"][1]["aree"] if a["area"] == "sud")
    want = dict(good_text)
    good_text["testo"] = "Piogge deboli secondo 2 modelli su 3."
    bad["days"][4]["aree"][0]["testo"] = "Piogge abbondanti."  # an area with the fixed text: dropped, not a reason to refuse
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        (w / "facts.json").write_text(json.dumps(FACTS), encoding="utf-8")
        (w / "task.md").write_text("task", encoding="utf-8")
        (w / "comment.json").write_text(json.dumps(bad), encoding="utf-8")
        assert retry.national(w) == 1
        items = json.loads((w / "retry-facts.json").read_text(encoding="utf-8"))["testi"]
        assert [i["id"] for i in items] == ["D1.sud"] and all(f["id"].startswith("D1.sud.") for f in items[0]["fatti"])
        task = (w / "retry.md").read_text(encoding="utf-8")
        assert "## Regole del testo" in task and "{out}" not in task and "{{" not in task
        draft, errors = check.read_draft(w, FACTS)
        ans = {"testi": {"D1.sud": {"testo": want["testo"], "fatti": want["fatti"]}, "D0.sud": {"testo": "Altro.", "fatti": []}}}
        new, after, rejected = check.apply_retry(FACTS, draft, errors, ans)
        assert after == [] and check.get_part(new, 1, "sud")["testo"] == want["testo"]
        assert check.get_part(new, 0, "sud")["testo"] == check.get_part(GOOD, 0, "sud")["testo"]  # not asked, not taken
        assert [(r["id"], r["attempt"]) for r in rejected] == [("D1.sud", 1)]
        ans["testi"]["D1.sud"]["testo"] = "Asciutto."
        _, after, rejected = check.apply_retry(FACTS, draft, errors, ans)
        assert after and [(r["id"], r["attempt"]) for r in rejected] == [("D1.sud", 1), ("D1.sud", 2)]
        for junk in (None, [], {"testi": []}, {"testi": {"D1.sud": "x"}}, {"testi": {"D1.sud": {"testo": None, "fatti": []}}}):
            assert check.apply_retry(FACTS, draft, errors, junk)[1] == errors
        (w / "comment.json").write_text("{", encoding="utf-8")  # nothing usable: the whole task again
        assert retry.national(w) == 1 and (w / "retry.md").read_text(encoding="utf-8") == "task" and not (w / "comment.json").exists()
        (w / "comment.json").write_text(json.dumps(GOOD), encoding="utf-8")
        assert retry.national(w) == 0


def test_missing_draft_is_rejected():
    out = check.assemble(FACTS, {}, ["il modello non ha scritto comment.json"], "test")
    assert out["status"] == "rejected" and len(out["days"]) == 5


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
