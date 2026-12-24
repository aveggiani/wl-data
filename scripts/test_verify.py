"""Tests of verify.py on a hand-made day: errors, leads, the two series kept apart, agreement classes.
Usage: python scripts/test_verify.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import verify  # noqa: E402


def table(days, tmin, tmax, acc="HL"):
    var = lambda vals: {"m": {"a": vals, "b": [x + 2 if x is not None else None for x in vals]},  # noqa: E731
                        "mean": [x + 1 if x is not None else None for x in vals], "acc": acc}
    return {"days": days, "points": {"x": {"tmin": var(tmin), "tmax": var(tmax)}, "y": {"tmin": var(tmin), "tmax": var(tmax)}}}


def test_scores():
    obs = {"x|fuori": {"tmin": 1.0, "tmax": 10.0}, "x|citta": {"tmin": 3.0, "tmax": 10.0}, "y|fuori": {"tmin": None, "tmax": 9.0}}
    eds = [("20260102_00", table(["2026-01-02", "2026-01-03"], [5.0, 2.0], [9.0, 12.0])),   # day is index 1: lead 1
           ("20260102_12", table(["2026-01-03", "2026-01-04"], [0.0, 9.0], [10.0, 9.0])),   # index 0, 12 UTC run: lead 1
           ("20260103_00", table(["2026-01-03"], [1.0], [None], acc="M")),                  # lead 0, no tmax
           ("20260104_00", table(["2026-01-04"], [1.0], [1.0])),                            # does not cover the day
           ("20251220_00", table(["2026-01-03"], [1.0], [1.0]))]                            # too old: lead above the maximum
    out = verify.score_day("2026-01-03", obs, eds)
    assert out["editions"] == ["20260102_00", "20260102_12", "20260103_00"], out["editions"]
    row = lambda s, v, lead, src: next(r for r in out["scores"] if (r["series"], r["var"], r["lead"], r["source"]) == (s, v, lead, src))  # noqa: E731
    r = row("fuori", "tmin", 1, "a")          # x only (y has no tmin): errors 2-1=+1 and 0-1=-1
    assert (r["n"], r["sum"], r["abs"]) == (2, 0.0, 2.0), r
    r = row("citta", "tmin", 1, "mean")       # mean 3 and 1 against 3: errors 0 and -2
    assert (r["n"], r["sum"], r["abs"]) == (2, -2.0, 2.0), r
    r = row("fuori", "tmax", 1, "b")          # x: 14-10, 12-10; y: 14-9, 12-9
    assert (r["n"], r["sum"], r["abs"]) == (4, 14.0, 14.0), r
    assert row("fuori", "tmin", 0, "a")["n"] == 1
    assert not any(r["var"] == "tmax" and r["lead"] == 0 for r in out["scores"])
    assert not any(r["series"] == "citta" and r["var"] == "tmax" and r["source"] == "a" and r["n"] != 2 for r in out["scores"])
    ag = {(a["series"], a["var"], a["lead"], a["class"]): a for a in out["agreement"]}
    assert ag[("fuori", "tmin", 1, "L")]["n"] == 1 and ag[("fuori", "tmin", 1, "H")]["n"] == 1   # index 1 of "HL", index 0 of "HL"
    assert ag[("fuori", "tmin", 0, "M")] == {"series": "fuori", "var": "tmin", "lead": 0, "class": "M", "n": 1, "abs": 1.0}
    assert verify.score_day("2026-01-03", obs, eds) == out   # same input, same output


def test_rain():
    var = lambda vals: {"m": {"a": vals}, "mean": vals, "acc": "H" * len(vals)}  # noqa: E731
    tab = {"days": ["2026-01-03"], "points": {"x": {"prec": var([5.0]), "wind": var([20.0])}, "y": {"prec": var([0.2]), "wind": var([10.0])},
                                              "z": {"prec": var([3.0])}, "w": {"prec": var([0.0])}}}
    obs = {"x|fuori": {"prec": 2.0, "wind": 15.0}, "y|fuori": {"prec": 4.0, "wind": None}, "z|fuori": {"prec": 0.0}, "w|fuori": {"prec": 0.4}}
    out = verify.score_day("2026-01-03", obs, [("20260103_00", tab)], verify.VARS_PW)
    r = next(x for x in out["scores"] if x["var"] == "prec" and x["source"] == "a")
    assert (r["n"], r["hit"], r["miss"], r["fa"], r["cn"]) == (4, 1, 1, 1, 1), r   # x hit, y miss, z false alarm, w dry
    assert r["sum"] == round(3.0 - 3.8 + 3.0 - 0.4, 2) and r["abs"] == 10.2
    w = next(x for x in out["scores"] if x["var"] == "wind" and x["source"] == "mean")
    assert (w["n"], w["sum"]) == (1, 5.0) and "hit" not in w


def test_map():
    """Rain map: the two series of every capital are scored apart, with the wet/dry outcomes."""
    var = lambda vals: {"m": {"a": vals}, "mean": vals, "acc": "M" * len(vals)}  # noqa: E731
    tab = {"days": ["2026-01-03"], "points": {"x": {"prec": var([5.0])}, "y": {"prec": var([0.0])}}}
    obs = {"x|area": {"prec": 2.0}, "x|cella": {"prec": 0.5}, "y|area": {"prec": 1.5}}
    out = verify.score_day("2026-01-03", obs, [("20260102_00", tab)], ("prec",), verify.SERIES_MAP)
    row = lambda s: next(r for r in out["scores"] if r["series"] == s and r["source"] == "mean")  # noqa: E731
    r = row("area")       # x: 5 against 2 (hit), y: 0 against 1.5 (miss)
    assert (r["n"], r["sum"], r["abs"], r["hit"], r["miss"], r["fa"], r["cn"], r["lead"]) == (2, 1.5, 4.5, 1, 1, 0, 0, 1), r
    r = row("cella")      # x only: 5 against 0.5, a false alarm
    assert (r["n"], r["sum"], r["fa"]) == (1, 4.5, 1), r
    assert {a["series"] for a in out["agreement"]} == {"area", "cella"} and not any(r["series"] in verify.SERIES for r in out["scores"])


if __name__ == "__main__":
    test_scores()
    test_rain()
    test_map()
    print("ok test_verify")
