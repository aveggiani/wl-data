"""Pure functions: from the values of several models to agreement statistics, for points, areas and grids. No I/O here.

The index is "agreement between models", never a probability and never "reliability" (constraint 6): it only says
how far apart the models are. Thresholds come from config/accordo.json and are provisional until verification.
"""
import numpy as np

from aggregate import DIRECTIONS, VARIABLES

CLASSES = ("high", "medium", "low")
SCORE = {"high": 1.0, "medium": 0.5, "low": 0.0}
r1 = lambda x: None if x is None else round(float(x), 1)


def prec_class(mm, bounds):
    """Index of the rain class: 0 below the first bound (dry), then one class per bound."""
    return sum(1 for b in bounds if mm >= b)


def circular_mean(values):
    """Mean direction of a list of angles in degrees (0-360)."""
    a = np.radians(values)
    return float(np.degrees(np.arctan2(np.sin(a).mean(), np.cos(a).mean())) % 360)


def circular_spread(values):
    """Width in degrees of the smallest arc that contains every direction (0-180 for two values, up to 360)."""
    s = sorted(v % 360 for v in values)
    gaps = [b - a for a, b in zip(s, s[1:])] + [s[0] + 360 - s[-1]]
    return 360 - max(gaps)


def agreement(var, values, cfg):
    """values: what the models give for one variable, place and day. Returns (spread, class).
    Spread is max - min. With fewer than two values there is nothing to compare: (None, None)."""
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return None, None
    if var in DIRECTIONS:  # shown, not compared: there is no agreement class for a direction
        return round(circular_spread(vals), 1), None
    spread = round(max(vals) - min(vals), 1)
    if var == "prec":
        p = cfg["prec"]
        span = max(prec_class(v, p["class_bounds_mm"]) for v in vals) - min(prec_class(v, p["class_bounds_mm"]) for v in vals)
        if span == 0 or spread <= p["high_if_spread_mm"]:
            return spread, "high"
        return spread, "medium" if span == 1 else "low"
    t = cfg["spread"][var]
    return spread, "high" if spread <= t["high"] else "medium" if spread <= t["medium"] else "low"


def point_stats(by_model, n_days, cfg, variables=None):
    """by_model: {model: {var: [value per day]}} for one point. Returns {var: {m, mean, spread, acc}}.
    variables: which ones to compute; by default those every model has."""
    variables = variables or [v for v in VARIABLES if all(v in m for m in by_model.values())]
    out = {}
    for var in variables:
        mean, spread, acc = [], [], []
        for d in range(n_days):
            vals = [by_model[m][var][d] for m in by_model]
            good = [v for v in vals if v is not None]
            s, c = agreement(var, vals, cfg)
            if var in DIRECTIONS:
                mean.append(r1(round(circular_mean(good), 1) % 360) if good else None)
            else:
                mean.append(r1(sum(good) / len(good)) if good else None)
            spread.append(s)
            acc.append(c)
        out[var] = dict(m={m: [by_model[m][var][d] for d in range(n_days)] for m in by_model}, mean=mean, spread=spread, acc=acc)
    return out


def area_class(counts, cfg):
    """Index of an area: mean score of its points (high 1, medium 0.5, low 0). Returns (index, class)."""
    n = sum(counts[c] for c in CLASSES)
    if not n:
        return None, None
    idx = round(sum(SCORE[c] * counts[c] for c in CLASSES) / n, 2)
    a = cfg["area_index"]
    return idx, "high" if idx >= a["high"] else "medium" if idx >= a["medium"] else "low"


def area_stats(points, day, cfg, variables=None):
    """points: {point id: point_stats result}; day: index. Returns {var: summary} for that group of points and day."""
    out = {}
    variables = variables or [v for v in VARIABLES if all(v in p for p in points.values())]
    for var in variables:
        if var in DIRECTIONS:  # a mean direction over an area says nothing
            continue
        rows = [(pid, p[var]) for pid, p in sorted(points.items())]
        means = [(v["mean"][day], pid) for pid, v in rows if v["mean"][day] is not None]
        spreads = [(v["spread"][day], pid) for pid, v in rows if v["spread"][day] is not None]
        counts = {c: sum(1 for _, v in rows if v["acc"][day] == c) for c in CLASSES}
        counts["none"] = sum(1 for _, v in rows if v["acc"][day] is None)
        idx, cls = area_class(counts, cfg)
        models = {}
        for m in rows[0][1]["m"] if rows else []:
            vals = [v["m"][m][day] for _, v in rows if v["m"][m][day] is not None]
            models[m] = r1(sum(vals) / len(vals)) if vals else None
        pick = lambda seq, fn: None if not seq else (lambda t: dict(value=t[0], point=t[1]))(fn(seq, key=lambda t: (t[0], t[1])))
        e = dict(mean=r1(sum(v for v, _ in means) / len(means)) if means else None, models=models,
                 min=pick(means, min), max=pick(means, max),
                 spread_median=r1(float(np.median([s for s, _ in spreads]))) if spreads else None,
                 spread_max=pick(spreads, max), agreement=dict(counts, index=idx, **{"class": cls}))
        if var == "prec":
            wet = cfg["prec"]["class_bounds_mm"][0]
            e["wet_share"] = {}
            for m in models:
                vals = [v["m"][m][day] for _, v in rows if v["m"][m][day] is not None]
                e["wet_share"][m] = round(sum(1 for x in vals if x >= wet) / len(vals), 2) if vals else None
        out[var] = e
    return out


def common_grid(bbox, step):
    """Definition of the common grid: nodes on the bounding box, no margin."""
    n = lambda a, b: int(round((b - a) / step)) + 1
    return dict(lat0=bbox["lat_min"], lon0=bbox["lon_min"], step_deg=step,
                nlat=n(bbox["lat_min"], bbox["lat_max"]), nlon=n(bbox["lon_min"], bbox["lon_max"]))


def _weights(start, step, n, target0, target_step, target_n):
    """Matrix [target node, source node]: area weights of the source nodes inside the cell of each target node."""
    ratio = target_step / step
    k = int(round(ratio))
    if abs(ratio - k) > 1e-6 or (k > 1 and k % 2):
        raise ValueError(f"grid step {step} does not divide the common step {target_step} by an even factor")
    w = np.zeros((target_n, n))
    for t in range(target_n):
        c = (target0 + t * target_step - start) / step
        ci = int(round(c))
        if abs(c - ci) > 1e-6:
            raise ValueError("the nodes of the common grid are not nodes of the model grid")
        h = k // 2
        if ci - h < 0 or ci + h >= n:
            raise ValueError("the model grid does not cover the common grid")
        if h == 0:
            w[t, ci] = 1.0
        else:
            w[t, ci - h:ci + h + 1] = [0.5] + [1.0] * (2 * h - 1) + [0.5]  # edge nodes are shared with the next cell
    return w


def to_common(grid, values, target):
    """Bring a model grid [..., lat, lon] to the common grid. Same step: the nodes are taken as they are.
    Finer step (ICON-EU): area mean of the fine nodes inside each common cell, ignoring missing values."""
    wlat = _weights(grid["lat0"], grid["step_deg"], grid["nlat"], target["lat0"], target["step_deg"], target["nlat"])
    wlon = _weights(grid["lon0"], grid["step_deg"], grid["nlon"], target["lon0"], target["step_deg"], target["nlon"])
    valid = ~np.isnan(values)
    num = np.einsum("jl,...lm,im->...ji", wlat, np.where(valid, values, 0.0), wlon)
    den = np.einsum("jl,...lm,im->...ji", wlat, valid.astype(float), wlon)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


def grid_agreement(var, stack, cfg):
    """Agreement class of every cell, with the same rule as agreement() for the points.
    stack: array [model, ...] on the common grid. Returns an array of scores (high 1, medium 0.5, low 0),
    missing where fewer than two models have a value."""
    if var in DIRECTIONS:
        return np.full(stack.shape[1:], np.nan)
    n = (~np.isnan(stack)).sum(axis=0)
    hi = np.where(np.isnan(stack), -np.inf, stack).max(axis=0)
    lo = np.where(np.isnan(stack), np.inf, stack).min(axis=0)
    with np.errstate(invalid="ignore"):
        spread = np.round(hi - lo, 1)  # as for the points: the spread is compared after rounding to tenths
        if var == "prec":
            p = cfg["prec"]
            cls = sum((stack >= b).astype(float) for b in p["class_bounds_mm"])  # NaN compares false: masked below
            span = np.where(np.isnan(stack), -np.inf, cls).max(axis=0) - np.where(np.isnan(stack), np.inf, cls).min(axis=0)
            score = np.where((span == 0) | (spread <= p["high_if_spread_mm"]), SCORE["high"], np.where(span == 1, SCORE["medium"], SCORE["low"]))
        else:
            t = cfg["spread"][var]
            score = np.where(spread <= t["high"], SCORE["high"], np.where(spread <= t["medium"], SCORE["medium"], SCORE["low"]))
    return np.where(n >= 2, score, np.nan)


def combine(grids):
    """grids: list of arrays on the common grid, one per model. Returns (mean, spread = max - min).
    Where fewer than two models have a value the spread is missing."""
    stack = np.stack(grids)
    n = (~np.isnan(stack)).sum(axis=0)
    filled = np.where(np.isnan(stack), 0.0, stack)
    mean = np.where(n >= 1, filled.sum(axis=0) / np.maximum(n, 1), np.nan)
    hi = np.where(np.isnan(stack), -np.inf, stack).max(axis=0)
    lo = np.where(np.isnan(stack), np.inf, stack).min(axis=0)
    return mean, np.where(n >= 2, hi - lo, np.nan)


def to_common_direction(grid, degrees, target):
    """to_common for a field of directions: the two components are brought to the common grid, never the angle."""
    a = np.radians(degrees)
    s, c = to_common(grid, np.sin(a), target), to_common(grid, np.cos(a), target)
    return np.round(np.degrees(np.arctan2(s, c)) % 360, 1) % 360


def combine_direction(grids):
    """combine for directions: circular mean of the models and width of the smallest arc that holds them all."""
    stack = np.stack(grids)
    a = np.radians(stack)
    n = (~np.isnan(stack)).sum(axis=0)
    with np.errstate(invalid="ignore"):
        mean = np.round(np.degrees(np.arctan2(np.nansum(np.sin(a), axis=0), np.nansum(np.cos(a), axis=0))) % 360, 1) % 360
    s = np.sort(np.where(np.isnan(stack), np.inf, stack % 360), axis=0)        # missing models at the end
    first = s[0]
    last = np.where(np.isinf(s), -np.inf, s).max(axis=0)
    with np.errstate(invalid="ignore"):
        gaps = np.where(np.isinf(s[1:]), -np.inf, s[1:] - s[:-1])                # gaps between neighbours
    biggest = np.maximum(gaps.max(axis=0) if len(s) > 1 else -np.inf, first + 360 - last)
    return np.where(n >= 1, mean, np.nan), np.where(n >= 2, 360 - biggest, np.nan)
