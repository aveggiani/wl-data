"""The daily rain map of the Civil Protection Department (product CUM24 of the Radar-DPC platform): reading the
GeoTIFF and taking from it the values the project keeps. No dependency besides numpy: the file is a plain tiled
GeoTIFF (little-endian, 32-bit float, deflate), read here with struct and zlib.

What the map is (docs of the platform, read on 17 Dec 2026, and the study in Output\\202612-radar of the owner's PC):
rain accumulated in the 24 hours that end at the time of the file, interpolated by the Department from the rain
gauges of the regional networks, on a regular 0.01 degree grid, in mm. It is not a second measurement next to our
stations: where a station of those networks stands the map repeats it. It is used where there is no station and for
the mean over an area. Licence CC BY-SA 4.0, attribution "Radar-DPC": what is derived from it carries the same licence.
"""
import struct
import zlib

import numpy as np

TYPES = {1: "B", 2: "c", 3: "H", 4: "I", 5: "II", 11: "f", 12: "d", 16: "Q"}  # TIFF field types we may meet


class RainMapError(ValueError):
    pass


def read_geotiff(blob):
    """Returns (values[row, col] north to south as float32 with NaN where there is no data, lon0, lat0, dx, dy):
    lon0, lat0 = outer corner of the top-left cell; dx, dy = cell size in degrees.
    Raises RainMapError when the file is not the kind this reader knows (then nothing is derived from it)."""
    if blob[:4] != b"II*\x00":
        raise RainMapError("not a little-endian classic TIFF")
    off, = struct.unpack_from("<I", blob, 4)
    n, = struct.unpack_from("<H", blob, off)
    tags = {}
    for i in range(n):
        tag, typ, count, raw = struct.unpack_from("<HHI4s", blob, off + 2 + 12 * i)
        if typ not in TYPES:
            continue
        fmt = "<" + (TYPES[typ] * count if typ != 2 else f"{count}s")
        size = struct.calcsize(fmt)
        data = raw[:size] if size <= 4 else blob[struct.unpack("<I", raw)[0]:][:size]
        val = struct.unpack(fmt, data)
        tags[tag] = val[0].rstrip(b"\x00").decode("ascii", "replace") if typ == 2 else val

    def need(t, name):
        if t not in tags:
            raise RainMapError(f"missing tag {name}")
        return tags[t]

    w, h = need(256, "ImageWidth")[0], need(257, "ImageLength")[0]
    if tags.get(258, (0,))[0] != 32 or tags.get(339, (0,))[0] != 3 or tags.get(277, (1,))[0] != 1:
        raise RainMapError("not a single-band 32-bit float image")
    comp, pred = tags.get(259, (1,))[0], tags.get(317, (1,))[0]
    if comp not in (1, 8, 32946) or pred != 1:
        raise RainMapError(f"compression {comp} with predictor {pred} is not supported")
    unpack = (lambda b: b) if comp == 1 else zlib.decompress
    out = np.empty((h, w), dtype="<f4")
    if 322 in tags:  # tiles
        tw, th = tags[322][0], tags[323][0]
        offs, sizes = need(324, "TileOffsets"), need(325, "TileByteCounts")
        across = -(-w // tw)
        for k, (o, s) in enumerate(zip(offs, sizes)):
            tile = np.frombuffer(unpack(blob[o:o + s]), dtype="<f4").reshape(th, tw)
            r, c = (k // across) * th, (k % across) * tw
            out[r:r + th, c:c + tw] = tile[:min(th, h - r), :min(tw, w - c)]
    else:  # strips
        rows = tags.get(278, (h,))[0]
        offs, sizes = need(273, "StripOffsets"), need(279, "StripByteCounts")
        for k, (o, s) in enumerate(zip(offs, sizes)):
            strip = np.frombuffer(unpack(blob[o:o + s]), dtype="<f4").reshape(-1, w)
            out[k * rows:k * rows + strip.shape[0]] = strip
    scale, tie = need(33550, "ModelPixelScale"), need(33922, "ModelTiepoint")
    if tie[0] != 0 or tie[1] != 0:
        raise RainMapError("tiepoint not at the top-left corner")
    values = out.astype(np.float32)
    try:
        nodata = float(tags[42113]) if 42113 in tags else None
    except ValueError:
        nodata = None
    if nodata is not None:
        values[values == nodata] = np.nan
    values[values < 0] = np.nan  # a rain total cannot be negative: whatever the missing-value code is, it is not data
    return values, float(tie[3]), float(tie[4]), float(scale[0]), float(scale[1])


def _box(grid, lon, lat, half):
    """The cells whose centre lies within `half` degrees of the point, lower edge included and upper excluded
    (clipped to the grid), and how many cells the whole box has. Positions are rounded to a millionth of a cell first:
    with a 0.01 degree map and a 0.25 degree box the edges fall exactly on cell centres, and float noise must not
    decide whether a row is in or out."""
    a, lon0, lat0, dx, dy = grid

    def span(lo, hi):  # in units of cells, centres at integer + 0.5
        return int(np.ceil(round(lo - 0.5, 6))), int(np.ceil(round(hi - 0.5, 6))) - 1
    c0, c1 = span((lon - half - lon0) / dx, (lon + half - lon0) / dx)
    r0, r1 = span((lat0 - lat - half) / dy, (lat0 - lat + half) / dy)
    full = (c1 - c0 + 1) * (r1 - r0 + 1)
    return a[max(r0, 0):max(r1 + 1, 0), max(c0, 0):max(c1 + 1, 0)], full


def cell(grid, lon, lat):
    """Value of the cell that holds the point, or None (outside the grid or no data)."""
    a, lon0, lat0, dx, dy = grid
    c, r = int(np.floor((lon - lon0) / dx)), int(np.floor((lat0 - lat) / dy))
    if not (0 <= r < a.shape[0] and 0 <= c < a.shape[1]) or np.isnan(a[r, c]):
        return None
    return round(float(a[r, c]), 1)


def box_mean(grid, lon, lat, half):
    """(mean of the cells with data within `half` degrees, share of the box that has data). Mean None without data."""
    b, full = _box(grid, lon, lat, half)
    ok = int(np.isfinite(b).sum())
    return (round(float(np.nanmean(b)), 1) if ok else None), round(ok / full, 3) if full else 0.0


def common_values(grid, bbox, step, min_cover):
    """Mean on the nodes of the common grid of the editions (rows south to north, like the grids of the editions):
    each node is the mean of the map cells within half a step, None when less than min_cover of them have data."""
    nlat = int(round((bbox["lat_max"] - bbox["lat_min"]) / step)) + 1
    nlon = int(round((bbox["lon_max"] - bbox["lon_min"]) / step)) + 1
    out = []
    for j in range(nlat):
        for i in range(nlon):
            m, cover = box_mean(grid, bbox["lon_min"] + i * step, bbox["lat_min"] + j * step, step / 2)
            out.append(m if cover >= min_cover else None)
    return dict(lat0=bbox["lat_min"], lon0=bbox["lon_min"], step_deg=step, nlat=nlat, nlon=nlon, min_cover=min_cover, values=out)
