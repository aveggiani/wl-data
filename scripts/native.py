"""Models published on their native unstructured grid (DWD ICON since December 2026): a list of cells, each with
its own centre, instead of rows and columns. This module keeps the cells that fall in our box, resamples fields
to a regular grid for the maps (nearest cell) and picks cells for the points. No I/O except the .npz file."""
import numpy as np

EXTRA_DEG = 0.15  # cells are kept a little beyond the storage box, so border nodes still have a near cell
KM_PER_DEG = 111.195


def target_grid(box, step):
    return dict(lat0=box["lat_min"], lon0=box["lon_min"], step_deg=step,
                nlat=int(round((box["lat_max"] - box["lat_min"]) / step)) + 1,
                nlon=int(round((box["lon_max"] - box["lon_min"]) / step)) + 1)


def select_cells(clat, clon, box):
    """Indices (in the full model grid) of the cells inside the storage box plus a small margin."""
    m = ((clat >= box["lat_min"] - EXTRA_DEG) & (clat <= box["lat_max"] + EXTRA_DEG)
         & (clon >= box["lon_min"] - EXTRA_DEG) & (clon <= box["lon_max"] + EXTRA_DEG))
    return np.where(m)[0].astype(np.int32)


def nearest_map(lat, lon, grid, chunk=400):
    """For every node of the regular grid (row-major, south to north), the position of the nearest cell."""
    glat = grid["lat0"] + np.arange(grid["nlat"]) * grid["step_deg"]
    glon = grid["lon0"] + np.arange(grid["nlon"]) * grid["step_deg"]
    nodes_lat = np.repeat(glat, grid["nlon"])
    nodes_lon = np.tile(glon, grid["nlat"])
    out = np.empty(len(nodes_lat), dtype=np.int32)
    lat32, lon32 = lat.astype(np.float32), lon.astype(np.float32)
    for a in range(0, len(nodes_lat), chunk):
        la, lo = nodes_lat[a:a + chunk, None].astype(np.float32), nodes_lon[a:a + chunk, None].astype(np.float32)
        k = np.cos(np.radians(la))
        out[a:a + chunk] = np.argmin((lat32[None, :] - la) ** 2 + ((lon32[None, :] - lo) * k) ** 2, axis=1)
    return out


def to_regular(values, node_map, grid):
    """Resample a field given on the selected cells to the regular grid: each node takes its nearest cell."""
    return values[node_map].reshape(grid["nlat"], grid["nlon"])


def pick_cells(lat, lon, height, land, plat, plon, elevation, k=4):
    """Returns (nearest cell, chosen cell) as positions in the selected cells. Chosen: among the k nearest cells,
    the land cell whose height is closest to the point; the nearest cell when none of them is land."""
    d2 = (lat - plat) ** 2 + ((lon - plon) * np.cos(np.radians(plat))) ** 2
    cand = np.argpartition(d2, k)[:k]
    cand = cand[np.argsort(d2[cand])]
    nearest = int(cand[0])
    land_c = [int(c) for c in cand if land[c] >= 0.5]
    chosen = min(land_c, key=lambda c: (abs(height[c] - elevation), d2[c])) if land_c else nearest
    return nearest, chosen


def cell_info(lat, lon, height, land, cell, plat, plon):
    km = KM_PER_DEG * float(np.hypot(lat[cell] - plat, (lon[cell] - plon) * np.cos(np.radians(plat))))
    return dict(lat=round(float(lat[cell]), 4), lon=round(float(lon[cell]), 4), height_m=int(round(float(height[cell]))),
                land=round(float(land[cell]), 3), distance_km=round(km, 1))


def save(path, **arrays):
    np.savez_compressed(path, **arrays)


def load(path):
    with np.load(path) as z:
        return {k: z[k] for k in z.files}
