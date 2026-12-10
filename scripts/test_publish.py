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
            "public/data/grid.i16.gz", "src/data/archive.json", "src/data/evolution.json"}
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
