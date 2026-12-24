"""Tests for the edition rule in process.py. Run: python scripts/test_process.py"""
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from process import DamagedRun, load_points, plan

RULE = {"min_models": 2, "partial_after_h": 11}
SRC = ["a", "b", "c"]
at = lambda s: datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
runs = lambda **k: {run.replace("r", ""): {s: None for s in have} for run, have in k.items()}


def test_complete():
    todo, waiting = plan(runs(r20261209_00="abc"), SRC, set(), RULE, at("2026-12-09 05:30"))
    assert todo == [("20261209_00", "complete")] and waiting == []   # all models: built at once, whatever the hour


def test_partial_only_after_the_wait():
    r = runs(r20261209_00="ab")
    todo, waiting = plan(r, SRC, set(), RULE, at("2026-12-09 10:59"))
    assert todo == [] and len(waiting) == 1 and waiting[0].startswith("20261209_00: 2 of 3")
    todo, _ = plan(r, SRC, set(), RULE, at("2026-12-09 11:00"))
    assert todo == [("20261209_00", "partial")]


def test_one_model_is_never_an_edition():
    r = runs(r20261209_00="a")
    todo, waiting = plan(r, SRC, set(), RULE, at("2026-12-10 12:00"))
    assert todo == [] and len(waiting) == 1
    todo, waiting = plan(r, SRC, set(), RULE, at("2026-12-12 12:00"))
    assert todo == [] and waiting == []                               # after 48 h it is no longer reported


def test_existing_edition_is_never_rebuilt():
    r = runs(r20261209_00="abc", r20261209_12="abc")
    todo, _ = plan(r, SRC, {"20261209_00"}, RULE, at("2026-12-10 00:00"))
    assert todo == [("20261209_12", "complete")]                      # a partial edition stays partial too


def test_order():
    r = runs(r20261209_12="abc", r20261208_12="ab", r20261209_00="abc")
    todo, _ = plan(r, SRC, set(), RULE, at("2026-12-10 00:00"))
    assert [t[0] for t in todo] == ["20261208_12", "20261209_00", "20261209_12"] and todo[0][1] == "partial"


def test_damaged_points_are_named():
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "noaa-gfs" / "20261209_00"
        d.mkdir(parents=True)
        (d / "points.json").write_text("{}")
        try:
            load_points(d, {"files": {"points.json": {"sha256": "0" * 64}}})
        except DamagedRun as e:
            assert e.source == "noaa-gfs"
        else:
            raise AssertionError("a file with another fingerprint was accepted")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
