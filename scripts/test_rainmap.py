"""Tests of the rain map reader and of the values taken from it (scripts/rainmap.py). Run: python scripts/test_rainmap.py"""
import struct
import zlib

import numpy as np

import rainmap


def geotiff(a, lon0, lat0, step, tile=4, nodata=-9999.0, compress=True):
    """A tiled GeoTIFF like the provider's: little-endian, float32, deflate, tiepoint at the top-left corner."""
    h, w = a.shape
    tiles = []
    for r in range(0, h, tile):
        for c in range(0, w, tile):
            t = np.full((tile, tile), nodata, dtype="<f4")
            part = a[r:r + tile, c:c + tile]
            t[:part.shape[0], :part.shape[1]] = part
            tiles.append(zlib.compress(t.tobytes()) if compress else t.tobytes())
    nod = (repr(nodata) + "\x00").encode()
    entries = [(256, 3, [w]), (257, 3, [h]), (258, 3, [32]), (259, 3, [8 if compress else 1]), (277, 3, [1]), (317, 3, [1]),
               (322, 3, [tile]), (323, 3, [tile]), (324, 4, None), (325, 4, [len(t) for t in tiles]), (339, 3, [3]),
               (33550, 12, [step, step, 0.0]), (33922, 12, [0.0, 0.0, 0.0, lon0, lat0, 0.0]), (42113, 2, nod)]
    head = 8 + 2 + 12 * len(entries) + 4
    blobs, pos = {}, head
    fmt = {3: "H", 4: "I", 12: "d"}

    def pack(typ, val):
        return val if typ == 2 else struct.pack("<" + fmt[typ] * len(val), *val)
    sizes = {tag: (len(val) if typ == 2 else struct.calcsize("<" + fmt[typ] * len(val))) if val is not None else 4 * len(tiles)
             for tag, typ, val in entries}
    offsets = {}
    for tag, typ, val in entries:
        if sizes[tag] > 4:
            offsets[tag] = pos
            pos += sizes[tag]
    tile_off, p = [], pos
    for t in tiles:
        tile_off.append(p)
        p += len(t)
    out = bytearray(b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", len(entries)))
    for tag, typ, val in entries:
        if tag == 324:
            val = tile_off
        data = pack(typ, val)
        count = len(val)
        out += struct.pack("<HHI", tag, typ, count) + (data.ljust(4, b"\x00") if len(data) <= 4 else struct.pack("<I", offsets[tag]))
        if len(data) > 4:
            blobs[offsets[tag]] = data
    out += struct.pack("<I", 0)
    for o in sorted(blobs):
        assert len(out) == o
        out += blobs[o]
    for t in tiles:
        out += t
    return bytes(out)


def main():
    rng = np.random.default_rng(1)
    a = rng.uniform(0, 30, size=(10, 13)).astype("<f4")
    a[0, 0] = -9999.0
    for compress in (True, False):
        g = rainmap.read_geotiff(geotiff(a, 6.0, 47.0, 0.01, compress=compress))
        v, lon0, lat0, dx, dy = g
        assert v.shape == (10, 13) and (lon0, lat0, dx, dy) == (6.0, 47.0, 0.01, 0.01)
        assert np.isnan(v[0, 0]) and np.allclose(v[1:], a[1:]) and np.allclose(v[0, 1:], a[0, 1:])
    # the cell that holds a point: row 0 is the northernmost, cell (r, c) spans lat0-(r+1)dy..lat0-r dy
    assert rainmap.cell(g, 6.005, 46.975) == round(float(a[2, 0]), 1)
    assert rainmap.cell(g, 6.125, 46.905) == round(float(a[9, 12]), 1)
    assert rainmap.cell(g, 6.005, 46.995) is None            # no data
    assert rainmap.cell(g, 5.99, 46.95) is None and rainmap.cell(g, 6.05, 47.01) is None   # outside
    # box mean: cells whose centre is within the half width; centres are at lon0 + (c + 0.5) dx
    m, cover = rainmap.box_mean(g, 6.065, 46.955, 0.011)   # centres 6.055, 6.065, 6.075 and 46.965, 46.955, 46.945
    assert cover == 1.0 and m == round(float(a[3:6, 5:8].mean()), 1)
    m, cover = rainmap.box_mean(g, 6.005, 46.995, 0.011)   # corner: 2 x 2 cells inside the grid of 9, one without data
    assert m == round(float(np.mean([a[0, 1], a[1, 0], a[1, 1]])), 1) and cover == round(3 / 9, 3)
    m, cover = rainmap.box_mean(g, 9.0, 40.0, 0.011)
    assert m is None and cover == 0.0
    # common grid: rows south to north, None where too few cells have data
    c = rainmap.common_values(g, dict(lat_min=46.9, lat_max=47.0, lon_min=6.0, lon_max=6.1), 0.05, 0.5)
    assert (c["nlat"], c["nlon"]) == (3, 3) and len(c["values"]) == 9
    # centre node 6.05 E 46.95 N: centres from 6.025 (included) to 6.075 (excluded) = columns 2..6, rows 2..6
    assert c["values"][4] == round(float(a[2:7, 2:7].mean()), 1)
    assert c["values"][0] is None                                               # south-west corner: a quarter inside
    # north edge 6.05 E 47.0 N: rows 0 and 1 of the map are inside (centres 46.995, 46.985), 2 of the 5 rows of the box
    assert c["values"][7] is None and rainmap.box_mean(g, 6.05, 47.0, 0.025) == (round(float(a[0:2, 2:7].mean()), 1), 0.4)
    # the 0.25 degree box on the real grid step: exactly 25 x 25 cells, whatever the float noise
    big = (np.zeros((100, 100), dtype="<f4"), 5.6, 47.58, 0.01, 0.01)
    for lon, lat in ((6.0, 47.0), (6.25, 47.25), (6.0 + 3 * 0.25, 47.0 + 1 * 0.25 - 0.5)):
        assert rainmap._box(big, lon, lat, 0.125)[1] == 625
    for bad in (b"MM\x00*" + b"\x00" * 20, geotiff(a, 6.0, 47.0, 0.01)[:60]):
        try:
            rainmap.read_geotiff(bad)
            raise AssertionError("a broken file was read")
        except (rainmap.RainMapError, struct.error, zlib.error, ValueError):
            pass
    print("rainmap: ok")


if __name__ == "__main__":
    main()
