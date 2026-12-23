"""Shared helpers for the pipeline scripts: configuration, HTTP, GRIB decoding, compact grid files."""
import bz2
import gzip
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

import eccodes as ec
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
USER_AGENT = {"User-Agent": "weatherledger/0.1 (personal non-commercial project; github.com/aveggiani)"}
MARGIN_DEG = 0.5  # grids are stored with a margin around the bounding box, so border points have 4 surrounding cells


def load_config(name):
    return json.loads((ROOT / "config" / f"{name}.json").read_text(encoding="utf-8"))


def active_sources():
    return [s for s in load_config("sources")["sources"] if s["status"] == "active"]


def storage_box():
    b = load_config("pipeline")["bbox"]
    return dict(lat_min=b["lat_min"] - MARGIN_DEG, lat_max=b["lat_max"] + MARGIN_DEG,
                lon_min=b["lon_min"] - MARGIN_DEG, lon_max=b["lon_max"] + MARGIN_DEG)


class DeadlineError(Exception):
    """The time given to the whole fetch is over: stop here, so that what was archived can still be pushed."""


def http_get(url, headers=None, tries=3, timeout=120, deadline=None):
    """GET with retries. Raises the last error: callers decide whether a missing file is fatal.
    A 404 is not retried: the file is simply not published yet, and waiting a few seconds does not change that.
    deadline: time.time() after which DeadlineError is raised, also in the middle of a slow answer."""
    for attempt in range(tries):
        try:
            if deadline and time.time() > deadline:
                raise DeadlineError("time limit of the fetch reached")
            req = urllib.request.Request(url, headers={**USER_AGENT, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                if not deadline:
                    return r.read()
                parts, size = [], 0
                while part := r.read1(1 << 18):
                    parts.append(part)
                    size += len(part)
                    if time.time() > deadline:
                        raise DeadlineError("time limit of the fetch reached")
                want = r.headers.get("Content-Length")  # read1 does not notice a connection closed half way
                if want and size != int(want):
                    raise ConnectionError(f"incomplete answer: {size} bytes of {want}")
                return b"".join(parts)
        except Exception as e:  # noqa: BLE001
            if attempt == tries - 1 or isinstance(e, DeadlineError) or (isinstance(e, urllib.error.HTTPError) and e.code == 404):
                raise
            time.sleep(3 * (attempt + 1))


def fetch_ecmwf_fields(index_url, grib_url, short_names, **http):
    """Download only the wanted surface fields of one ECMWF open data file (index + byte ranges)."""
    buf, found = b"", set()
    for line in http_get(index_url, **http).decode().splitlines():
        d = json.loads(line)
        if d.get("levtype") == "sfc" and d["param"] in short_names:
            part = http_get(grib_url, {"Range": f"bytes={d['_offset']}-{d['_offset'] + d['_length'] - 1}"}, **http)
            if len(part) != d["_length"] or part[:4] != b"GRIB" or part[-4:] != b"7777":
                raise ValueError(f"{d['param']}: the server did not return the field asked for")
            buf += part
            found.add(d["param"])
    return buf, found


def url_fields(run, step):
    """Values available to the URL templates of the source registry. run: 'YYYYMMDD_HH'."""
    date, hh = run[:8], run[9:]
    return dict(date=date, hh=hh, step=step, step3=f"{step:03d}", iso_run=f"{date[:4]}-{date[4:6]}-{date[6:]}T{hh}:00")


def maybe_bunzip(data, source):
    return bz2.decompress(data) if source["access"].get("compression") == "bz2" else data


def grib_messages(data):
    """Decode every message of a GRIB byte string.
    Yields dicts with: short_name, start_h, end_h, lats (south to north), lons (west to east, -180..180), values[lat, lon]."""
    pos = 0
    while True:
        start = data.find(b"GRIB", pos)
        if start < 0:
            return
        length = int.from_bytes(data[start + 8:start + 16], "big")  # GRIB2 total length
        g = ec.codes_new_from_message(data[start:start + length])
        pos = start + length
        try:
            nums = [int(x) for x in re.findall(r"\d+", str(ec.codes_get(g, "stepRange")))] or [0]
            grid_type = ec.codes_get(g, "gridType")
            if grid_type == "unstructured_grid":  # native model grid: a flat list of cells, coordinates in separate fields
                yield dict(short_name=ec.codes_get(g, "shortName"), start_h=nums[0], end_h=nums[-1], lats=None, lons=None,
                           values=ec.codes_get_values(g), grid_uuid=str(ec.codes_get(g, "uuidOfHGrid")))
                continue
            if grid_type != "regular_ll":
                raise ValueError(f"unsupported grid type {grid_type}")
            ni, nj = ec.codes_get(g, "Ni"), ec.codes_get(g, "Nj")
            values = ec.codes_get_values(g).reshape(nj, ni)
            lats = ec.codes_get_array(g, "latitudes").reshape(nj, ni)[:, 0]
            lons = ec.codes_get_array(g, "longitudes").reshape(nj, ni)[0, :]
            lons = np.where(lons > 180, lons - 360, lons)
            if lats[0] > lats[-1]:
                lats, values = lats[::-1], values[::-1, :]
            order = np.argsort(lons)
            yield dict(short_name=ec.codes_get(g, "shortName"), start_h=nums[0], end_h=nums[-1],
                       lats=lats, lons=lons[order], values=values[:, order])
        finally:
            ec.codes_release(g)


def crop(msg, box):
    """Cut a decoded message to the box. Returns (grid definition, values)."""
    jj = np.where((msg["lats"] >= box["lat_min"] - 1e-6) & (msg["lats"] <= box["lat_max"] + 1e-6))[0]
    ii = np.where((msg["lons"] >= box["lon_min"] - 1e-6) & (msg["lons"] <= box["lon_max"] + 1e-6))[0]
    if not len(jj) or not len(ii):
        raise ValueError("the field does not cover the storage box")
    lats, lons = msg["lats"][jj], msg["lons"][ii]
    step = round(float(lats[1] - lats[0]), 6)
    if abs(step - round(float(lons[1] - lons[0]), 6)) > 1e-6:
        raise ValueError("different latitude and longitude steps")
    grid = dict(lat0=round(float(lats[0]), 6), lon0=round(float(lons[0]), 6), step_deg=step, nlat=int(len(lats)), nlon=int(len(lons)))
    return grid, msg["values"][np.ix_(jj, ii)]


def write_i16(path, array, scale):
    """Write a 2D or 3D array as little-endian int16 (value * scale), gzip, rows south to north. Returns file info."""
    scaled = np.round(np.asarray(array, dtype=np.float64) * scale)
    scaled = np.where(np.isnan(scaled), -32768, scaled)  # -32768 marks a missing value
    if scaled.max() > 32767 or scaled.min() < -32768:
        raise ValueError(f"{path.name}: values do not fit in int16 with scale {scale}")
    blob = gzip.compress(scaled.astype("<i2").tobytes(), 9, mtime=0)  # mtime=0: identical input gives identical bytes
    path.write_bytes(blob)
    return dict(bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest())


def read_i16(path, shape, scale):
    raw = np.frombuffer(gzip.decompress(Path(path).read_bytes()), dtype="<i2").reshape(shape)
    return np.where(raw == -32768, np.nan, raw / scale)
