"""Tests of the public projection (scripts/publish.py) on the newest edition in data/, with a stand-in grid:
the real grid is in R2 and the tests run without secrets.
Usage: python scripts/test_publish.py
"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import publish

FAKE_GRID = b"\x1f\x8b stand-in grid"
real_load = publish.load


def with_grid(blob):
    """Make the manifest of every edition describe `blob` as its grid."""
    def load(rel):
        obj = real_load(rel)
        if rel.startswith("data/editions/"):
            obj["grids"]["bytes"], obj["grids"]["sha256"] = len(blob), hashlib.sha256(blob).hexdigest()
        return obj
    publish.load = load


def expect_error(fn, what):
    try:
        fn()
    except publish.PublishError:
        return
    sys.exit(f"FAIL: no error for {what}")


def main():
    ed = publish.newest_edition()
    m = real_load(f"data/editions/{ed}.json")

    with_grid(FAKE_GRID)
    files = publish.projection(ed, FAKE_GRID)
    want = {"src/data/edition.json", "src/data/stats.json", "src/data/points.json", "src/data/places.json",
            "src/data/accordo.json", "src/data/sources.json", "src/data/areas.json", "src/data/pipeline.json",
            "public/data/grid.i16.gz", "src/data/archive.json", "src/data/evolution.json", "src/data/comment.json",
            "src/data/city_comments.json", "src/data/verification.json", "src/data/observed.json"}
    assert set(files) == want, set(files) ^ want
    head = json.loads(files["src/data/edition.json"])
    assert head["edition"] == ed and head["projection_version"] == publish.PROJECTION_VERSION
    assert head["grids"]["variables"] == m["grids"]["variables"] and "key" not in head["grids"]
    assert files["src/data/points.json"] == (publish.ROOT / m["files"]["points"]["path"]).read_bytes()
    places = json.loads(files["src/data/places.json"])
    assert len(places) == 112 and set(places[0]) == set(publish.PLACE_FIELDS)
    srcs = json.loads(files["src/data/sources.json"])
    assert {s["id"] for s in srcs} >= set(m["models"]) and all(s["attribution"] for s in srcs)

    arc = json.loads(files["src/data/archive.json"])
    assert arc[0]["edition"] == ed and len(arc) == len(list((publish.ROOT / "data" / "editions").glob("*.json")))
    assert set(arc[0]["areas"]) == {"italia", "nord-ovest", "nord-est", "centro", "sud", "isole"}
    evo = json.loads(files["src/data/evolution.json"])
    assert evo["editions"][-1] == ed and evo["days"][0] == m["days"][0]
    tor = evo["points"]["torino"]["tmax"][m["models"][0]]
    assert len(tor) == len(evo["editions"]) and all(len(r) == len(evo["days"]) for r in tor)
    pts = json.loads(files["src/data/points.json"])["points"]["torino"]["tmax"]["m"][m["models"][0]]
    assert tor[-1][:len(m["days"])] == pts  # the last row is the published edition itself

    # the comment: public fields only, and only when it is switched on, accepted and about exactly this edition
    pipe = real_load("config/pipeline.json")
    days = [{"day": d, "label": d, "sintesi": {"testo": "Sintesi.", "fatti": ["D0.italia.T"]}, "nota_fissa": None,
             "aree": [{"area": "sud", "name": "Sud", "fixed": False, "testo": "Asciutto.", "fatti": ["D0.sud.P"]}],
             "incertezza": None} for d in m["days"]]
    good = {"schema_version": 1, "edition": ed, "status": "ok", "generated_at": "2026-01-01T00:00:00Z", "model": "x",
            "facts_sha256": "0" * 64, "links": [{"label": "L", "url": "https://example.org/"}], "errors": [], "days": days}

    def comment_of(c, public=True):
        with tempfile.TemporaryDirectory() as tmp:
            root, publish.ROOT = publish.ROOT, Path(tmp)
            try:
                if c is not None:
                    (Path(tmp) / "data" / "comments").mkdir(parents=True)
                    (Path(tmp) / "data" / "comments" / f"{ed}.json").write_text(json.dumps(c), encoding="utf-8")
                return publish.comment(m, {**pipe, "comment_public": public})
            finally:
                publish.ROOT = root

    out = comment_of(good)
    assert out["available"] and [d["day"] for d in out["days"]] == m["days"], out
    assert out["days"][0]["sintesi"] == "Sintesi." and out["days"][0]["incertezza"] is None
    assert "fatti" not in json.dumps(out) and "facts_sha256" not in out and "errors" not in out
    assert comment_of(good, public=False) == {"edition": ed, "available": False, "reason": "hidden"}
    assert comment_of(None)["reason"] == "missing"
    assert comment_of({**good, "status": "rejected", "errors": ["x"]})["reason"] == "rejected"
    assert comment_of({**good, "edition": "19990101_00"})["reason"] == "inconsistent"
    assert comment_of({**good, "days": days[:-1]})["reason"] == "inconsistent"
    assert comment_of({"status": "ok", "errors": []})["reason"] == "inconsistent"
    com = json.loads(files["src/data/comment.json"])
    assert com["edition"] == ed and isinstance(com["available"], bool)

    # intense days are known without the model: from 40 mm or 40 km/h, by a single model
    soglie0, punti0, aree0 = real_load("config/soglie.json"), real_load("config/punti.json")["points"], real_load("config/aree.json")["areas"]
    zero = {v: {"m": {"a": [0.0, 0.0], "b": [0.0, None]}} for v in ("prec", "wind")}
    fake = {"days": ["2026-12-24", "2026-12-25"], "points": {"bari": {**zero, "prec": {"m": {"a": [39.9, 40.0], "b": [0.0, None]}}}, "torino": zero}}
    assert publish.intense(fake, punti0, aree0, soglie0) == ([{"day": "2026-12-25", "label": "venerdì 25 dicembre", "areas": ["Sud"]}], {"bari": [1]})
    assert not (com["available"] and "intense" in com)

    # the texts of the capitals: same conditions
    row = [{"testo": "Asciutto.", "fixed": False}] * len(m["days"])
    cgood = {"edition": ed, "status": "ok", "generated_at": "2026-01-01T00:00:00Z", "model": "x", "days": m["days"],
             "usage": [{"available": False}], "errors": ["x"], "cities": {"torino": row}}

    soglie = real_load("config/soglie.json")

    def city_of(c, public=True):
        with tempfile.TemporaryDirectory() as tmp:
            root, publish.ROOT = publish.ROOT, Path(tmp)
            try:
                if c is not None:
                    (Path(tmp) / "data" / "city_comments").mkdir(parents=True)
                    (Path(tmp) / "data" / "city_comments" / f"{ed}.json").write_text(json.dumps(c), encoding="utf-8")
                return publish.city_comments(m, {**pipe, "city_comment_public": public}, soglie)
            finally:
                publish.ROOT = root

    out = city_of(cgood)
    assert out["available"] and out["cities"]["torino"] == row and "usage" not in out and "errors" not in out
    assert out["fixed_text"] and out["links"]
    assert city_of(cgood, public=False)["reason"] == "hidden" and city_of(None)["reason"] == "missing"
    assert city_of({**cgood, "status": "rejected"})["reason"] == "rejected"
    assert city_of({**cgood, "days": m["days"][:-1]})["reason"] == "inconsistent"
    assert city_of({**cgood, "cities": {"torino": row[:-1]}})["reason"] == "inconsistent"

    # areas in the evolution: the last edition holds the values of the stats of the published edition
    evo = json.loads(files["src/data/evolution.json"])
    st = real_load(m["files"]["stats"]["path"])["areas"]
    assert set(evo["areas"]) == set(st)
    mod = m["models"][0]
    assert evo["areas"]["italia"]["tmax"][mod][-1][evo["days"].index(m["days"][0])] == st["italia"]["days"][0]["tmax"]["models"][mod]
    # verification: counts add up across the tables
    ver = json.loads(files["src/data/verification.json"])
    if ver["available"]:
        o = ver["overall"]["fuori"]["tmin"]["mean"]
        assert o["n"] == sum(d["fuori"]["tmin"]["mean"]["n"] for d in ver["by_day"] if d["fuori"]["tmin"]["mean"])
        assert o["n"] == sum(x["fuori"]["tmin"]["mean"]["n"] for x in ver["by_lead"] if x["lead"] in ver["pooled_leads"])
        assert o["n"] == sum(c["n"] for c in ver["agreement"]["fuori"]["tmin"].values() if c)
        assert ver["sources"][-1] == "mean" and o["mae"] >= abs(o["bias"])

    # observed rain (projection 6): newest day first, grids of the declared size, forecasts from an earlier edition
    obs = json.loads(files["src/data/observed.json"])
    if obs["available"]:
        assert obs["license"] == "CC BY-SA 4.0" and obs["attribution"] == "Radar-DPC"
        assert [d["day"] for d in obs["days"]] == sorted((d["day"] for d in obs["days"]), reverse=True)
        for d in obs["days"]:
            assert len(d["grid"]) == obs["grid"]["nlat"] * obs["grid"]["nlon"] and all(len(v) == 2 for v in d["points"].values())
            if d["forecast"]:
                assert d["forecast"]["edition"][:8] < d["day"].replace("-", "") and d["forecast"]["edition"] <= ed
                assert all(len(v) == 1 + len(d["forecast"]["models"]) for v in d["forecast"]["points"].values())
        if ver["available"] and ver["map"]["available"]:
            o = ver["map"]["overall"]["area"]["prec"]["mean"]
            assert o["n"] == sum(d["area"]["prec"]["mean"]["n"] for d in ver["map"]["by_day"] if d["area"]["prec"]["mean"])
            assert o["hit"] + o["miss"] + o["fa"] + o["cn"] == o["n"]

    # same input, same bytes: a second publish changes nothing
    assert publish.projection(ed, FAKE_GRID) == files
    with tempfile.TemporaryDirectory() as tmp:
        site = Path(tmp)
        assert len(publish.write(site, files)) == len(files)
        assert publish.write(site, files) == []

    # a grid that is not the one in the manifest is refused
    expect_error(lambda: publish.projection(ed, FAKE_GRID + b"x"), "a grid that differs from the manifest")

    # statistics that differ from their fingerprint are refused
    def tampered(rel):
        obj = real_load(rel)
        if rel.startswith("data/editions/"):
            obj["grids"]["bytes"], obj["grids"]["sha256"] = len(FAKE_GRID), hashlib.sha256(FAKE_GRID).hexdigest()
            obj["files"]["stats"]["sha256"] = "0" * 64
        return obj
    publish.load = tampered
    expect_error(lambda: publish.projection(ed, FAKE_GRID), "statistics that differ from the manifest")

    publish.load = real_load
    print(f"test_publish: ok ({ed}, {len(files)} files)")


if __name__ == "__main__":
    main()
