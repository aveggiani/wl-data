"""Tests of the download logic (fetch.py, common.py) against a small local server: no network.
Usage: python scripts/test_fetch.py"""
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import fetch  # noqa: E402

FIELD = b"GRIB" + b"x" * 5000 + b"7777"
HITS = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        mode = self.path.split("/")[1]
        HITS.append(mode)
        if mode == "missing":
            return self.send_error(404)
        if mode == "busy":
            return self.send_error(503)
        if self.path.endswith(".index"):
            body = json.dumps({"levtype": "sfc", "param": "2t", "_offset": 0, "_length": len(FIELD)}).encode()
        else:
            body = {"wrong": b"<html>" + b"x" * (len(FIELD) - 6)}.get(mode, FIELD)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if mode == "cut" and not self.path.endswith(".index"):
            self.wfile.write(body[:100])
            return
        if mode == "slow":
            for _ in range(100):
                time.sleep(0.05)
                self.wfile.write(b"x")
                self.wfile.flush()
            return
        self.wfile.write(body)


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_port}"
common.time = type("T", (), {"time": staticmethod(time.time), "sleep": staticmethod(lambda s: None)})  # no waiting between attempts


def source(portal, mirror=None):
    acc = {"method": "index_byte_range", "url": f"{BASE}/{portal}/f.grib2", "index_url": f"{BASE}/{portal}/f.index"}
    if mirror:
        acc["mirror"] = {"name": "m", "url": f"{BASE}/{mirror}/f.grib2", "index_url": f"{BASE}/{mirror}/f.index"}
    return {"id": "t", "access": acc, "fields": {"tmax": {"short_name": "2t"}}}


def step(*a, **k):
    HITS.clear()
    return fetch.download_step(source(*a), "20261223_12", 3, ["tmax"], **k)


def raises(fn, kind=Exception):
    try:
        fn()
    except kind as e:
        return e
    raise AssertionError("no error")


def test_mirror_first():
    assert step("ok", "good")[0] == FIELD and set(HITS) == {"good"}
    assert step("ok")[0] == FIELD and set(HITS) == {"ok"}


def test_portal_when_the_mirror_fails():
    for mirror in ("missing", "busy", "cut", "wrong"):
        assert step("ok", mirror)[0] == FIELD and HITS[-1] == "ok", mirror
    assert HITS.count("wrong") == 2  # index and field: a wrong answer is not asked again


def test_not_published_yet():
    assert "404" in str(raises(lambda: step("missing", "missing"))) and HITS == ["missing", "missing"]  # one request each


def test_cut_answer_is_an_error():
    raises(lambda: step("cut", "cut", deadline=time.time() + 60))


def test_deadline():
    t = time.time()
    raises(lambda: common.http_get(f"{BASE}/slow/f.grib2", deadline=time.time() + 0.3), common.DeadlineError)
    assert time.time() - t < 2
    raises(lambda: step("ok", "good", deadline=time.time() - 1), common.DeadlineError)
    assert HITS == []


def test_ecmwf_is_last_and_has_a_mirror():
    s = sorted(common.active_sources(), key=lambda s: s["access"]["method"] == "index_byte_range")
    assert [x["id"] for x in s][-1] == "ecmwf-ifs"
    first, second = fetch.servers(s[-1]["access"])
    assert "googleapis" in first[1] and "data.ecmwf.int" in second[1]
    assert first[1].split("/ecmwf-open-data/")[1] == second[1].split("/forecasts/")[1]  # same file on both


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
