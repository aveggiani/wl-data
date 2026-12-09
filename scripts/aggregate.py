"""Pure functions: from model fields to daily values (UTC days) and from grids to point values. No I/O here."""
from datetime import datetime, timedelta

import numpy as np

VARIABLES = ("tmin", "tmax", "prec", "wind", "cloud", "wdir")  # order of the layers in the stored grids
BASE_VARIABLES = VARIABLES[:4]  # in every archived run; cloud and wdir only in runs fetched after they were added (2026-12)
DIRECTIONS = ("wdir",)  # angles in degrees: never averaged or subtracted as plain numbers (see stats.py)
CLOUD_HOURS = (3, 6, 9, 12, 15, 18, 21, 24)  # hours after 00 UTC of the instants averaged into the daily cloud cover (decision 2026-12-09: whole day)
KELVIN = 273.15


def full_days(run, last_step_h):
    """UTC days fully covered by a run. run: 'YYYYMMDD_HH'. Returns [(offset_h of 00 UTC, 'YYYY-MM-DD'), ...]."""
    t0 = datetime.strptime(run, "%Y%m%d_%H")
    first = t0 if t0.hour == 0 else (t0 + timedelta(days=1)).replace(hour=0)
    days = []
    while True:
        h0 = int((first - t0).total_seconds() // 3600)
        if h0 + 24 > last_step_h:
            return days
        days.append((h0, first.date().isoformat()))
        first += timedelta(days=1)


def needed_steps(source, run):
    """Which steps to download for each field role: only what the daily values need."""
    st = source["steps_h"]
    steps = list(range(st["from"], st["to"] + 1, st["every"]))
    days = full_days(run, st["to"])
    if not days:
        return {}, days
    lo, hi = days[0][0], days[-1][0] + 24
    out = {}
    for role, f in source["fields"].items():
        if role == "prec":  # accumulated from run start: only the day boundaries are needed
            out[role] = sorted({h0 for h0, _ in days if h0 > 0} | {h0 + 24 for h0, _ in days})
        elif role == "cloud":  # the instants of the day, 3-hourly
            out[role] = [h0 + h for h0, _ in days for h in CLOUD_HOURS]
        else:
            every = f.get("every_h", st["every"])
            out[role] = [s for s in steps if lo < s <= hi and s % every == 0]
    return out, days


def covered_hours(windows, h0):
    """Hours of the day (h0, h0+24] covered by a list of (start, end) windows."""
    hours = set()
    for a, b in windows:
        hours.update(range(max(a, h0), min(b, h0 + 24)))
    return len(hours)


def daily_fields(fields, days, prec_to_mm, cloud_to_percent=1.0):
    """fields: {(role, start_h, end_h): 2D array in model units}. Returns ({var: [2D array per day]}, problems).
    A day with incomplete input for a variable gets an array of NaN and an entry in problems."""
    shape = next(iter(fields.values())).shape
    nan = lambda: np.full(shape, np.nan)
    out, problems = {v: [] for v in VARIABLES}, []
    for h0, day in days:
        h1 = h0 + 24
        for var, role, fn in (("tmin", "tmin", np.min), ("tmax", "tmax", np.max)):
            sel = [(a, b, v) for (r, a, b), v in fields.items() if r == role and a >= h0 and b <= h1 and b > a]
            if covered_hours([(a, b) for a, b, _ in sel], h0) == 24:
                out[var].append(fn([v for _, _, v in sel], axis=0) - KELVIN)
            else:
                out[var].append(nan())
                problems.append(f"{day} {var}: windows do not cover the whole day")
        acc = {b: v for (r, a, b), v in fields.items() if r == "prec" and a == 0}
        start = np.zeros(shape) if h0 == 0 else acc.get(h0)
        if start is not None and h1 in acc:
            out["prec"].append(np.clip((acc[h1] - start) * prec_to_mm, 0, None))
        else:
            out["prec"].append(nan())
            problems.append(f"{day} prec: accumulation missing at a day boundary")
        u = {b: v for (r, a, b), v in fields.items() if r == "wind_u" and h0 < b <= h1}
        uv = [(u[h], v) for (r, a, h), v in sorted(((k, x) for k, x in fields.items() if k[0] == "wind_v"), key=lambda t: t[0]) if h in u]
        w = [np.hypot(a, b) for a, b in uv]
        if len(w) >= 8:  # 3-hourly instants: 8 per day
            out["wind"].append(np.max(w, axis=0) * 3.6)
            # direction the wind blows from at the instant of the maximum, in each cell (0 = north, 90 = east)
            k = np.argmax(w, axis=0)[None]
            um, vm = np.take_along_axis(np.stack([a for a, _ in uv]), k, 0)[0], np.take_along_axis(np.stack([b for _, b in uv]), k, 0)[0]
            out["wdir"].append(np.round(np.degrees(np.arctan2(-um, -vm)) % 360, 1) % 360)  # tenths, and 360.0 becomes 0.0
        else:
            out["wind"].append(nan())
            out["wdir"].append(nan())
            problems.append(f"{day} wind: only {len(w)} of 8 instants")
        # instants only (start == end): GFS also carries an average over the last hours under the same name
        c = [v for (r, a, b), v in fields.items() if r == "cloud" and a == b and b - h0 in CLOUD_HOURS]
        if len(c) == len(CLOUD_HOURS):
            out["cloud"].append(np.clip(np.mean(c, axis=0) * cloud_to_percent, 0, 100))
        else:
            out["cloud"].append(nan())
            problems.append(f"{day} cloud: only {len(c)} of {len(CLOUD_HOURS)} instants")
    return out, problems


def pick_cells(grid, height, land, lat, lon, elevation):
    """Returns (nearest cell, chosen cell) as (j, i). Chosen: among the 4 surrounding cells, the land cell whose
    height is closest to the point; the nearest cell when none of the four is land."""
    fj, fi = (lat - grid["lat0"]) / grid["step_deg"], (lon - grid["lon0"]) / grid["step_deg"]
    j0, i0 = int(np.floor(fj)), int(np.floor(fi))
    if not (0 <= j0 < grid["nlat"] - 1 and 0 <= i0 < grid["nlon"] - 1):
        raise ValueError("point outside the stored grid")
    cand = [(j, i) for j in (j0, j0 + 1) for i in (i0, i0 + 1)]
    k = np.cos(np.radians(lat))
    dist2 = lambda c: (c[0] - fj) ** 2 + ((c[1] - fi) * k) ** 2
    nearest = min(cand, key=dist2)
    land_cells = [c for c in cand if land[c] >= 0.5]
    chosen = min(land_cells, key=lambda c: (abs(height[c] - elevation), dist2(c))) if land_cells else nearest
    return nearest, chosen


def cell_info(grid, height, land, cell, lat, lon):
    clat, clon = grid["lat0"] + cell[0] * grid["step_deg"], grid["lon0"] + cell[1] * grid["step_deg"]
    km = 111.195 * float(np.hypot(clat - lat, (clon - lon) * np.cos(np.radians(lat))))
    return dict(lat=round(clat, 4), lon=round(clon, 4), height_m=int(round(float(height[cell]))),
                land=round(float(land[cell]), 3), distance_km=round(km, 1))


def point_values(daily, cell, dz_m=0.0, lapse_c_per_km=0.0):
    """Values of one cell for every variable and day. dz_m = cell height - point height: temperatures are moved
    to the point height with the lapse rate; rain and wind are not corrected."""
    out = {}
    for var in VARIABLES:
        shift = lapse_c_per_km * dz_m / 1000 if var in ("tmin", "tmax") else 0.0
        # rounded as the stored grids are (numpy rounding of tenths), so a raw point value always equals its grid cell:
        # Python's round() can differ by 0.1 on ties, which the means of eight instants produce often
        out[var] = [None if np.isnan(a[cell]) else round(float(np.round((float(a[cell]) + shift) * 10)) / 10, 1) for a in daily[var]]
    return out
