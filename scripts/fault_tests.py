"""Simulated faults: does the pipeline degrade by itself, with nobody watching? (gate G1, week 7 of the plan)

Works on a temporary copy of wl-data, wl-raw and wl-site: nothing is written in the real ones, nothing is downloaded and no
model is called. The scripts run as they are, in the order of the workflows; the R2 bucket is a folder (a stand-in for
boto3), and the grids of the newest runs, which exist only in R2, are rebuilt from the values of the points.
What Claude would write is taken from the comment stored for the same edition.

Not covered here, because it lives in GitHub, Cloudflare or cron-job.org: a job that hangs or is cancelled, a push refused,
the emails, the trigger. watch.py looks at their effects and has its own tests.

Usage: python scripts/fault_tests.py --raw <wl-raw> --site <wl-site with node_modules> [--no-build] [--only NAME] [--json FILE]
Exit code 1 when a fault is not handled as expected.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path

import numpy as np

from common import write_i16

ROOT = Path(__file__).resolve().parents[1]
MODELS = ("ecmwf-ifs", "noaa-gfs", "dwd-icon-eu")
GRIDS = "grids.i16.gz"

FAKE_BOTO = '''
import os
from pathlib import Path
from botocore.exceptions import ClientError
class C:
    def __init__(s): s.d = Path(os.environ["FAKE_R2"])
    def p(s, k):
        if os.environ.get("FAKE_R2_DOWN"): raise ClientError({"Error": {"Code": "503", "Message": "R2 down (simulated)"}}, "x")
        return s.d / k
    def head_object(s, Bucket, Key):
        f = s.p(Key)
        if not f.exists(): raise ClientError({"Error": {"Code": "404", "Message": "no"}}, "head")
        import hashlib; return {"Metadata": {"sha256": hashlib.sha256(f.read_bytes()).hexdigest()}}
    def put_object(s, Bucket, Key, Body, **k): f = s.p(Key); f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(Body)
    def get_object(s, Bucket, Key):
        f = s.p(Key)
        if not f.exists(): raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "no"}}, "get")
        import io; return {"Body": io.BytesIO(f.read_bytes())}
def client(*a, **k): return C()
'''
FAKE_BOTOCORE = {"__init__.py": "", "config.py": "class Config:\n    def __init__(s, **k): pass\n",
                 "exceptions.py": "class ClientError(Exception):\n    def __init__(s, r, op): super().__init__(r['Error']['Message']); s.response = r\n"}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def rj(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def wj(p, o):
    Path(p).write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")


class Bench:
    """One copy of the three repositories, just before the newest edition is built."""

    def __init__(self, tmp, raw, site, edition, build):
        self.d, self.raw, self.site, self.r2, self.ed = tmp / "wl-data", tmp / "wl-raw", tmp / "wl-site", tmp / "r2", edition
        self.can_build = build
        shutil.copytree(ROOT, self.d, ignore=shutil.ignore_patterns(".git", "_work", "_raw", "_site", "__pycache__"))
        shutil.copytree(raw, self.raw, ignore=shutil.ignore_patterns(".git", "observations*"))
        shutil.copytree(site, self.site, ignore=shutil.ignore_patterns(".git", "node_modules", "dist", ".astro"))
        if (site / "node_modules").exists():
            (self.site / "node_modules").symlink_to((site / "node_modules").resolve())
        stub = tmp / "stub"
        (stub / "botocore").mkdir(parents=True)
        (stub / "boto3.py").write_text(FAKE_BOTO)
        for k, v in FAKE_BOTOCORE.items():
            (stub / "botocore" / k).write_text(v)
        self.r2.mkdir()
        self.env = {**os.environ, "PYTHONPATH": str(stub), "FAKE_R2": str(self.r2), "R2_ACCOUNT_ID": "x", "R2_ACCESS_KEY_ID": "x",
                    "R2_SECRET_ACCESS_KEY": "x", "R2_BUCKET": "x", "ASTRO_TELEMETRY_DISABLED": "1"}
        self.stored = {k: rj(self.d / "data" / k / f"{edition}.json") for k in ("comments", "city_comments")}
        self.original = {k: (self.d / "data" / k / f"{edition}.json").read_bytes() for k in ("points", "stats")}
        for k in ("editions", "points", "stats", "comments", "city_comments"):
            (self.d / "data" / k / f"{edition}.json").unlink()
        self.previous = sorted(p.stem for p in (self.d / "data/editions").glob("*.json"))[-1]
        wj(self.site / "src/data/edition.json", {**rj(self.site / "src/data/edition.json"), "edition": self.previous})
        for m in MODELS:
            self.make_grid(m)

    def run_dir(self, m):
        return self.raw / "forecasts" / m / self.ed

    def make_grid(self, m):
        """A grid that agrees with the points: each cell has the raw value of the nearest capital."""
        d = self.run_dir(m)
        meta, pts = rj(d / "run.json"), rj(d / "points.json")["points"]
        g, ids = meta["grid"], sorted(pts)
        J = np.array([round((pts[i]["cell_raw"]["lat"] - g["lat0"]) / g["step_deg"]) for i in ids])
        I = np.array([round((pts[i]["cell_raw"]["lon"] - g["lon0"]) / g["step_deg"]) for i in ids])
        jj, ii = np.mgrid[0:g["nlat"], 0:g["nlon"]]
        near = np.argmin((jj[..., None] - J) ** 2 + (ii[..., None] - I) ** 2, axis=-1)
        v = np.array([[[np.nan if x is None else x for x in pts[i]["raw"][var]] for i in ids] for var in meta["variables"]], dtype=float)
        meta["files"][GRIDS] = write_i16(d / GRIDS, np.stack([v[:, near, k] for k in range(len(meta["days"]))]), meta["scale"])
        wj(d / "run.json", meta)
        key = self.r2 / "forecasts" / m / self.ed / GRIDS
        key.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(d / GRIDS, key)

    def edit_points(self, m, fn, consistent=True):
        """Change the values of a run; consistent: grid and fingerprints follow, as if the source itself had sent them."""
        p = self.run_dir(m) / "points.json"
        doc = rj(p)
        fn(doc["points"])
        wj(p, doc)
        if consistent:
            meta = rj(self.run_dir(m) / "run.json")
            b = p.read_bytes()
            meta["files"]["points.json"] = dict(bytes=len(b), sha256=sha(b))
            wj(self.run_dir(m) / "run.json", meta)
            self.make_grid(m)

    def py(self, script, *args, env=None):
        r = subprocess.run([sys.executable, f"scripts/{script}", *map(str, args)], cwd=self.d, env={**self.env, **(env or {})}, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def when(self, hours):
        return (datetime.strptime(self.ed, "%Y%m%d_%H").replace(tzinfo=timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def verify(self):
        return self.py("verify_raw.py", "--raw", self.raw, "--run", self.ed, "--set-aside", self.raw / "_rejected")

    def process(self, hours=8.5):
        return self.py("process.py", "--raw", self.raw, "--now", self.when(hours))

    def manifest(self):
        p = self.d / "data/editions" / f"{self.ed}.json"
        return rj(p) if p.exists() else None

    def leftovers(self):
        return [k for k in ("editions", "points", "stats") if (self.d / "data" / k / f"{self.ed}.json").exists()]

    # ---- the two comments: "draft" is what Claude leaves in _work (None = nothing)
    def national_draft(self):
        return {"edition": self.ed, "days": [{"day": d["day"], "sintesi": d["sintesi"], "incertezza": d["incertezza"] and {**d["incertezza"], "testo": re.sub(r" Confronto senza [^.]*\.$", "", d["incertezza"]["testo"] or "")},
                "aree": [{"area": a["area"], "testo": None if a["fixed"] else a["testo"], "fatti": a["fatti"]} for a in d["aree"]]}
                for d in self.stored["comments"]["days"]]}

    def national_today(self):
        """national_draft with the texts that today's rules refuse rewritten from the facts, plainly."""
        import check
        self.national(self.national_draft())
        facts = rj(self.d / "_work/facts.json")
        draft = check.normalize(facts, self.national_draft())
        by_id = {f["id"]: f for f in facts["facts"]}
        for k, part in check.part_errors(facts, check.check(facts, draft)) or {}:
            fid = facts["days"][k]["fatto_incertezza"] if part == "incertezza" else f"D{k}.{'italia' if part == 'sintesi' else part}.P"
            f = by_id[fid]
            v = f.get("variabile_meno_concorde")
            text = f"{f['area']}: {'sul' if v == 'vento' else 'sulla'} {v} {f['formula']}." if v else f["pioggia"][0].upper() + f["pioggia"][1:] + "."
            check.get_part(draft, k, part).update(testo=text, fatti=[fid])
        return draft

    def national(self, draft):
        w = self.d / "_work"
        shutil.rmtree(w, ignore_errors=True)
        rc, out = self.py("facts.py", "--edition", self.ed)
        assert rc == 0, out
        if draft is not None:
            (w / "comment.json").write_text(draft if isinstance(draft, str) else json.dumps(draft, ensure_ascii=False), encoding="utf-8")
        _, r = self.py("retry.py", "national", "--work", "_work")
        self.py("check.py", "--work", "_work", "--model", "prova", "--write")
        return rj(self.d / "data/comments" / f"{self.ed}.json"), r

    def city(self, areas_down=(), all_down=False, repair=True):
        """repair: a stored text that today's rules refuse becomes a plain sentence (its edition had other rules)."""
        import check_city
        w = self.d / "_work/city"
        shutil.rmtree(w, ignore_errors=True)
        rc, out = self.py("facts_city.py", "--edition", self.ed)
        assert rc == 0, out
        facts = rj(w / "facts.json")
        ctx = check_city.city_ctx(facts)

        def text(f, t):
            if t is None or f.get("intense") or not repair or not check_city.check_one(f, t, ctx)[1]:
                return t
            return f["pioggia"][0].upper() + f["pioggia"][1:] + "."
        for aid, a in facts["areas"].items():
            if all_down or aid in areas_down:
                continue
            wj(w / f"comment-{aid}.json", {"edition": self.ed, "area": aid, "cities": {c["id"]: [text(f, x["testo"]) for f, x in zip(c["days"], self.stored["city_comments"]["cities"][c["id"]])] for c in a["cities"]}})
        _, r = self.py("retry.py", "city", "--work", "_work/city")
        self.py("check_city.py", "--work", "_work/city", "--model", "prova", "--write")
        return rj(self.d / "data/city_comments" / f"{self.ed}.json"), r

    def validate(self):
        return self.py("validate.py")

    def publish(self, env=None):
        before = {p: p.read_bytes() for p in (self.site / "src/data").glob("*.json")}
        rc, out = self.py("publish.py", "--site", self.site, env=env)
        return rc, out, any(p.read_bytes() != b for p, b in before.items())

    def online(self):
        return rj(self.site / "src/data/edition.json")["edition"]

    def build(self):
        """(ok, {page: html}) of the site built from what publish wrote; None when the site is not to be built."""
        if not self.can_build:
            return None, {}
        r = subprocess.run(["npx", "astro", "build"], cwd=self.site, env=self.env, capture_output=True, text=True)
        page = lambda p: (self.site / "dist" / p / "index.html").read_text(encoding="utf-8") if r.returncode == 0 else ""  # noqa: E731
        return r.returncode == 0, {p: page(p) for p in ("", "citta/crotone", "citta/bari", "citta/bologna", f"archivio/{self.ed}")} if r.returncode == 0 and self.manifest() else {}

    def watch(self, hours, comments=None, online="same"):
        """The alerts the owner would get by email, in the shape watch.py expects."""
        import watch
        eds = [rj(p) for p in sorted((self.d / "data/editions").glob("*.json"))[-4:]]
        com = comments or {p.stem: rj(p)["status"] for p in (self.d / "data/comments").glob("*.json")}
        days = sorted(p.stem for p in (self.d / "data/verification").glob("*.json"))
        maps = sorted(p.stem for p in (self.d / "data/observed_rain").glob("*.json"))
        now = watch.when(self.when(hours))
        runs = [dict(path=".github/workflows/fetch.yml", event="workflow_dispatch", conclusion="success", actor="owner",
                     started=(now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"), url="", id=1)]
        return [c for c, _ in watch.problems(now, eds, com, days[-1], maps[-1], self.online() if online == "same" else online, runs)]


def text_of(html):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", html, flags=re.S)))


# ---------------------------------------------------------------- the faults. Each yields (what must hold, does it, detail)

def control(b):
    rc, out = b.verify()
    yield "le tre run superano il controllo", rc == 0, out[-200:]
    rc, out = b.process()
    yield "esce l'edizione completa, identica a quella vera (tabella dei punti e statistiche)", rc == 0 and all((b.d / "data" / k / f"{b.ed}.json").read_bytes() == v for k, v in b.original.items()), out
    c, _ = b.national(b.national_today())
    yield "un commento nazionale corretto è accettato", c["status"] == "ok", c["errors"][:3]
    c, _ = b.city()
    yield "i testi di città corretti sono accettati", not c["rejected_texts"] and c["counts"]["ok"] > 400, c["rejected_texts"][:3]
    rc, out = b.validate()
    yield "la validazione passa", rc == 0, out[-200:]
    rc, out, _ = b.publish()
    yield "publish porta l'edizione nel sito", rc == 0 and b.online() == b.ed, out
    ok, pages = b.build()
    if ok is not None:
        yield "il sito si costruisce", ok, ""
        yield "la prima pagina mostra il commento", "Il commento" in text_of(pages[""]), ""


def one_model_missing(b, m):
    shutil.rmtree(b.run_dir(m))
    names = {"ecmwf-ifs": "ECMWF", "noaa-gfs": "GFS", "dwd-icon-eu": "ICON-EU"}
    rc, out = b.process(10.9)
    yield "prima di 11 ore l'edizione aspetta", rc == 0 and b.manifest() is None and "waiting" in out, out
    rc, out = b.process(11.1)
    man = b.manifest()
    yield "dopo 11 ore esce parziale e dichiara il modello che manca", rc == 0 and man and man["status"] == "partial" and man["missing_models"] == [m], out
    facts_ok = None
    c, retry = b.national(b.national_draft())
    facts_ok = names[m] not in json.dumps(rj(b.d / "_work/facts.json")["facts"], ensure_ascii=False)
    yield "i fatti dati a Claude non contengono il modello mancante", facts_ok, ""
    cited = [x for d in b.stored["comments"]["days"] for t in [d["sintesi"], d["incertezza"], *d["aree"]] if t and t.get("testo") and re.search(rf"\b{names[m]}\b", t["testo"]) for x in [t["testo"]]]
    yield f"un commento scritto per tre modelli è scartato ({len(cited)} testi citano {names[m]})", c["status"] == "rejected", c["errors"][:2]
    cc, _ = b.city(repair=False)
    left = [t["testo"] for v in cc["cities"].values() for t in v if t["testo"] and re.search(rf"\b{names[m]}\b", t["testo"])]
    yield "nessun testo di città accettato nomina il modello mancante", not left, left[:2]
    rc, out = b.validate()
    yield "la validazione passa", rc == 0, out[-300:]
    rc, out, _ = b.publish()
    yield "publish pubblica l'edizione parziale", rc == 0 and b.online() == b.ed, out
    ok, pages = b.build()
    if ok is not None:
        yield "il sito si costruisce e risponde", ok, ""
        site_name = next(s["name"] for s in rj(b.site / "src/data/sources.json") if s["id"] == m)
        yield "la prima pagina dice che i modelli sono 2 e quale manca", f"2 modelli (manca {site_name})" in text_of(pages[""]), text_of(pages[""])[:300]
        yield "l'archivio dice quale modello manca", "parziale" in text_of(pages[f"archivio/{b.ed}"]), ""
    yield "parte l'avviso edition_partial", "edition_partial" in b.watch(12.5, online=b.ed), b.watch(12.5, online=b.ed)
    before = (b.d / "data/editions" / f"{b.ed}.json").read_bytes()
    b.process(14)
    yield "l'edizione uscita non viene riscritta", (b.d / "data/editions" / f"{b.ed}.json").read_bytes() == before, ""


def two_models_missing(b):
    for m in MODELS[:2]:
        shutil.rmtree(b.run_dir(m))
    rc, out = b.process(13)
    yield "con un solo modello non esce nessuna edizione", rc == 0 and b.manifest() is None, out
    rc, out, _ = b.publish(env=None) if (b.r2 / "editions" / b.previous).exists() else (0, "", False)
    yield "il sito resta all'edizione precedente", b.online() == b.previous, b.online()
    yield "dopo 12 ore parte l'avviso edition_missing", "edition_missing" in b.watch(12.5), b.watch(12.5)


def run_corrupted_before_archive(b):
    f = b.run_dir("noaa-gfs") / GRIDS
    f.write_bytes(f.read_bytes()[: f.stat().st_size // 2])
    b.edit_points("dwd-icon-eu", lambda p: p["roma"]["raw"]["tmax"].__setitem__(0, 99.0), consistent=False)
    rc, out = b.verify()
    yield "griglia tronca (GFS) e valori alterati (ICON-EU): il controllo fallisce", rc == 1 and out.count("set aside") == 2, out
    yield "ECMWF, sana, resta in archivio", b.run_dir("ecmwf-ifs").exists() and not b.run_dir("noaa-gfs").exists(), ""
    rc, out = b.process(11.5)
    yield "nessuna edizione con dati corrotti", b.manifest() is None, out


def run_corrupted_in_archive(b):
    b.edit_points("noaa-gfs", lambda p: p["roma"]["corrected"]["tmax"].__setitem__(0, 99.0), consistent=False)
    rc, out = b.process()
    yield "impronta diversa: l'edizione non viene costruita e il giro termina in errore", rc == 1 and "counts as missing" in out and b.manifest() is None, out
    yield "non restano file a metà", not b.leftovers(), b.leftovers()
    rc, out = b.process(12)
    yield "dopo 11 ore l'edizione esce parziale con i due modelli sani", bool(b.manifest()) and b.manifest()["status"] == "partial", out
    yield "parte un avviso", bool({"edition_missing", "edition_partial"} & set(b.watch(12.5))), b.watch(12.5)


def grid_corrupted_in_r2(b):
    for m in MODELS:
        (b.run_dir(m) / GRIDS).unlink()
    g = b.r2 / "forecasts/dwd-icon-eu" / b.ed / GRIDS
    g.write_bytes(g.read_bytes()[:-100])
    rc, out = b.process()
    yield "prima di 11 ore: nessuna edizione, giro in errore, niente file a metà", rc == 1 and not b.leftovers(), out
    rc, out = b.process(12)
    yield "dopo 11 ore esce parziale senza quel modello", bool(b.manifest()) and b.manifest()["missing_models"] == ["dwd-icon-eu"], out


def values_impossible(b, name, fn):
    b.edit_points("noaa-gfs", fn)
    rc, out = b.verify()
    caught = rc == 1
    yield f"{name}: la run è messa da parte", caught, out[-160:]
    b.process(11.5)
    man = b.manifest()
    yield f"{name}: i valori sbagliati non entrano nell'edizione", not man or "noaa-gfs" not in man["models"], man and man["models"]


def every(var, f):
    def fn(points):
        for p in points.values():
            for k in ("raw", "corrected"):
                p[k][var] = [None if x is None else round(f(x), 1) for x in p[k][var]]
    return fn


def kelvin(b):
    def fn(p):
        every("tmin", lambda x: x + 273.15)(p)
        every("tmax", lambda x: x + 273.15)(p)
    yield from values_impossible(b, "temperature in kelvin", fn)


def rain_in_metres(b):
    yield from values_impossible(b, "pioggia oltre ogni record", every("prec", lambda x: min(x * 1000, 3000)))


def cloud_wrong(b):
    yield from values_impossible(b, "nuvolosità oltre il 100%", every("cloud", lambda x: x * 1.5))


def cloud_fraction(b):
    yield from values_impossible(b, "nuvolosità da 0 a 1 invece che in percento", every("cloud", lambda x: x / 100))


def rain_negative(b):
    yield from values_impossible(b, "pioggia negativa", every("prec", lambda x: x - 5))


def min_above_max(b):
    def fn(points):
        for p in points.values():
            for k in ("raw", "corrected"):
                p[k]["tmin"], p[k]["tmax"] = p[k]["tmax"], p[k]["tmin"]
    yield from values_impossible(b, "minime e massime scambiate", fn)


def claude_silent(b):
    b.process()
    c, retry = b.national(None)
    yield "commento nazionale: chiesto una seconda volta, poi archiviato come scartato", "retry=yes" in retry and c["status"] == "rejected", retry
    cc, retry = b.city(all_down=True)
    yield "testi di città: nessuno, archiviati come scartati", cc["status"] == "rejected" and cc["counts"]["ok"] == 0, cc["counts"]
    rc, out = b.validate()
    yield "la validazione passa: il ramo si unisce lo stesso", rc == 0, out[-300:]
    rc, out, _ = b.publish()
    yield "publish pubblica i dati senza commento", rc == 0 and b.online() == b.ed and not rj(b.site / "src/data/comment.json")["available"], out
    ok, pages = b.build()
    if ok is not None:
        yield "il sito si costruisce", ok, ""
        yield "la prima pagina dice che il commento non c'è", "commento automatico non è disponibile" in text_of(pages[""]), ""
    yield "dopo un'edizione senza commento nessun allarme", "comment_missing" not in b.watch(10), b.watch(10)
    yield "dopo due edizioni parte l'avviso comment_missing", "comment_missing" in b.watch(10, {b.ed: "rejected", b.previous: "rejected"}), ""


def claude_no_file_at_all(b):
    b.process()
    rc, out, _ = b.publish()
    yield "token scaduto o giro interrotto, nessun file: publish pubblica i dati", rc == 0 and b.online() == b.ed, out
    yield "il sito sa perché manca il commento", rj(b.site / "src/data/comment.json").get("reason") == "missing", ""


def claude_garbage(b):
    b.process()
    for what, draft in (("testo che non è JSON", "Ecco il commento richiesto: {"), ("JSON di un'altra forma", "[1, 2, 3]"), ("risposta vuota", ""),
                        ("commento di un'altra edizione", {**b.national_draft(), "edition": "20261201_00"}),
                        ("un giorno in meno", {**b.national_draft(), "days": b.national_draft()["days"][1:]})):
        try:
            c, _ = b.national(draft)
            yield f"{what}: scartato", c["status"] == "rejected", c["errors"][:2]
        except (AssertionError, FileNotFoundError) as e:
            yield f"{what}: scartato", False, repr(e)[:200]
    cc, _ = b.city(areas_down=("sud",))
    ok_other = all(n["ok"] for a, n in cc["counts_by_area"].items() if a != "sud")
    yield "un'area senza risposta: si perde solo quell'area", cc["status"] == "ok" and cc["counts_by_area"]["sud"]["ok"] == 0 and ok_other, cc["counts_by_area"]
    rc, out, _ = b.publish()
    ok, pages = b.build()
    if ok is not None:
        yield "le pagine delle città senza testo si costruiscono", ok and "Crotone" in pages["citta/crotone"], ""


def site_data_mismatch(b):
    b.process()
    f = b.d / "data/stats" / f"{b.ed}.json"
    good = f.read_bytes()
    f.write_bytes(good.replace(b'"mean":', b'"mean" :', 1))
    rc, out, changed = b.publish()
    yield "statistiche diverse dall'impronta: publish si ferma e non scrive nulla", rc == 1 and not changed and b.online() == b.previous, out
    rc, _ = b.validate()
    yield "anche ingest-merge le rifiuta", rc == 1, ""
    f.write_bytes(good)
    g = b.r2 / "editions" / b.ed / GRIDS
    grid = g.read_bytes()
    g.write_bytes(grid[:-10])
    rc, out, changed = b.publish()
    yield "griglia corrotta in R2: publish si ferma e non scrive nulla", rc == 1 and not changed, out
    g.write_bytes(grid)
    rc, out, changed = b.publish(env={"FAKE_R2_DOWN": "1"})
    yield "R2 non risponde: publish si ferma e non scrive nulla", rc == 1 and not changed, out
    c = json.loads(json.dumps(b.stored["comments"]))
    c["days"] = c["days"][1:]
    wj(b.d / "data/comments" / f"{b.ed}.json", c)
    rc, out, _ = b.publish()
    com = rj(b.site / "src/data/comment.json")
    yield "commento di giorni diversi: l'edizione esce senza commento", rc == 0 and not com["available"] and com["reason"] == "inconsistent", com.get("reason")
    yield "se il sito resta indietro parte l'avviso site_behind", "site_behind" in b.watch(10, online=b.previous), b.watch(10, online=b.previous)
    (b.site / "src/data/points.json").write_bytes((b.site / "src/data/points.json").read_bytes()[:5000])
    ok, _ = b.build()
    if ok is not None:
        yield "file del sito tronco: la build fallisce, quindi Cloudflare tiene la versione precedente", not ok, ""


def r2_down_in_process(b):
    for m in MODELS:
        (b.run_dir(m) / GRIDS).unlink()
    env = b.env
    b.env = {**env, "FAKE_R2_DOWN": "1"}
    rc, out = b.process()
    yield "R2 non risponde: nessuna edizione a metà", rc == 1 and not b.leftovers(), out
    b.env = env
    rc, out = b.process(11.5)
    yield "al giro dopo, con R2 di nuovo attivo, l'edizione esce da sola", rc == 0 and b.manifest()["status"] == "complete", out


def intense(b, all_areas=False):
    places = {"nord-ovest": "genova", "nord-est": "trieste", "centro": "ancona", "sud": "bari", "isole": "olbia"} if all_areas else {"sud": "bari"}

    def fn(points):
        for pid in places.values():
            points[pid]["corrected"]["prec"] = [55.0] * len(points[pid]["corrected"]["prec"])
    b.edit_points("noaa-gfs", fn)
    b.process()
    draft = b.national_today()
    c, _ = b.national(draft)
    fixed = [{a["area"] for a in d["aree"] if a["fixed"]} for d in c["days"]]
    yield "55 mm in un capoluogo secondo un solo modello: testo fisso in tutti i giorni per l'area", all(set(places) <= f for f in fixed), fixed
    soglie = rj(b.d / "config/soglie.json")
    yield "il testo scritto da Claude per quell'area non sopravvive", all(a["testo"] == soglie["fixed_text"] for d in c["days"] for a in d["aree"] if a["fixed"]), ""
    # a summary that names the capital over the threshold
    bad = b.national_draft()
    for d in bad["days"]:
        d["sintesi"] = {"testo": "A Bari 55 mm.", "fatti": ["D0.italia.P"]}
    c2, _ = b.national(bad)
    yield "una sintesi che nomina il capoluogo sopra soglia è scartata", c2["status"] == "rejected" and any("Bari" in e for e in c2["errors"]), c2["errors"][:2]
    # an accepted comment for this edition: only the texts the check accepts on the changed data
    c, _ = b.national(draft)
    cc, _ = b.city()
    yield "nella pagina del capoluogo il testo è fisso in tutti i giorni", all(x["fixed"] and x["testo"] is None for x in cc["cities"]["bari"]), cc["cities"]["bari"][:1]
    rc, out = b.validate()
    yield "la validazione passa", rc == 0, out[-300:]
    rc, out, _ = b.publish()
    yield "publish pubblica", rc == 0, out
    pub = rj(b.site / "src/data/comment.json")
    if not pub["available"]:   # the rest of the stored comment no longer matches the changed data: force the accepted state to see the page
        x = rj(b.d / "data/comments" / f"{b.ed}.json")
        x.update(status="ok", errors=[])
        wj(b.d / "data/comments" / f"{b.ed}.json", x)
        b.publish()
    ok, pages = b.build()
    if ok is not None:
        t = pages[""]
        yield "la prima pagina mostra il testo fisso e il link alla Protezione Civile", ok and "nota del sito" in text_of(t) and all(l["url"] in t for l in soglie["links"]), ""
    # Claude silent on a day with intense weather
    c, _ = b.national(None)
    b.city(all_down=True)
    b.publish()
    ok, pages = b.build()
    if ok is not None:
        t = pages[""]
        yield "fenomeno intenso e Claude che non risponde: resta il rimando alla Protezione Civile", soglie["fixed_text"] in text_of(t) and soglie["links"][0]["url"] in t, "in prima pagina non c'è nessun rimando"
        yield "lo stesso nella pagina del capoluogo, e non in quella di Bologna", soglie["fixed_text"] in text_of(pages["citta/bari"]) and soglie["fixed_text"] not in text_of(pages["citta/bologna"]), ""


def intense_threshold(b):
    def fn(points):
        for pid, mm in (("bari", 40.0), ("lecce", 39.9)):
            points[pid]["corrected"]["prec"] = [mm] * len(points[pid]["corrected"]["prec"])
            points[pid]["corrected"]["wind"] = [10.0] * len(points[pid]["corrected"]["wind"])
    b.edit_points("noaa-gfs", fn)
    b.process()
    cc, _ = b.city()
    yield "40,0 mm fa scattare il testo fisso", all(x["fixed"] for x in cc["cities"]["bari"]), ""
    f = rj(b.d / "_work/city/facts.json")
    lecce = next(c for c in f["areas"]["sud"]["cities"] if c["id"] == "lecce")
    yield "39,9 mm no (pioggia)", not any("40 mm" in r for d in lecce["days"] for r in d.get("intense_reasons", [])), ""


FAULTS = [
    ("controllo", "Nessun guasto (prova del banco)", control),
    *[(f"manca-{m}", f"Manca un modello: {m}", lambda b, m=m: one_model_missing(b, m)) for m in MODELS],
    ("mancano-due", "Mancano due modelli", two_models_missing),
    ("run-corrotta", "Run corrotta appena scaricata", run_corrupted_before_archive),
    ("archivio-corrotto", "Run corrotta già in archivio", run_corrupted_in_archive),
    ("griglia-r2", "Griglia di un modello corrotta in R2", grid_corrupted_in_r2),
    ("kelvin", "Valori impossibili: temperature", kelvin),
    ("pioggia-x1000", "Valori impossibili: pioggia", rain_in_metres),
    ("pioggia-negativa", "Valori impossibili: pioggia negativa", rain_negative),
    ("nuvole", "Valori impossibili: nuvolosità", cloud_wrong),
    ("nuvole-frazione", "Unità cambiata: nuvolosità", cloud_fraction),
    ("min-max", "Minime e massime scambiate", min_above_max),
    ("claude-muto", "Claude non risponde", claude_silent),
    ("claude-assente", "Nessun giro di Claude", claude_no_file_at_all),
    ("claude-confuso", "Claude risponde male", claude_garbage),
    ("dati-sito", "Dati del sito incoerenti", site_data_mismatch),
    ("r2-fermo", "R2 fermo durante process", r2_down_in_process),
    ("intenso", "Fenomeno intenso al Sud", intense),
    ("intenso-ovunque", "Fenomeno intenso in tutte le aree", lambda b: intense(b, True)),
    ("soglia", "Valori sul filo della soglia", intense_threshold),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--site", required=True, type=Path)
    ap.add_argument("--edition", help="default: the newest edition with both comments accepted and all the models")
    ap.add_argument("--only", action="append")
    ap.add_argument("--no-build", action="store_true", help="do not build the site (faster)")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    good = [p.stem for p in sorted((ROOT / "data/editions").glob("*.json"))
            if rj(p)["status"] == "complete" and all((ROOT / "data" / k / p.name).exists() and rj(ROOT / "data" / k / p.name)["status"] == "ok" for k in ("comments", "city_comments"))]
    # the bench removes one edition and must find it the newest: only the last one will do
    ed = a.edition or good[-1]
    newer = [p.stem for p in (ROOT / "data/editions").glob("*.json") if p.stem > ed]
    if newer:
        sys.exit(f"{ed} is not the newest edition ({', '.join(newer)} without a usable comment): try again after the next one")
    results, bad = [], 0
    for name, title, fn in FAULTS:
        if a.only and name not in a.only:
            continue
        with tempfile.TemporaryDirectory() as t:
            b = Bench(Path(t), a.raw.resolve(), a.site.resolve(), ed, not a.no_build)
            print(f"\n## {title}")
            try:
                for what, ok, detail in fn(b):
                    bad += not ok
                    results.append(dict(fault=name, title=title, check=what, ok=bool(ok), detail=None if ok else str(detail)[-600:]))
                    print(f"  {'ok ' if ok else 'NO '} {what}" + ("" if ok else f"\n        {str(detail)[-600:]}"), flush=True)
            except Exception as e:  # noqa: BLE001 - a bench that breaks is a failed test
                bad += 1
                results.append(dict(fault=name, title=title, check="la prova arriva in fondo", ok=False, detail=repr(e)[:600]))
                print(f"  NO  la prova si è interrotta: {e!r}"[:900])
    print(f"\n{len(results)} controlli, {bad} non superati (edizione {ed})")
    if a.json:
        wj(a.json, dict(edition=ed, results=results))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
