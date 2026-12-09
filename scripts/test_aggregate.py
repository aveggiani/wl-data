"""Tests for aggregate.py. Run: python scripts/test_aggregate.py"""
import numpy as np

from aggregate import covered_hours, daily_fields, full_days, needed_steps, pick_cells, point_values

K = 273.15
one = lambda v: np.full((2, 2), float(v))


def test_full_days():
    assert full_days("20261202_12", 120) == [(12, "2026-12-03"), (36, "2026-12-04"), (60, "2026-12-05"), (84, "2026-12-06")]
    assert [d for _, d in full_days("20261203_00", 120)] == ["2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07"]
    assert full_days("20261203_00", 12) == []


def test_needed_steps():
    src = {"steps_h": {"from": 3, "to": 120, "every": 3},
           "fields": {"tmax": {"every_h": 6}, "prec": {}, "wind_u": {}, "cloud": {}}}
    need, days = needed_steps(src, "20261202_12")
    assert need["prec"] == [12, 36, 60, 84, 108]
    assert need["tmax"][0] == 18 and need["tmax"][-1] == 108 and all(s % 6 == 0 for s in need["tmax"])
    assert need["wind_u"][0] == 15 and need["wind_u"][-1] == 108 and len(need["wind_u"]) == 32
    assert need["cloud"] == need["wind_u"]  # the same 3-hourly instants as the wind: 8 per full day
    need0, _ = needed_steps(src, "20261203_00")
    assert need0["prec"] == [24, 48, 72, 96, 120]  # the first boundary is the run start itself


def test_coverage():
    assert covered_hours([(12, 18), (18, 24), (24, 30), (30, 36)], 12) == 24
    assert covered_hours([(12, 15), (12, 18), (18, 21), (18, 24), (24, 30), (30, 36)], 12) == 24  # GFS style, overlapping
    assert covered_hours([(12, 18), (24, 30), (30, 36)], 12) == 18


def test_daily():
    days = [(12, "2026-12-03")]
    f = {}
    for a in range(12, 36, 3):
        f[("tmax", a, a + 3)] = one(K + a)       # warmest window is the last one: 33
        f[("tmin", a, a + 3)] = one(K - a)       # coldest window is the last one: -33
        f[("wind_u", a + 3, a + 3)] = one(3)
        f[("wind_v", a + 3, a + 3)] = one(4)     # speed 5 m/s = 18 km/h
        f[("cloud", a + 3, a + 3)] = one(0.9 if a + 3 <= 24 else 0.5)   # four instants at 0.9, four at 0.5: mean 0.7
        f[("cloud", a, a + 3)] = one(0.1)        # an average over the window (GFS style): must be ignored
    f[("prec", 0, 12)] = one(0.002)
    f[("prec", 0, 36)] = one(0.0105)             # metres: 8.5 mm in the day
    f[("prec", 24, 36)] = one(99)                # a bucket record, not from run start: must be ignored
    d, problems = daily_fields(f, days, 1000, 100)
    assert problems == [], problems
    assert abs(d["tmax"][0][0, 0] - 33) < 1e-6 and abs(d["tmin"][0][0, 0] + 33) < 1e-6
    assert abs(d["prec"][0][0, 0] - 8.5) < 1e-6 and abs(d["wind"][0][0, 0] - 18) < 1e-6
    assert abs(d["cloud"][0][0, 0] - 70) < 1e-6
    assert abs(d["wdir"][0][0, 0] - 216.9) < 1e-6    # u = 3, v = 4: the wind blows towards north-east, so from south-west
    del f[("tmax", 21, 24)], f[("prec", 0, 36)], f[("wind_v", 24, 24)]
    d, problems = daily_fields(f, days, 1000)
    assert len(problems) == 3 and np.isnan(d["tmax"][0]).all() and np.isnan(d["prec"][0]).all() and np.isnan(d["wind"][0]).all()
    assert not np.isnan(d["tmin"][0]).any()


def test_points():
    grid = dict(lat0=38.0, lon0=13.0, step_deg=0.25, nlat=3, nlon=3)
    height = np.array([[0, 5, 0], [600, 350, 0], [0, 0, 0]], dtype=float)
    land = np.array([[0.0, 0.2, 0], [1.0, 1.0, 0], [0, 0, 0]])
    near, best = pick_cells(grid, height, land, 38.05, 13.05, 14)   # nearest is sea; land cells are at 600 and 350 m
    assert near == (0, 0) and best == (1, 1)
    land[:] = 0
    assert pick_cells(grid, height, land, 38.05, 13.05, 14) == ((0, 0), (0, 0))  # no land: fall back to nearest
    daily = {v: [np.array([[1.0, 2.0], [3.0, np.nan]])] for v in ("tmin", "tmax", "prec", "wind", "cloud", "wdir")}
    v = point_values(daily, (0, 1), dz_m=1000, lapse_c_per_km=6.5)
    assert v["tmax"] == [8.5] and v["prec"] == [2.0] and v["wind"] == [2.0]   # only temperature is corrected
    assert point_values(daily, (1, 1))["tmin"] == [None]


def test_native():
    import native
    # a tiny "native grid": 6 cells with their own centres
    lat = np.array([38.00, 38.00, 38.10, 38.10, 38.20, 39.00])
    lon = np.array([13.00, 13.10, 13.00, 13.10, 13.05, 14.00])
    height = np.array([0.0, 5.0, 600.0, 350.0, 20.0, 0.0])
    land = np.array([0.0, 0.2, 1.0, 1.0, 1.0, 1.0])
    near, best = native.pick_cells(lat, lon, height, land, 38.02, 13.02, 14)
    assert near == 0 and best == 3, (near, best)   # nearest is sea; the 4 nearest are 0-3: land cells at 600 and 350 m, the lower wins
    assert native.pick_cells(lat, lon, height, np.zeros(6), 38.02, 13.02, 14) == (0, 0)   # no land: nearest
    box = dict(lat_min=38.0, lat_max=38.2, lon_min=13.0, lon_max=13.1)
    assert list(native.select_cells(lat, lon, box)) == [0, 1, 2, 3, 4]     # cell 5 is far outside
    grid = native.target_grid(box, 0.1)
    assert (grid["nlat"], grid["nlon"]) == (3, 2)
    m = native.nearest_map(lat[:5], lon[:5], grid)
    assert list(m) == [0, 1, 2, 3, 4, 4], list(m)        # last row (38.2): both nodes are nearest to cell 4
    reg = native.to_regular(np.array([10.0, 11, 12, 13, 14]), m, grid)
    assert reg.shape == (3, 2) and reg[0, 1] == 11 and reg[2, 0] == 14
    info = native.cell_info(lat, lon, height, land, 2, 38.02, 13.02)
    assert info["height_m"] == 600 and 8 < info["distance_km"] < 10


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
