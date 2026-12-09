"""Tests for stats.py. Run: python scripts/test_stats.py"""
import numpy as np

from stats import circular_mean, circular_spread, combine_direction, to_common_direction
from stats import SCORE, agreement, area_class, area_stats, combine, common_grid, grid_agreement, point_stats, prec_class, to_common

CFG = {"spread": {"tmin": {"high": 2.0, "medium": 4.0}, "tmax": {"high": 2.0, "medium": 4.0}, "wind": {"high": 10.0, "medium": 20.0},
                  "cloud": {"high": 20.0, "medium": 40.0}},
       "prec": {"class_bounds_mm": [1.0, 10.0, 30.0], "high_if_spread_mm": 1.0},
       "area_index": {"high": 0.75, "medium": 0.5}}


def test_prec_class():
    assert [prec_class(x, [1, 10, 30]) for x in (0, 0.9, 1, 9.9, 10, 29.9, 30, 80)] == [0, 0, 1, 1, 2, 2, 3, 3]


def test_agreement():
    assert agreement("tmax", [10.0, 11.5, 12.0], CFG) == (2.0, "high")
    assert agreement("tmax", [10.0, 13.0], CFG) == (3.0, "medium")
    assert agreement("tmin", [-2.0, 3.0, 0.0], CFG) == (5.0, "low")
    assert agreement("wind", [10.0, 20.0, 31.0], CFG) == (21.0, "low")
    assert agreement("cloud", [10.0, 30.0, 25.0], CFG) == (20.0, "high") and agreement("cloud", [0.0, 100.0], CFG) == (100.0, "low")
    assert agreement("tmax", [10.0, None], CFG) == (None, None)       # one model: nothing to compare
    assert agreement("tmax", [10.0, None, 13.0], CFG) == (3.0, "medium")
    # rain: classes, not millimetres alone
    assert agreement("prec", [0.0, 0.4, 0.9], CFG) == (0.9, "high")   # all dry
    assert agreement("prec", [12.0, 28.0], CFG) == (16.0, "high")     # same class
    assert agreement("prec", [0.6, 1.4], CFG) == (0.8, "high")        # across a bound but within 1 mm
    assert agreement("prec", [0.0, 5.0], CFG) == (5.0, "medium")      # neighbouring classes
    assert agreement("prec", [0.5, 12.0, 4.0], CFG) == (11.5, "low")  # dry against moderate


def test_point_stats():
    by_model = {"a": {"tmin": [1.0, 2.0], "tmax": [10.0, 11.0], "prec": [0.0, 5.0], "wind": [10.0, 30.0]},
                "b": {"tmin": [2.0, None], "tmax": [13.0, 11.0], "prec": [0.2, 40.0], "wind": [12.0, 5.0]}}
    p = point_stats(by_model, 2, CFG)
    assert p["tmin"]["mean"] == [1.5, 2.0] and p["tmin"]["spread"] == [1.0, None] and p["tmin"]["acc"] == ["high", None]
    assert p["tmax"]["acc"] == ["medium", "high"] and p["prec"]["acc"] == ["high", "low"] and p["wind"]["acc"] == ["high", "low"]
    assert p["prec"]["mean"] == [0.1, 22.5] and p["tmin"]["m"]["b"] == [2.0, None]
    assert "cloud" not in p                                            # runs fetched before cloud was added: four variables
    for m, c in (("a", [10.0, 80.0]), ("b", [25.0, 30.0])):
        by_model[m]["cloud"] = c
    p = point_stats(by_model, 2, CFG)
    assert p["cloud"]["mean"] == [17.5, 55.0] and p["cloud"]["acc"] == ["high", "low"]
    by_model["b"].pop("cloud")
    assert "cloud" not in point_stats(by_model, 2, CFG)                # one model without it: not compared


def test_area():
    assert area_class({"high": 3, "medium": 1, "low": 0}, CFG) == (0.88, "high")
    assert area_class({"high": 1, "medium": 1, "low": 1}, CFG) == (0.5, "medium")
    assert area_class({"high": 0, "medium": 1, "low": 2}, CFG) == (0.17, "low")
    assert area_class({"high": 0, "medium": 0, "low": 0}, CFG) == (None, None)
    mk = lambda a, b: point_stats({"a": {v: [a] for v in ("tmin", "tmax", "prec", "wind")},
                                   "b": {v: [b] for v in ("tmin", "tmax", "prec", "wind")}}, 1, CFG)
    s = area_stats({"x": mk(0.0, 1.0), "y": mk(10.0, 15.0), "z": mk(4.0, None)}, 0, CFG)
    t = s["tmax"]
    assert t["mean"] == 5.7 and t["models"] == {"a": 4.7, "b": 8.0}
    assert t["min"] == {"value": 0.5, "point": "x"} and t["max"] == {"value": 12.5, "point": "y"}
    assert t["spread_median"] == 3.0 and t["spread_max"] == {"value": 5.0, "point": "y"}
    assert t["agreement"] == {"high": 1, "medium": 0, "low": 1, "none": 1, "index": 0.5, "class": "medium"}
    assert s["prec"]["wet_share"] == {"a": 0.67, "b": 1.0} and "wet_share" not in t


def test_grids():
    bbox = {"lat_min": 36.0, "lat_max": 47.5, "lon_min": 6.0, "lon_max": 19.0}
    target = common_grid(bbox, 0.25)
    assert (target["nlat"], target["nlon"]) == (47, 53) and target["nlat"] * target["nlon"] == 2491
    coarse = {"lat0": 35.5, "lon0": 5.5, "step_deg": 0.25, "nlat": 51, "nlon": 57}
    a = np.arange(51 * 57, dtype=float).reshape(51, 57)
    assert np.array_equal(to_common(coarse, a, target), a[2:-2, 2:-2])  # same step: the nodes, without the margin
    fine = {"lat0": 35.5, "lon0": 5.5, "step_deg": 0.0625, "nlat": 201, "nlon": 225}
    lat = 35.5 + 0.0625 * np.arange(201)[:, None]
    lon = 5.5 + 0.0625 * np.arange(225)[None, :]
    lin = 2 * lat + 3 * lon                                             # the area mean of a linear field is its centre value
    out = to_common(fine, lin, target)
    assert out.shape == (47, 53) and abs(out[0, 0] - (2 * 36.0 + 3 * 6.0)) < 1e-9 and abs(out[-1, -1] - (2 * 47.5 + 3 * 19.0)) < 1e-9
    assert to_common(fine, np.stack([lin, lin + 1])[None], target).shape == (1, 2, 47, 53)
    hole = lin.copy()
    hole[8, 8] = np.nan                                                 # one missing fine node: the mean uses the others
    assert not np.isnan(to_common(fine, hole, target)[0, 0])
    hole[6:11, 6:11] = np.nan                                           # the whole cell missing: missing
    assert np.isnan(to_common(fine, hole, target)[0, 0])
    try:
        to_common({"lat0": 36.0, "lon0": 6.0, "step_deg": 0.25, "nlat": 40, "nlon": 53}, np.zeros((40, 53)), target)
        raise AssertionError("a grid that does not cover the box must be refused")
    except ValueError:
        pass
    m, s = combine([np.array([1.0, 2.0, np.nan, np.nan]), np.array([3.0, np.nan, np.nan, 1.0]), np.array([5.0, 6.0, np.nan, 2.0])])
    assert m[0] == 3.0 and m[1] == 4.0 and np.isnan(m[2]) and m[3] == 1.5
    assert s[0] == 4.0 and s[1] == 4.0 and np.isnan(s[2]) and s[3] == 1.0


def test_grid_agreement():
    """The class of a cell must be the class agreement() gives for the same values, for every variable."""
    rng = np.random.default_rng(7)
    for var, top in (("tmin", 12), ("tmax", 12), ("wind", 60), ("cloud", 100), ("prec", 45)):
        stack = np.round(rng.uniform(0, top, size=(3, 40, 5)), 1)
        if var == "prec":
            stack[:, :10] = np.round(rng.uniform(0, 2.5, size=(3, 10, 5)), 1)  # many cases around the dry bound
        stack[2, 0, :] = np.nan                                               # two models left
        stack[1:, 1, :] = np.nan                                              # one model left: nothing to compare
        got = grid_agreement(var, stack, CFG)
        for j in range(40):
            for i in range(5):
                _, c = agreement(var, [None if np.isnan(x) else float(x) for x in stack[:, j, i]], CFG)
                assert (np.isnan(got[j, i]) and c is None) or got[j, i] == SCORE[c], (var, stack[:, j, i], got[j, i], c)


def test_directions():
    """Directions are angles: 350 and 10 degrees are 20 degrees apart and their mean is north, not south."""
    assert round(circular_mean([350, 10]), 1) % 360 == 0.0 and round(circular_mean([80, 100]), 1) == 90.0
    assert circular_spread([350, 10]) == 20 and circular_spread([10, 20, 350]) == 30 and circular_spread([0, 120, 240]) == 240
    assert agreement("wdir", [350.0, 10.0], CFG) == (20.0, None)        # a spread, never an agreement class
    assert agreement("wdir", [350.0, None], CFG) == (None, None)
    by_model = {"a": {"wind": [10.0], "wdir": [350.0]}, "b": {"wind": [12.0], "wdir": [10.0]}}
    p = point_stats(by_model, 1, CFG, ["wind", "wdir"])
    assert p["wdir"]["mean"] == [0.0] and p["wdir"]["spread"] == [20.0] and p["wdir"]["acc"] == [None]
    assert "wdir" not in area_stats({"x": p}, 0, CFG, ["wind", "wdir"])   # no mean direction over an area
    mean, spread = combine_direction([np.array([[350.0, 10.0, np.nan]]), np.array([[10.0, 20.0, np.nan]]), np.array([[0.0, 350.0, 5.0]])])
    assert mean[0, 0] == 0.0 and spread[0, 0] == 20 and abs(mean[0, 1] - 6.7) < 0.05 and spread[0, 1] == 30
    assert mean[0, 2] == 5.0 and np.isnan(spread[0, 2])                 # one model: a direction but no spread
    assert np.isnan(grid_agreement("wdir", np.zeros((3, 2, 2)), CFG)).all()
    fine = {"lat0": 35.5, "lon0": 5.5, "step_deg": 0.0625, "nlat": 201, "nlon": 225}
    target = common_grid({"lat_min": 36.0, "lat_max": 47.5, "lon_min": 6.0, "lon_max": 19.0}, 0.25)
    d = np.where(np.arange(225)[None, :] % 2 == 0, 350.0, 10.0) * np.ones((201, 1))   # alternating 350 and 10: mean is north
    out = to_common_direction(fine, d, target)
    assert out.shape == (47, 53) and (np.minimum(out, 360 - out) < 0.2).all()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
