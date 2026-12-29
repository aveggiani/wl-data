"""Tests of watch.py. Usage: python scripts/test_watch.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import watch  # noqa: E402

NOW = watch.when("2026-12-24T17:24:00Z")


def edition(name, created, status="complete", missing=()):
    return {"edition": name, "created_at": created, "status": status, "missing_models": list(missing)}


def run(name, started, actor="aveggiani", event="workflow_dispatch", conclusion="success", id=1):
    return {"path": f".github/workflows/{name}.yml", "started": started, "actor": actor, "event": event, "conclusion": conclusion, "url": "u", "id": id}


GOOD = dict(now=NOW, editions=[edition("20261223_12", "2026-12-23T20:34:23Z"), edition("20261224_00", "2026-12-24T08:34:41Z")],
            comments={"20261223_12": "ok", "20261224_00": "ok"}, verified="2026-12-22", rained="2026-12-23", online="20261224_00",
            runs=[run("fetch", "2026-12-24T17:23:14Z", conclusion=None), run("obs", "2026-12-24T05:32:00Z", watch.BOT),
                  run("process", "2026-12-24T08:34:00Z", watch.BOT)])


def codes(**change):
    return [c for c, _ in watch.problems(**{**GOOD, **change})]


def test_good():
    assert codes() == []


def test_expected_edition():
    for t, want in (("2026-12-24T11:59:00Z", "20261223_12"), ("2026-12-24T12:00:00Z", "20261224_00"),
                    ("2026-12-25T00:10:00Z", "20261224_12"), ("2026-12-24T23:24:00Z", "20261224_00")):
        assert watch.expected_edition(watch.when(t)) == want, t


def test_editions():
    old = GOOD["editions"][:1]
    assert codes(editions=old, online="20261223_12") == ["edition_missing"]
    assert codes(editions=old, online="20261223_12", now=watch.when("2026-12-24T11:24:00Z")) == []  # still in time
    part = old + [edition("20261224_00", "2026-12-24T11:27:00Z", "partial", ["ecmwf-ifs"])]
    assert codes(editions=part) == ["edition_partial"]
    assert codes(editions=[], online="20261224_00")[0] == "edition_missing"


def test_site():
    assert codes(online=None) == ["site_behind"]
    assert codes(online="20261223_12") == ["site_behind"]
    just = GOOD["editions"][:1] + [edition("20261224_00", "2026-12-24T17:00:00Z")]
    assert codes(online="20261223_12", editions=just) == []  # built less than an hour ago


def test_comment():
    assert codes(comments={"20261223_12": "ok", "20261224_00": "rejected"}) == []  # one is not an alarm
    assert codes(comments={"20261223_12": "rejected"}) == ["comment_missing"]


def test_verification():
    assert codes(verified="2026-12-21") == []
    assert codes(verified="2026-12-20") == ["verification_old"] and codes(verified=None) == ["verification_old"]


def test_rain_map():
    assert codes(rained="2026-12-21") == []  # two days missing: the next runs usually recover them
    assert codes(rained="2026-12-20") == ["rain_map_old"] and codes(rained=None) == ["rain_map_old"]


def test_runs():
    bad = run("process", "2026-12-24T09:00:00Z", watch.BOT, conclusion="failure")
    good = run("process", "2026-12-24T10:00:00Z", watch.BOT)
    assert codes(runs=[bad] + GOOD["runs"]) == ["silent_failure"]
    assert codes(runs=[good, bad] + GOOD["runs"]) == []  # recovered by itself
    assert codes(runs=[{**bad, "actor": "aveggiani"}] + GOOD["runs"]) == []  # GitHub already wrote to the owner
    cron = [run("fetch", "2026-12-24T17:00:00Z", event="schedule"), run("fetch", "2026-12-24T05:23:00Z")]
    assert codes(runs=cron) == ["trigger_stopped"] and codes(runs=[]) == ["trigger_stopped"]


def test_one_alert():
    jobs = {1: [], 2: [{"conclusion": "failure"}]}
    old, watch.gh = watch.gh, lambda path, jq: jobs[int(path.split("/")[-2])]
    try:
        f = lambda id, t: run("fetch", t, conclusion="failure", id=id)  # noqa: E731
        assert watch.already_alerted(NOW, [f(2, "2026-12-24T08:23:00Z")])
        assert not watch.already_alerted(NOW, [f(2, "2026-12-24T05:23:00Z")])  # 12 hours ago: time to repeat
        assert not watch.already_alerted(NOW, [f(1, "2026-12-24T11:23:00Z")])  # it failed for another reason
    finally:
        watch.gh = old


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
